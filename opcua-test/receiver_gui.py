"""Standalone OPC UA receiver. Run on the receiver VM's desktop."""

import asyncio
import json
import logging
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path
from filelock import FileLock, Timeout
from PySide6.QtCore import Qt, QSignalBlocker, QStandardPaths
from PySide6.QtGui import QFont, QFontDatabase, QIcon
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QComboBox, QFileDialog, QGridLayout,
    QGroupBox, QHBoxLayout, QSplitter, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton,
    QTabWidget, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWhatsThis, QWidget,
)

ROOT = Path(__file__).resolve().parent
if not getattr(sys, "frozen", False):
    # Keep the desktop latest_excel ahead of the Kit package's relative imports.
    sys.path[:0] = [str(ROOT), str(ROOT.parent / "exts" / "hd.opcua.receiver" / "hd_opcua_receiver")]

from connection_diagnostics import ConnectionLog, error_code
from display_format import KST, korea_time, natural_key
from table_layout import TableLayout, PrecisionBox, TagItem
from receiver import LEGACY_PREFIX, NAMESPACE, SECURITY_MODES, address_key, interval, validate_endpoint
from tag_catalog import ROOT_NODE, matches, path_label
from tag_files import apply_override, browse_selection, check_selection, export_catalog, load_selection, manual_unit, save_selection


DATA_DIR = (Path(os.environ["LOCALAPPDATA"]) / "OPC UA Receiver"
            if getattr(sys, "frozen", False) and sys.platform == "win32" else ROOT)
if getattr(sys, "frozen", False) and sys.platform.startswith("linux"):
    DATA_DIR = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "opcua-receiver"
CONFIG = DATA_DIR / "receiver-settings.json"
SAVED_FIELDS = ("mode", "auth", "username", "certificate", "private_key",
                "server_certificate", "application_uri", "seconds", "usda_seconds", "format")
EXCEL = "Excel (.xlsx)"
USDA = "USDA (.usda)"


def migrate_settings(target, previous):
    if target.exists() or not previous.is_file():
        return
    with FileLock(str(target) + ".lock"):
        if not target.exists():
            pending = target.with_suffix(".tmp")
            shutil.copyfile(previous, pending)
            pending.replace(target)


def configure_display(app):
    app.setApplicationName("OPCUA-Receiver")
    app.setApplicationDisplayName("OPC UA 수신기")
    app.setDesktopFileName("opcua-receiver")
    app.setWindowIcon(QIcon(str(ROOT / "icons" / "opcua-receiver.ico")))
    family = "Noto Sans CJK KR"
    for weight in ("Regular", "Bold"):
        path = ROOT / "fonts" / f"NotoSansCJK-{weight}.ttc"
        index = QFontDatabase.addApplicationFont(str(path))
        if family not in QFontDatabase.applicationFontFamilies(index):
            raise RuntimeError(f"수신기 한글 글꼴을 열 수 없습니다: {path}")
    app.setFont(QFont(family, 12))
    app.setStyle("Fusion")
    app.setStyleSheet("""
        QWidget { color: #192e26; }
        QWidget#panel { background: #f4f7f5; }
        QLabel#title { font-size: 25px; font-weight: bold; }
        QLabel#connectionError { color: #8b3827; }
        QLabel#groupHint { color: #56665d; }
        QTabWidget::pane, QGroupBox { background: white; border: 1px solid #b7c9bf; border-radius: 4px; }
        QGroupBox { margin-top: 13px; padding: 11px 5px 3px; }
        QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 5px; }
        QTabBar::tab { background: #e5ebe7; padding: 6px 16px; }
        QTabBar::tab:selected { background: #fff; color: #184c39; }
        QLineEdit, QComboBox, QTreeWidget { background: white; border: 1px solid #a6bab0; border-radius: 3px; }
        QLineEdit, QComboBox { padding: 3px 6px; }
        QLineEdit { placeholder-text-color: #76817c; }
        QTreeWidget { alternate-background-color: #f2f6f3; selection-background-color: #cee8d8; selection-color: #142b20; }
        QTreeWidget::item { padding: 3px; }
        QSplitter::handle:hover { background: #b5c8bf; }
        QHeaderView::section { background: #e6efe9; padding: 5px; border: 0; border-right: 1px solid #cad8ce; }
        QPushButton { background: white; border: 1px solid #92ab9b; padding: 5px 12px; border-radius: 4px; }
        QPushButton:focus, QLineEdit:focus { border: 2px solid #397d60; }
        QPushButton:hover { background: #e5f2e9; }
        QPushButton[primary="true"] { background: #226044; color: white; border: 1px solid #226044; }
        QPushButton[primary="true"]:hover { background: #174c35; }
        QPushButton#chosenView { text-align: left; font-weight: bold; background: #e5f2e9; color: #184c39; }
        QPushButton#chosenView:checked { background: #226044; color: white; }
        QPushButton#allView { text-align: left; }
        QPushButton#allView:checked { background: #226044; color: white; }
        QMenu { background: white; border: 1px solid #b7c9bf; padding: 4px; }
        QMenu::item { padding: 7px 14px; }
        QMenu::item:selected { background: #e5f2e9; }
        QMenu::item:disabled { color: #738078; }
        QPushButton:disabled, QPushButton[primary="true"]:disabled { background: #edf0ee; color: #738078; border-color: #d2dad5; }
    """)


class TagPanel(QWidget):
    """Connection and tag selection shared by the receiver and Data Bridge."""
    start_hint = "수신할 태그 목록을 확인하고 ‘수신 시작’을 누르세요."
    stopped_hint = "수신을 중지했습니다. 태그를 변경하거나 다시 시작할 수 있습니다."

    def __init__(self, receiver_factory):
        super().__init__()
        self.diagnostics = ConnectionLog(CONFIG.with_name("connection-last.txt"))
        self.receiver = receiver_factory(self.diagnostics)
        self.paused_samples = None
        self.pending = set()
        self.closed = False
        self.fields = {}
        self.controls = {}
        self.items = {}
        self.chosen = set()
        self.visible_keys = set()
        self.browser_client = None
        self.stop_warning = ""
        self.last_branch = ((), False)
        self.browse_task = None
        self.busy = False
        self.recursive = False
        self.browse_status = ""
        self.registrations = {}
        self.manual_selection = {}
        self.active_manual = {}
        self.setObjectName("panel")
        self.setWindowTitle("OPC UA 수신기")
        self.resize(1140, 790)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        header = QHBoxLayout()
        layout.addLayout(header)
        title = QLabel("OPC UA 데이터 수신")
        title.setObjectName("title")
        header.addWidget(title)
        header.addStretch()
        self.state = QLabel("연결 대기")
        header.addWidget(self.state)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        connect, secure, tags = (QGridLayout() for _ in range(3))
        for grid, name in ((connect, "서버 연결"), (secure, "보안 및 인증"), (tags, "태그 관리")):
            page = QWidget()
            page.setLayout(grid)
            grid.setColumnStretch(1, 1)
            self.tabs.addTab(page, name)
        self.field(connect, 0, 0, "endpoint", "서버 주소 (Endpoint URL)")
        self.fields["endpoint"].setPlaceholderText("opc.tcp://서버주소:포트")
        connect.addWidget(self.button("연결", self.connect, True), 0, 2)
        connect.addWidget(self.button("연결 해제", self.disconnect), 0, 3)
        export = self.button("진단 기록 저장", self.export_diagnostics)
        export.setToolTip("서버 주소, 접속 시각, 단계별 결과를 텍스트 파일로 저장합니다.")
        connect.addWidget(export, 0, 4)
        self.connection_error = QLabel()
        self.connection_error.setObjectName("connectionError")
        self.connection_error.setTextFormat(Qt.TextFormat.PlainText)
        self.connection_error.setWordWrap(True)
        self.connection_error.hide()
        connect.addWidget(self.connection_error, 1, 1, 1, 4)
        self.field(secure, 0, 0, "mode", "보안 정책 / 모드", "None", choices=SECURITY_MODES)
        self.cert_buttons = []
        for row, (key, label) in enumerate((
            ("certificate", "클라이언트 인증서"), ("private_key", "개인 키 파일"),
            ("server_certificate", "신뢰할 서버 인증서"),
        ), 1):
            self.field(secure, row, 0, key, label)
            button = self.button("찾아보기", lambda k=key, title=label: self.pick_certificate(k, title))
            secure.addWidget(button, row, 2)
            self.cert_buttons.append(button)
        self.field(secure, 4, 0, "application_uri", "클라이언트 URI")
        self.field(secure, 5, 0, "key_password", "개인 키 암호", secret=True)
        secure.setColumnMinimumWidth(3, 30)
        secure.setHorizontalSpacing(12)
        secure.setVerticalSpacing(12)
        secure.setColumnStretch(5, 1)
        self.field(secure, 0, 4, "auth", "사용자 인증", "Anonymous", choices=["Anonymous", "Username / Password"])
        self.field(secure, 1, 4, "username", "사용자명")
        self.field(secure, 2, 4, "password", "비밀번호", secret=True)
        self.security_help = QLabel()
        self.security_help.setWordWrap(True)
        secure.addWidget(self.security_help, 6, 0, 1, 6)
        secure.setRowStretch(7, 1)
        tag_page = tags
        registered_box = QGroupBox("등록한 태그")
        tag_page.addWidget(registered_box, 0, 0, 1, 2)
        tags = QGridLayout(registered_box)
        tags.setColumnStretch(1, 1)
        tags.setVerticalSpacing(8)
        tags.setHorizontalSpacing(16)
        self.field(tags, 0, 0, "namespace", "Namespace URI", span=3)
        self.field(tags, 1, 0, "node", "NodeId", span=3)
        self.field(tags, 2, 0, "alias", "표시명")
        self.field(tags, 2, 2, "unit", "단위")
        self.fields["unit"].setPlaceholderText("서버에 없을 때만")
        tags.addWidget(self.button("등록", self.add), 2, 4)
        self.registered_tree = QTreeWidget()
        self.registered_tree.setHeaderLabels(["표시명", "NodeId", "Namespace URI", "단위"])
        self.registered_tree.setRootIsDecorated(False)
        self.registered_tree.setMinimumHeight(110)
        self.registered_tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.registered_tree.setAlternatingRowColors(True)
        tags.setRowStretch(3, 1)
        self.registration_layout = TableLayout(self.registered_tree, "receiver")
        self.registration_layout.configure("registered", (198, 260, 242, 92), (3, 3, 3, 1))
        tags.addWidget(self.registered_tree, 3, 0, 1, 4)
        tags.addWidget(self.button("등록 삭제", self.delete_registered), 3, 4, Qt.AlignmentFlag.AlignTop)
        self.selected_box = QGroupBox("수신할 태그 목록 (0)")
        self.selected_layout = QGridLayout(self.selected_box)
        self.selected_layout.setColumnStretch(0, 1)
        self.selected_layout.addWidget(self.button("제외", self.remove_from_list), 0, 1, Qt.AlignmentFlag.AlignTop)
        transfer = self.button("↓  수신할 태그 목록에 추가", self.use_registered)
        transfer.setAccessibleName("수신할 태그 목록에 추가")
        tag_page.addWidget(transfer, 1, 0, 1, 2, Qt.AlignmentFlag.AlignCenter)
        tag_page.addWidget(self.selected_box, 2, 0, 1, 2)
        tag_page.setRowStretch(0, 3)
        tag_page.setRowStretch(2, 2)
        self.receive_area = QWidget()
        receive = QVBoxLayout(self.receive_area)
        receive.setContentsMargins(0, 0, 0, 0)
        connect.addWidget(self.receive_area, 2, 0, 1, 5)
        connect.setRowStretch(2, 1)
        line = QHBoxLayout()
        receive.addLayout(line)
        self.scan_button = QPushButton("하위 태그 조회")
        self.scan_button.setToolTip("선택한 항목 아래의 모든 태그를 찾습니다. 서버 전체를 보려면 Objects를 선택하세요.")
        self.scan_button.clicked.connect(self.scan_branch)
        line.addWidget(self.scan_button)
        line.addSpacing(10)
        line.addWidget(QLabel("태그 검색"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("경로, 이름, NodeId 검색")
        self.search.setAccessibleName("태그 검색")
        self.search.setToolTip("현재 목록에서 경로, 이름, BrowseName, Namespace URI, NodeId를 검색합니다. 공백으로 여러 단어를 구분합니다.")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(310)
        line.addWidget(self.search, 1)
        self.scope = QLabel()
        self.scope.setObjectName("groupHint")
        line.addWidget(self.scope)
        line.addStretch()
        self.tree = QTreeWidget()
        self.group_hint = QLabel("왼쪽에서 설비나 그룹을 선택하세요.", self.tree.viewport())
        self.group_hint.setObjectName("groupHint")
        self.group_hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.group_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty = QVBoxLayout(self.tree.viewport())
        empty.addStretch()
        empty.addWidget(self.group_hint)
        self.scan_empty = QPushButton("하위 태그 조회")
        self.scan_empty.clicked.connect(self.scan_branch)
        empty.addWidget(self.scan_empty, 0, Qt.AlignmentFlag.AlignHCenter)
        empty.addStretch()
        self.scan_empty.hide()
        self.group_hint.hide()
        line.addWidget(self.button("전체 선택", self.select_visible))
        line.addWidget(self.button("전체 선택 해제", self.deselect_visible))
        self.actions = QPushButton("태그 목록 관리")
        menu = QMenu(self.actions)
        self.export_action = menu.addAction("원본 태그 목록을 Excel로 내보내기…")
        self.save_action = menu.addAction("수신할 태그 목록 저장…")
        self.load_action = menu.addAction("수신할 태그 목록 불러오기 (JSON)…")
        for action, operation in ((self.export_action, "export"), (self.save_action, "save"), (self.load_action, "load")):
            action.triggered.connect(lambda checked=False, op=operation: self.choose_list_file(op))
        self.actions.setMenu(menu)
        line.addWidget(self.actions)
        self.tree.setColumnCount(7)
        self.tag_headers = ["태그", "NodeId", "수신값", "단위", "품질", "수신 시각 (KST)", "서버 경로"]
        self.tree.setHeaderLabels(self.tag_headers)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.itemChanged.connect(self.check_tag)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.browser_split = QSplitter(Qt.Orientation.Horizontal)
        self.groups = QTreeWidget()
        self.groups.setHeaderLabel("서버 항목")
        self.groups.setMinimumWidth(190)
        self.groups.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.groups.setIndentation(16)
        self.groups.currentItemChanged.connect(self.request_page)
        self.groups.itemExpanded.connect(self.expand_cached)
        side = QWidget()
        sidebar = QVBoxLayout(side)
        sidebar.setContentsMargins(0, 0, 0, 0)
        self.chosen_view = QPushButton("수신할 태그 목록 (0)")
        self.chosen_view.setObjectName("chosenView")
        self.chosen_view.setCheckable(True)
        self.chosen_view.clicked.connect(self.show_chosen)
        self.all_view = QPushButton("조회한 태그 (0)")
        self.all_view.setObjectName("allView")
        self.all_view.setToolTip("이번 연결에서 조회한 모든 태그입니다. 서버 관리 항목도 포함될 수 있습니다.")
        self.all_view.setCheckable(True)
        self.all_view.clicked.connect(self.show_all)
        sidebar.addWidget(self.chosen_view)
        sidebar.addWidget(self.all_view)
        sidebar.addWidget(self.groups, 1)
        self.browser_split.addWidget(side)
        self.browser_split.addWidget(self.tree)
        receive.addWidget(self.browser_split, 1)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.copy_tag_menu)
        self.columns = TableLayout(self.tree, "receiver", self.browser_split)
        self.precision = PrecisionBox(self.columns.settings, 7)
        line.insertWidget(line.indexOf(self.scope) + 1, self.precision)
        self.precision.currentIndexChanged.connect(self.sync_tree)
        self.configure_tags(False)
        self.add_actions(receive)
        self.note = QLabel("서버에 연결한 뒤 수신할 태그를 선택하세요.")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        if CONFIG.exists():
            try:
                saved = self.persist()
                if saved.get("format") == "USD (.usda)":
                    saved["format"] = USDA
                for key in SAVED_FIELDS:
                    if key in self.fields and key in saved:
                        self.set_field(key, saved[key])
            except (OSError, ValueError, KeyError) as exc:
                self.note.setText(f"설정 읽기 오류: {exc}")
        self.fields["mode"].currentTextChanged.connect(self.update_security)
        self.fields["auth"].currentTextChanged.connect(self.update_security)
        self.update_security()
        self.tabs.currentChanged.connect(self.switch_tab)
        self.search.textChanged.connect(self.sync_tree)
        self.registered_tree.itemSelectionChanged.connect(self.update_controls)
        self.tree.itemSelectionChanged.connect(self.update_controls)
        self.update_controls()

    def add_actions(self, receive):
        self.button("수신 중지", self.pause_receiving)

    def registered_hint(self):
        return "‘수신 시작’을 누르세요."

    def switch_tab(self, index):
        self.note.setVisible(index != 1)
        if index == 1:
            return
        self.tree.clearSelection()
        if index == 2:
            self.selected_layout.addWidget(self.tree, 0, 0)
        elif self.tree.parentWidget() is not self.browser_split:
            self.browser_split.addWidget(self.tree)
            self.columns.restore_sidebar()
        self.tree.show()
        self.sync_tree()

    def update_security(self):
        secure = self.get("mode") != "None"
        for key in ("certificate", "private_key", "server_certificate", "application_uri", "key_password"):
            self.fields[key].setEnabled(secure)
        for button in self.cert_buttons:
            button.setEnabled(secure)
        for key in ("username", "password"):
            self.fields[key].setEnabled(self.get("auth") != "Anonymous")
        if secure:
            hint = ("클라이언트 인증서와 개인 키, 신뢰할 서버 인증서를 선택하세요. 클라이언트 URI는 인증서의 URI와 같아야 합니다. "
                    "암호화된 개인 키에는 키 암호도 입력하세요.")
            if self.get("auth") != "Anonymous":
                hint += " 서버에서 발급한 사용자명과 비밀번호를 입력하세요."
        elif self.get("auth") != "Anonymous":
            hint = "계정으로 접속하려면 먼저 서버가 지원하는 보안 정책을 선택하세요."
        else:
            hint = "서버가 None / Anonymous를 허용하면 인증서와 계정 입력 없이 접속할 수 있습니다."
        self.security_help.setText(hint + "\n설정을 적용하려면 ‘서버 연결’ 탭에서 연결하세요. 이미 연결 중이면 연결을 해제한 뒤 다시 연결하세요.")

    def pick_certificate(self, key, title):
        types = "개인 키 (*.pem *.der *.key)" if key == "private_key" else "인증서 (*.pem *.der *.crt *.cer)"
        path, _ = QFileDialog.getOpenFileName(self, title, self.get(key), types + ";;모든 파일 (*)")
        if path:
            self.set_field(key, path)

    def field(self, grid, row, col, key, label, default="", choices=None, secret=False, span=1):
        grid.addWidget(QLabel(label), row, col)
        if choices:
            entry = QComboBox()
            entry.addItems(choices)
        else:
            entry = QLineEdit()
            if secret:
                entry.setEchoMode(QLineEdit.EchoMode.Password)
        self.fields[key] = entry
        self.set_field(key, default)
        grid.addWidget(entry, row, col + 1, 1, span)

    def set_field(self, key, value):
        entry = self.fields[key]
        if isinstance(entry, QComboBox):
            entry.setCurrentText(value)
        else:
            entry.setText(value)

    def button(self, label, fn, primary=False):
        button = QPushButton(label)
        if fn.__name__ != "<lambda>":
            self.controls[fn.__name__] = button
        button.setProperty("primary", primary)
        button.clicked.connect(lambda: self.invoke(fn))
        return button

    def show_count(self):
        self.chosen_view.setText(f"수신할 태그 목록 ({len(self.chosen)})")
        self.selected_box.setTitle(f"수신할 태그 목록 ({len(self.chosen)})")
        self.update_controls()

    def update_controls(self):
        connected = self.receiver.state == "Connected"
        session = bool(self.receiver.task and not self.receiver.task.done())
        receiving = session and bool(self.receiver.selected)
        editable = connected and not receiving and not self.busy
        marked = bool(self.registered_tree.selectedItems())
        displayed = self.displayed_keys()
        catalog = self.receiver.catalog
        count = len(catalog.keys) if catalog else 0
        self.all_view.setText(f"조회한 태그 ({count:,})")
        scope = "검색 결과" if self.search.text().strip() else "현재 목록"
        self.scope.setToolTip("수신 선택은 다른 설비나 검색으로 가린 태그도 포함합니다.")
        self.scope.setText(f"{scope} {len(displayed):,}개  |  수신 선택 {len(self.chosen):,}개" if connected else "")
        self.controls["select_visible"].setToolTip(f"현재 보이는 {len(displayed):,}개를 선택합니다. 다른 목록의 선택은 유지됩니다.")
        self.controls["deselect_visible"].setToolTip("현재 보이는 태그만 선택 해제합니다.")
        self.groups.setEnabled(connected and not self.busy)
        self.chosen_view.setEnabled(connected and not self.busy)
        self.all_view.setEnabled(connected and not self.busy and bool(count))
        self.scan_button.setEnabled(connected and (self.recursive or (not self.busy and self.groups.currentItem() is not None)))
        self.scan_button.setText("조회 중지" if self.recursive else "하위 태그 조회")
        self.actions.setEnabled(connected and not self.busy)
        self.export_action.setText(f"{scope} {len(displayed):,}개 내보내기 (Excel)…")
        self.save_action.setText(f"선택한 태그 {len(self.chosen):,}개 저장 (JSON)…")
        self.export_action.setEnabled(bool(displayed))
        self.save_action.setEnabled(bool(self.chosen))
        self.load_action.setEnabled(editable)
        self.search.setEnabled(connected and not self.busy)
        for name, enabled in (
            ("connect", not session), ("disconnect", session),
            ("export_diagnostics", bool(self.diagnostics.events)),
            ("pause_receiving", receiving),
            ("select_visible", editable and bool(displayed - self.chosen)),
            ("deselect_visible", editable and bool(displayed & self.chosen)),
            ("add", editable),
            ("use_registered", editable and marked), ("delete_registered", editable and marked),
            ("remove_from_list", editable and self.tabs.currentIndex() == 2 and bool(self.tree.selectedItems())),
        ):
            self.controls[name].setEnabled(enabled)
        self.fields["endpoint"].setReadOnly(session)
        self.tabs.widget(1).setEnabled(not session)

    def persist(self, *, settings=None, added=None, removed=()):
        with FileLock(str(CONFIG) + ".lock", timeout=1):
            data = json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
            registrations = {url: {key: tag for key, tag in records.items() if not tag.get("legacy")}
                             for url, records in data.get("registrations", {}).items()}
            if added is not None or removed:
                records = registrations.setdefault(self.receiver.url, {})
                if added is not None:
                    records[added["identifier"]] = added
                for key in removed:
                    records.pop(key, None)
            updated = dict(data, registrations=registrations)
            updated.pop("tags", None)
            updated.pop("endpoint", None)
            if settings is not None:
                updated["settings"] = settings
            if updated != data:
                tmp = CONFIG.with_suffix(".tmp")
                tmp.write_text(json.dumps(updated, ensure_ascii=False, indent=2), encoding="utf-8")
                tmp.replace(CONFIG)
            self.registrations = registrations
            return updated.get("settings", {})

    def refresh_registrations(self, focus_key=None):
        self.registered_tree.clear()
        for key, tag in self.registrations.get(self.receiver.url, {}).items():
            item = QTreeWidgetItem(self.registered_tree, [tag["metric"], tag["node_id"], tag["namespace_uri"], tag["unit"]])
            for col in range(4):
                item.setToolTip(col, item.text(col))
            item.setData(0, Qt.ItemDataRole.UserRole, key)
            if key == focus_key:
                self.registered_tree.setCurrentItem(item)

    def check_tag(self, item, column):
        if column == 0 and not self.receiver.selected and not self.busy:
            key = item.data(0, Qt.ItemDataRole.UserRole)
            if item.checkState(0) == Qt.CheckState.Checked:
                self.chosen.add(key)
            else:
                self.chosen.discard(key)
                self.manual_selection.pop(key, None)
                if self.chosen_view.isChecked():
                    self.visible_keys.discard(key)
                if self.chosen_view.isChecked() or self.tabs.currentIndex() == 2:
                    item.setHidden(True)
            self.show_count()

    def displayed_keys(self):
        return {key for key in self.visible_keys if key in self.items and not self.items[key].isHidden()}

    def select_visible(self):
        if self.busy or self.receiver.selected:
            return
        self.chosen.update(self.displayed_keys())
        self.sync_tree()

    def deselect_visible(self):
        if not self.busy and not self.receiver.selected:
            self.deselect_keys(self.displayed_keys())

    def remove_from_list(self):
        if self.receiver.selected:
            raise ValueError("수신을 중지한 뒤 목록을 변경하세요.")
        keys = {item.data(0, Qt.ItemDataRole.UserRole) for item in self.tree.selectedItems()}
        self.deselect_keys(keys)
        self.note.setText(f"수신할 태그 목록에서 {len(keys)}개 제외했습니다.")

    def deselect_keys(self, keys):
        self.chosen.difference_update(keys)
        for key in keys:
            self.manual_selection.pop(key, None)
        if self.chosen_view.isChecked():
            self.visible_keys.difference_update(keys)
        self.sync_tree()

    def show_all(self):
        if not self.receiver.catalog:
            return
        self.groups.setCurrentItem(None)
        self.chosen_view.setChecked(False)
        self.all_view.setChecked(True)
        self.visible_keys = set(self.receiver.catalog.keys)
        self.search.clear()
        self.sync_tree()
        self.note.setText("이번 연결에서 조회한 태그입니다. " + self.browse_status)

    def show_chosen(self):
        self.groups.setCurrentItem(None)
        self.all_view.setChecked(False)
        self.chosen_view.setChecked(True)
        self.visible_keys = self.chosen.copy()
        self.search.clear()
        self.sync_tree()
        self.note.setText(self.start_hint)

    def invoke(self, fn):
        async def run():
            try:
                result = fn()
                if asyncio.iscoroutine(result):
                    await result
            except Exception as exc:
                self.note.setText(str(exc))
        task = asyncio.create_task(run())
        self.pending.add(task)
        task.add_done_callback(self.pending.discard)
        return task

    def get(self, name):
        entry = self.fields[name]
        return entry.currentText() if isinstance(entry, QComboBox) else entry.text()

    def export_diagnostics(self):
        desktop = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation)
        name = datetime.now().strftime("OPCUA-진단-%Y%m%d-%H%M%S.txt")
        dialog = QFileDialog(self, "진단 기록 저장", str(Path(desktop) / name), "텍스트 파일 (*.txt)")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setDefaultSuffix("txt")
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.fileSelected.connect(self.save_diagnostics)
        dialog.open()

    def save_diagnostics(self, path):
        try:
            self.diagnostics.save(path)
        except OSError:
            self.note.setText("진단 기록을 저장하지 못했습니다. 다른 폴더를 선택하세요.")
        else:
            self.note.setText(f"진단 기록 저장 완료  {path}")

    def connect(self):
        auth = self.get("auth")
        try:
            url = validate_endpoint(self.get("endpoint"))
        except ValueError as exc:
            self.diagnostics.begin("", self.get("mode"), auth)
            self.diagnostics.record("서버 주소 형식 오류")
            self.diagnostics.checkpoint()
            self.fields["endpoint"].setFocus()
            raise ValueError("opc.tcp://서버주소:포트 형식으로 입력하세요. 경로가 있으면 포트 뒤에 붙이세요.") from exc
        self.diagnostics.begin(url, self.get("mode"), auth)
        options = {k:self.get(k) for k in ("mode","certificate","private_key","key_password","server_certificate","application_uri")}
        try:
            if auth != "Anonymous":
                if not self.get("username").strip():
                    raise ValueError("사용자명을 입력하세요.")
                options.update(username=self.get("username"), password=self.get("password"))
            self.receiver.connect(url, options)
        except ValueError:
            self.diagnostics.record("보안 설정 오류  서버 접속 전 입력 확인 실패")
            self.diagnostics.checkpoint()
            raise
        self.paused_samples = None
        self.stop_warning = ""
        self.receiver.tags.clear()
        self.receiver.select([])
        self.items.clear()
        self.tree.clear()
        self.manual_selection.clear()
        self.active_manual.clear()
        self.refresh_registrations()
        self.chosen.clear()
        self.visible_keys.clear()
        self.search.clear()
        self.sync_tree()
        self.note.setText("서버 연결 후 항목 목록을 자동으로 불러옵니다.")

    def sync_tree(self):
        with QSignalBlocker(self.tree):
            self.update_rows()
        group = self.groups.currentItem()
        if not self.receiver.client:
            hint = "서버 주소를 입력하고 연결하세요."
        elif self.busy:
            hint = "조회 중…"
        elif self.search.text().strip() and not self.displayed_keys():
            hint = "검색 결과가 없습니다. 검색어 또는 왼쪽의 조회 범위를 확인하세요."
        elif self.chosen_view.isChecked():
            hint = "선택한 태그가 없습니다."
        elif group and group.childCount():
            hint = f"{group.text(0)} 아래에 폴더 {group.childCount()}개가 있습니다."
        else:
            hint = "표시할 태그가 없습니다."
        self.group_hint.setText(hint)
        self.group_hint.setVisible(self.tabs.currentIndex() == 0 and not self.displayed_keys())
        self.scan_empty.setVisible(not self.group_hint.isHidden() and bool(group and group.childCount())
                                   and not self.search.text().strip() and not self.busy
                                   and self.receiver.state == "Connected")
        self.show_count()

    def copy_tag_menu(self, pos):
        item = self.tree.itemAt(pos)
        if item is None:
            return
        key = item.data(0, Qt.ItemDataRole.UserRole)
        tag = next((t for t in self.receiver.tags if t["identifier"] == key), None)
        if tag:
            menu = QMenu(self)
            for title, field in (("전체 경로", "path_text"), ("NodeId", "node_id"), ("Namespace URI", "namespace_uri")):
                if value := tag.get(field):
                    menu.addAction(title + " 복사", lambda checked=False, v=value: QApplication.clipboard().setText(v))
            menu.exec(self.tree.viewport().mapToGlobal(pos))
            menu.deleteLater()

    def configure_tags(self, multiple):
        self.show_uri = multiple
        # Keep the user's width settings separate for the two column layouts.
        if multiple:
            self.columns.configure("tags_uri", (92, 105, 88, 66, 65, 134, 142, 157),
                                   (2, 2, 1, 1, 1, 1, 3, 3), (0, 6, 1, 7, 2, 3, 4, 5))
            self.tree.setHeaderLabels([*self.tag_headers, "Namespace URI"])
        else:
            self.columns.configure("tags_path", (130, 130, 108, 72, 76, 135, 175),
                                   (2, 3, 1, 1, 1, 1, 4), (0, 6, 1, 2, 3, 4, 5))
            self.tree.setHeaderLabels(self.tag_headers)

    def update_rows(self):
        managing = self.tabs.currentIndex() == 2
        visible = self.chosen if managing else self.visible_keys
        query = "" if managing else self.search.text().strip().casefold()
        group = self.groups.currentItem()
        catalog = self.receiver.catalog
        parent = (catalog.info.get(group.data(0, Qt.ItemDataRole.UserRole))
                  if group and catalog and not managing else None)
        multiple = len({t["namespace_uri"] for t in self.receiver.tags if t["identifier"] in visible}) > 1
        if multiple != self.show_uri:
            self.configure_tags(multiple)
        reorder = False
        checkable = not self.receiver.selected and self.receiver.state == "Connected" and not self.busy
        for tag in self.receiver.tags:
            key = tag["identifier"]
            if key not in visible:
                if key in self.items:
                    self.items[key].setHidden(True)
                continue
            label = self.manual_selection.get(key, tag)
            if query and not matches(tag, query, label["metric"], parent):
                if key in self.items:
                    self.items[key].setHidden(True)
                continue
            samples = self.receiver.samples if self.paused_samples is None else self.paused_samples
            sample = samples.get(key,{})
            value = sample.get("value")
            shown = self.precision.display(value, "")
            path = path_label(tag, parent, query)
            source = sample.get("unit", tag["unit"])
            requested = label.get("unit_override", "")
            unit = source or requested
            conflict = source and requested and source != requested
            if conflict:
                shown = ""
            stamp = korea_time(sample.get("received_at"))
            values = (label["metric"], tag["node_id"], shown, unit, "단위 불일치" if conflict else sample.get("quality", ""),
                      stamp[11:19], path or "경로 미확인")
            item = self.items.get(key)
            if item is None:
                item = self.items[key] = TagItem(self.tree)
                item.setData(0, Qt.ItemDataRole.UserRole, key)
            reorder |= item.set_order((natural_key(tag.get("path_text") or path), natural_key(label["metric"]), key))
            item.setHidden(False)
            item.setToolTip(6, tag.get("path_text") or "직접 등록한 태그는 서버에서 조회한 뒤 경로가 표시됩니다.")
            item.setToolTip(0, label["metric"] + "\n" + tag.get("path_text", ""))
            flag = Qt.ItemFlag.ItemIsUserCheckable
            if bool(item.flags() & flag) != checkable:
                item.setFlags(item.flags() | flag if checkable else item.flags() & ~flag)
            if multiple:
                values += (tag["namespace_uri"],)
                item.setToolTip(7, tag["namespace_uri"])
            item.setToolTip(1, tag["namespace_uri"] + "\n" + tag["node_id"])
            item.setToolTip(2, str(value) if shown else "")
            item.setToolTip(3, (f"직접 입력한 단위  {unit}" if requested and not source else unit) or "단위 미제공")
            item.setToolTip(4, values[4])
            item.setToolTip(5, stamp)
            item.setCheckState(0, Qt.CheckState.Checked if key in self.chosen else Qt.CheckState.Unchecked)
            for col, text in enumerate(values):
                if item.text(col) != text:
                    item.setText(col, text)

        if reorder:
            self.tree.sortItems(0, Qt.SortOrder.AscendingOrder)

    def reset_browser(self):
        if self.browse_task:
            self.browse_task.cancel()
        self.browser_client = self.receiver.client
        self.recursive = self.busy = False
        self.browse_status = ""
        self.receiver.browse_note = ""
        restoring = self.receiver.connections > 0 and self.receiver.state == "Reconnecting"
        catalog = self.receiver.catalog
        restored = self.browser_client and self.receiver.connections > 1 and catalog is not None
        mode = "chosen" if self.chosen_view.isChecked() else "all" if self.all_view.isChecked() else ""
        self.groups.clear()
        self.visible_keys.clear()
        if restoring:
            return
        query = self.search.text() if restored else ""
        self.chosen_view.setChecked(False)
        self.all_view.setChecked(False)
        self.search.clear()
        if self.browser_client:
            root = QTreeWidgetItem(self.groups, ["Objects"])
            root.setData(0, Qt.ItemDataRole.UserRole, ROOT_NODE)
            if restored:
                self.restore_browser(root, mode)
                self.search.setText(query)
                self.sync_tree()
                return
            self.last_branch = ((), False)
            self.groups.setCurrentItem(root)

    def restore_browser(self, root, mode):
        route, recursive = self.last_branch
        item, node = root, ROOT_NODE
        with QSignalBlocker(self.groups):
            for uri, identifier in route:
                self.populate_children(item, node)
                item.setExpanded(True)
                for i in range(item.childCount()):
                    child = item.child(i)
                    address = child.data(0, Qt.ItemDataRole.UserRole)
                    info = self.receiver.catalog.info[address]
                    if (info["namespace_uri"], info["identifier"]) == (uri, identifier):
                        item, node = child, address
                        break
                else:
                    mode = mode or "chosen"
                    break
            self.groups.setCurrentItem(item)
            self.show_branch(item, node, recursive)
        if mode == "all":
            self.show_all()
        elif mode == "chosen":
            self.show_chosen()

    def request_page(self, item, previous=None):
        if item is None:
            return
        self.chosen_view.setChecked(False)
        self.all_view.setChecked(False)
        self.search.clear()
        catalog = self.receiver.catalog
        node = item.data(0, Qt.ItemDataRole.UserRole)
        if catalog and node in catalog.children and not self.busy:
            self.show_branch(item, node, False)
            self.sync_tree()
            return
        self.begin_browse(item, recursive=False)

    def scan_branch(self):
        if self.recursive:
            self.browse_task.cancel()
            self.scan_button.setEnabled(False)
        elif not self.busy and self.groups.currentItem():
            self.begin_browse(self.groups.currentItem(), recursive=True)

    def begin_browse(self, item, recursive):
        if self.browse_task:
            self.browse_task.cancel()
        node = item.data(0, Qt.ItemDataRole.UserRole)
        self.visible_keys.clear()
        self.note.setText(f"{item.text(0)} 조회 중…")
        self.busy = True
        self.recursive = recursive
        self.browse_task = self.invoke(lambda: self.load_group(item, node, recursive))
        self.browse_task.add_done_callback(self.browse_ended)
        self.sync_tree()

    def browse_ended(self, task):
        # A second click can cancel the task before its coroutine even starts.
        if task is self.browse_task and task.cancelled() and self.busy:
            self.busy = self.recursive = False
            self.note.setText("조회를 중지했습니다.")
            self.sync_tree()

    def expand_cached(self, item):
        if not item.childCount() and self.receiver.catalog:
            self.populate_children(item, item.data(0, Qt.ItemDataRole.UserRole))

    def populate_children(self, item, node):
        catalog = self.receiver.catalog
        ancestors = set()
        current = item
        while current is not None:
            ancestors.add(current.data(0, Qt.ItemDataRole.UserRole))
            current = current.parent()
        item.takeChildren()
        for address, name in sorted(catalog.groups.get(node, ()), key=lambda pair: natural_key(pair[1])):
            if address not in ancestors:
                child = QTreeWidgetItem(item, [name])
                child.setData(0, Qt.ItemDataRole.UserRole, address)
                child.setToolTip(0, name + "\n" + address)
                if any(a not in ancestors for a, _ in catalog.groups.get(address, ())):
                    child.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)

    def show_branch(self, item, node, recursive):
        catalog = self.receiver.catalog
        route = []
        parent = item
        while parent.parent() is not None:
            info = catalog.info[parent.data(0, Qt.ItemDataRole.UserRole)]
            route.append((info["namespace_uri"], info["identifier"]))
            parent = parent.parent()
        self.last_branch = (tuple(reversed(route)), recursive)
        self.populate_children(item, node)
        item.setExpanded(True)
        self.visible_keys = catalog.scope(node, recursive)
        self.apply_tag_labels()
        warnings = []
        if catalog.cancelled:
            warnings.append("조회 중지 · 일부 결과")
        if catalog.failures:
            warnings.append(f"조회 실패 {len(catalog.failures)}곳")
            for reason in set(catalog.failures.values()):
                self.diagnostics.record(f"태그 조회 실패  {reason}")
            self.diagnostics.checkpoint()
        if catalog.truncated:
            warnings.append("경로가 너무 많아 일부만 표시")
        self.browse_status = " · ".join(warnings)
        scope = "하위 포함" if recursive else "바로 아래"
        self.note.setText(" · ".join(filter(None, [item.text(0), scope, f"태그 {len(self.visible_keys):,}개",
                                                   self.browse_status])))
        self.diagnostics.record(f"태그 조회  {self.receiver.browse_note}")

    def apply_tag_labels(self):
        """The standalone receiver can label tags for the HYSYS workbook."""

    async def load_group(self, item, node, recursive):
        def progress(visited, count):
            if recursive:
                self.note.setText(f"{item.text(0)} 하위 태그 조회 중 · {count:,}개 발견")

        try:
            await self.receiver.browse(node, recursive=recursive, progress=progress, metadata=False)
        except asyncio.CancelledError:
            if not recursive:
                return
        except Exception as exc:
            self.diagnostics.record(f"태그 조회 실패  {error_code(exc)}")
            self.diagnostics.checkpoint()
            raise
        finally:
            if self.browse_task is asyncio.current_task():
                self.recursive = self.busy = False
                self.sync_tree()
        if (self.browser_client is self.receiver.client and self.browser_client
                and self.browse_task is asyncio.current_task() and item is self.groups.currentItem()):
            self.show_branch(item, node, recursive)
            self.sync_tree()
            refresh = self.visible_keys & self.receiver.selected if recursive else self.visible_keys
            if refresh:
                await self.receiver.metadata(refresh)
                self.sync_tree()

    def choose_list_file(self, op):
        names = {"load": "수신할 태그 목록 불러오기", "save": "수신할 태그 목록 저장", "export": "현재 목록 내보내기"}
        suffix = ".xlsx" if op == "export" else ".json"
        dialog = QFileDialog(self, names[op], "", f"{suffix[1:].upper()} (*{suffix})")
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setDefaultSuffix(suffix[1:])
        if op == "load":
            dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        else:
            dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
            dialog.setOption(QFileDialog.Option.DontConfirmOverwrite)
            dialog.selectFile("server-tags.xlsx" if op == "export" else "receiver-tags.json")
        client = self.receiver.client
        dialog.fileSelected.connect(lambda path: self.invoke(lambda: self.list_file(op, path, client)))
        dialog.open()

    async def verify_list(self, records, progress):
        failed = await browse_selection(self.receiver, records, progress)
        checked = await check_selection(self.receiver, records, self.registrations.get(self.receiver.url))
        return failed, checked

    async def list_file(self, op, path, client):
        if not client or self.receiver.client is not client or self.busy:
            return
        self.busy = True
        self.sync_tree()
        self.note.setText("태그 정보 확인 중…")
        try:
            if op == "load":
                if self.receiver.selected:
                    raise ValueError("수신을 중지한 뒤 목록을 불러오세요.")
                try:
                    records = load_selection(path, self.receiver.url)
                except ValueError as exc:
                    if str(exc) == "Endpoint mismatch":
                        raise ValueError("현재 연결한 서버와 목록에 저장된 서버 주소가 다릅니다.") from exc
                    raise ValueError("수신기에서 저장한 태그 목록(.json)을 선택하세요. 매핑 설정은 Translator에서 엽니다.") from exc
                self.note.setText("목록에 저장된 경로를 확인하고 있습니다.")
                failed, checked = await self.verify_list(records, lambda n, count:
                    self.note.setText(f"저장된 경로 조회 중 · 태그 {count:,}개 발견"))
                root = self.groups.topLevelItem(0)
                if root:
                    mode = "chosen" if self.chosen_view.isChecked() else "all" if self.all_view.isChecked() else ""
                    self.restore_browser(root, mode)
                unresolved = []
                absent = []
                missing = set(checked[2])
                for key, row in records.items():
                    if key in checked[0] or row["node_id"] not in missing or key in self.receiver.catalog.keys:
                        continue
                    routes = row["routes"]
                    blocked = not routes or any(tuple(p[:2]) in failed for route in routes for p in route[:-1])
                    (unresolved if blocked else absent).append(row["node_id"])
                self.confirm_selection(client, checked[0], checked[1], unresolved, checked[3], absent)
                return
            keys = self.displayed_keys() if op == "export" else self.chosen.copy()
            if not keys:
                raise ValueError("저장할 태그가 없습니다.")
            failed = await self.receiver.metadata(keys)
            tags = [t.copy() for t in self.receiver.tags if t["identifier"] in keys]
            if op == "export":
                paths = await asyncio.to_thread(export_catalog, path, self.receiver.url, tags)
            else:
                await asyncio.to_thread(save_selection, path, self.receiver.url, tags, self.manual_selection.copy())
            self.note.setText(f"{Path(path).name} 저장 완료 · 태그 {len(tags):,}개"
                              + (f" · 경로 {paths:,}개" if op == "export" else "")
                              + (f" · 상세 정보 미확인 {failed}개" if failed else ""))
        except FileExistsError:
            self.note.setText("같은 이름의 파일이 있습니다. 새 파일명을 지정하세요.")
        finally:
            if self.browser_client is client:
                self.busy = False
                self.sync_tree()

    def confirm_selection(self, client, valid, overrides, missing, changed, absent=()):
        summary = f"일치 {len(valid)}개 · 미조회 {len(missing)}개 · 정보 변경 {len(changed)}개"
        if absent:
            summary += f" · 경로에 없음 {len(absent)}개"
        direct = sum(t["identifier"] in valid and not t.get("paths") for t in self.receiver.tags)
        if direct:
            summary += f"\n일치 항목 중 {direct}개는 주소 확인 · 경로 미확인"
        self.note.setText(summary)
        box = QMessageBox(self)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.setWindowTitle("수신할 태그 목록 확인")
        box.setText(summary)
        box.setTextFormat(Qt.TextFormat.PlainText)
        if missing or changed or absent:
            box.setDetailedText("\n".join([f"미조회  {i}" for i in missing] + [f"정보 변경  {i}" for i in changed]
                                          + [f"저장된 경로에 없음  {i}" for i in absent]))
        if valid:
            box.setInformativeText("일치하는 태그만 수신할 태그 목록에 추가합니다. 이미 선택한 항목은 그대로 둡니다.")
            apply = box.addButton("목록에 추가", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("취소", QMessageBox.ButtonRole.RejectRole)

            def accept():
                if self.receiver.client is not client or self.receiver.selected:
                    return
                self.manual_selection.update({k: v for k, v in overrides.items() if k not in self.chosen})
                self.chosen.update(valid)
                self.show_chosen()
                self.note.setText(summary)
            apply.clicked.connect(accept)
        else:
            box.setInformativeText("일치하는 태그가 없습니다. 서버 경로와 접근 권한을 확인하세요.")
        box.open()

    async def add(self):
        if self.receiver.client is None:
            raise ValueError("태그를 직접 추가하려면 먼저 서버에 연결하세요.")
        client = self.receiver.client
        alias, unit = self.get("alias").strip(), self.get("unit").strip()
        key = await self.receiver.add_node(self.get("node"), self.get("namespace"))
        if client is not self.receiver.client or self.receiver.selected:
            return
        tag = next(t for t in self.receiver.tags if t["identifier"] == key)
        unit = manual_unit(tag, unit)
        self.persist(added=dict(tag, metric=alias or tag["metric"], unit=unit or tag["unit"], unit_override=unit))
        self.refresh_registrations(focus_key=key)
        self.note.setText(f"{alias or tag['metric']} 태그를 등록했습니다.")

    async def use_registered(self):
        items = self.registered_tree.selectedItems()
        if not items or self.receiver.client is None:
            raise ValueError("서버에 연결한 뒤 사용할 등록 항목을 선택하세요.")
        client = self.receiver.client
        keys = []
        records = self.registrations[self.receiver.url]
        requested = [records[item.data(0, Qt.ItemDataRole.UserRole)] for item in items]
        for tag in requested:
            keys.append(await self.receiver.add_node(tag["node_id"], tag["namespace_uri"]))
            if (self.receiver.client is not client or self.receiver.selected
                    or tag["identifier"] not in self.registrations.get(self.receiver.url, {})):
                return
            current = next(t for t in self.receiver.tags if t["identifier"] == tag["identifier"])
            unit = manual_unit(current, tag.get("unit_override", tag["unit"]))
            if tag.get("unit_override") != unit:
                self.persist(added=dict(tag, unit_override=unit))
        keys = set(keys).intersection(self.registrations[self.receiver.url])
        if not keys:
            return
        added = len(keys - self.chosen)
        self.chosen.update(keys)
        self.manual_selection.update({key: self.registrations[self.receiver.url][key] for key in keys})
        if self.chosen_view.isChecked():
            self.visible_keys = self.chosen.copy()
        self.sync_tree()
        if added:
            self.note.setText(f"수신할 태그 목록에 {added}개 추가했습니다. {self.registered_hint()}")
        else:
            self.note.setText("수신할 태그 목록에 이미 있습니다.")

    async def delete_registered(self):
        if self.receiver.selected:
            raise ValueError("수신을 중지한 뒤 등록 항목을 삭제하세요.")
        keys = {item.data(0, Qt.ItemDataRole.UserRole) for item in self.registered_tree.selectedItems()}
        if not keys:
            raise ValueError("등록 목록에서 삭제할 항목을 선택하세요.")
        self.persist(removed=keys)
        self.refresh_registrations()
        self.sync_tree()
        kept = len(keys & self.chosen)
        self.note.setText(f"직접 등록 {len(keys)}개 삭제" + (f" · 수신할 태그 목록에 {kept}개 유지" if kept else ""))

    async def disconnect(self):
        if self.browse_task:
            self.browse_task.cancel()
            await asyncio.gather(self.browse_task, return_exceptions=True)
        active = self.receiver.task and not self.receiver.task.done()
        await self.receiver.disconnect()
        if active:
            self.diagnostics.record(f"연결 해제  마지막 단계  {self.diagnostics.stage}")
            self.diagnostics.checkpoint()
        self.receiver.select([])
        self.paused_samples = None
        self.chosen.clear()
        self.manual_selection.clear()
        self.active_manual.clear()
        self.reset_browser()
        self.sync_tree()
        self.connection_error.hide()
        self.note.setText("연결 해제 · " + self.stop_warning if self.stop_warning else "서버에 연결한 뒤 수신할 태그를 선택하세요.")
        self.update_controls()

    async def pause_receiving(self):
        self.active_manual.clear()
        if self.receiver.selected:
            self.paused_samples = self.receiver.samples.copy()
            self.receiver.select([])
        self.note.setText("수신 중지 · " + self.stop_warning if self.stop_warning else self.stopped_hint)
        self.sync_tree()

    def closeEvent(self, event):
        self.closed = True
        event.accept()


class Panel(TagPanel):
    """Standalone desktop receiver with periodic Excel and USDA output."""
    # PySide also defines QObject.connect on subclasses.
    connect = TagPanel.connect
    start_hint = "수신할 태그 목록을 확인하고 수신·저장 시작을 누르세요."
    stopped_hint = "수신과 저장을 중지했습니다. 태그를 변경하거나 다시 시작할 수 있습니다."

    def __init__(self):
        from latest_excel import hysys_definitions
        from telemetry import Receiver

        self.definitions = hysys_definitions()
        self._wake_writer = asyncio.Event()
        self.recording = None
        super().__init__(lambda log: Receiver(on_session_lost=self._wake_writer.set, diagnostics=log))

    def add_actions(self, receive):
        from saved_preview import SavedPreview

        self.preview = SavedPreview(self)
        group = QGroupBox("수신값 저장")
        receive.addWidget(group)
        file_box = QVBoxLayout(group)
        self.save_options = QWidget()
        file_box.addWidget(self.save_options)
        output = QGridLayout(self.save_options)
        output.setContentsMargins(0, 0, 0, 0)
        output.setColumnStretch(4, 1)
        self.field(output, 0, 0, "format", "저장 형식", EXCEL, choices=[EXCEL, USDA])
        self.fields["format"].setMaximumWidth(200)
        self.field(output, 1, 0, "file", "결과 파일", span=4)
        self.fields["file"].setPlaceholderText("저장 경로와 파일명.xlsx")
        self.fields["usda_file"] = QLineEdit()
        self.fields["usda_file"].setPlaceholderText("저장 경로와 파일명.usda")
        output.addWidget(self.fields["usda_file"], 1, 1, 1, 4)
        file_actions = QHBoxLayout()
        output.addLayout(file_actions, 1, 5)
        file_actions.addWidget(self.button("파일 선택", self.pick_file))
        file_help = QToolButton()
        file_help.setText("?")
        file_help.setAccessibleName("결과 파일 도움말")
        file_help.setToolTip("결과 파일 도움말")
        file_help.setWhatsThis("Excel은 기존 통합문서의 결과 시트를 갱신합니다. Translator에서 매핑할 때는 USDA를 선택하세요. 새 파일이나 같은 서버의 수신 파일을 사용할 수 있습니다.")
        file_help.clicked.connect(lambda: QWhatsThis.showText(
            file_help.mapToGlobal(file_help.rect().bottomLeft()), file_help.whatsThis(), file_help))
        file_actions.addWidget(file_help)
        self.field(output, 0, 2, "seconds", "저장 주기 (초)", "5")
        self.fields["seconds"].setMaximumWidth(100)
        self.fields["usda_seconds"] = QLineEdit("1")
        self.fields["usda_seconds"].setMaximumWidth(100)
        output.addWidget(self.fields["usda_seconds"], 0, 3)
        actions = QHBoxLayout()
        file_box.addLayout(actions)
        self.fold = QPushButton("저장 설정 접기")
        self.fold.setCheckable(True)
        self.fold.toggled.connect(self.fold_settings)
        actions.addWidget(self.fold)
        actions.addStretch()
        self.preview_button = self.button("Excel 저장값 보기", self.preview.show)
        actions.addWidget(self.preview_button)
        actions.addWidget(self.button("수신·저장 시작", self.start, True))
        actions.addWidget(self.button("파일 저장 중지", self.stop))
        actions.addWidget(self.button("수신 중지", self.pause_receiving))
        status = QHBoxLayout()
        file_box.addLayout(status)
        self.save_status = QLabel("저장 대기")
        self.save_status.setWordWrap(True)
        status.addWidget(self.save_status, 1)
        self.last_save = QLabel("마지막 저장 성공 (KST)  —")
        status.addWidget(self.last_save)
        self.fields["format"].currentTextChanged.connect(self.update_format)
        self.update_format()

    def apply_tag_labels(self):
        for tag in self.receiver.tags:
            if tag["namespace_uri"] == NAMESPACE and tag["node_id"] in self.definitions:
                tag["asset"] = self.definitions[tag["node_id"]]["asset"]

    def registered_hint(self):
        if self.get(self.file_key).strip():
            return "‘서버 연결’ 탭에서 수신·저장을 시작하세요."
        return "‘서버 연결’ 탭에서 결과 파일을 지정하고 수신·저장을 시작하세요."

    def update_controls(self):
        super().update_controls()
        saving = self.recording is not None
        receiving = self.controls["pause_receiving"].isEnabled()
        self.controls["start"].setText("저장 재개" if receiving and not saving else
                                       f"{len(self.chosen):,}개 수신·저장 시작" if self.chosen else "수신·저장 시작")
        self.fold.setVisible(receiving or saving)
        if not receiving and not saving:
            self.fold.setChecked(False)
        self.controls["start"].setEnabled(self.receiver.state == "Connected" and bool(self.chosen)
                                          and not saving and not self.busy)
        self.controls["pause_receiving"].setEnabled(receiving or saving)
        self.controls["stop"].setEnabled(saving)
        self.controls["pick_file"].setEnabled(not saving)
        self.fields["format"].setEnabled(not saving)
        self.fields[self.file_key].setReadOnly(saving)
        self.fields[self.period_key].setReadOnly(saving)

    def fold_settings(self, folded):
        self.save_options.setVisible(not folded)
        self.fold.setText("저장 설정 펼치기" if folded else "저장 설정 접기")

    def update_format(self):
        excel = self.get("format") == EXCEL
        self.file_key, self.period_key = ("file", "seconds") if excel else ("usda_file", "usda_seconds")
        self.preview_button.setVisible(excel)
        for key in ("file", "seconds", "usda_file", "usda_seconds"):
            self.fields[key].setVisible(key in (self.file_key, self.period_key))

    def pick_file(self):
        excel = self.get("format") == EXCEL
        path, _ = QFileDialog.getSaveFileName(self, "새 파일 이름 입력 또는 기존 파일 선택",
                                              self.get(self.file_key) or ("telemetry.xlsx" if excel else "telemetry.usda"),
                                              "Excel (*.xlsx)" if excel else "USDA (*.usda)",
                                              options=QFileDialog.Option.DontConfirmOverwrite)
        if path:
            self.set_field(self.file_key, path if Path(path).suffix else path + (".xlsx" if excel else ".usda"))

    def start(self):
        if self.recording or self.receiver.state != "Connected":
            raise ValueError("서버 연결을 확인하고, 이미 저장 중이면 먼저 저장을 중지하세요.")
        if self.receiver.url != self.get("endpoint").strip():
            raise ValueError("주소를 변경했습니다. 연결 해제 후 다시 연결하세요.")
        keys = self.chosen.copy()
        if not keys:
            raise ValueError("수신할 태그를 한 개 이상 선택하세요.")
        seconds = interval(self.get(self.period_key), "저장 주기")
        path = Path(self.get(self.file_key).strip()).expanduser().resolve()
        suffix = ".xlsx" if self.get("format") == EXCEL else ".usda"
        if path.suffix.lower() != suffix or not path.parent.is_dir():
            raise ValueError(f"기존 폴더 안에 {suffix} 파일명을 지정하세요.")
        settings = {key: self.get(key) for key in SAVED_FIELDS}
        self.persist(settings=settings)
        self.active_manual = self.manual_selection.copy()
        if self.paused_samples is not None:
            self.receiver.samples.clear()
        self.paused_samples = None
        if keys != self.receiver.selected:
            self.receiver.select(keys)
        self._stopping = False
        self._final_connection = None
        self.stop_warning = ""
        self.save_status.setText("첫 수신 대기 중")
        self.last_save.setText("마지막 저장 성공 (KST)  —")
        self.recording = asyncio.create_task(self.write_loop(path, seconds))
        self.note.setText(f"태그 {len(keys)}개 수신·저장을 시작했습니다.")
        self.sync_tree()

    async def write_loop(self, path, seconds):
        from latest_excel import save_latest
        from latest_usda import UsdaOutput, next_save, received_count

        usda = UsdaOutput(path, period=seconds) if path.suffix.lower() == ".usda" else None
        try:
            with FileLock(str(path) + ".lock", timeout=0):
                loop = asyncio.get_running_loop()
                # Subscriptions resolve data types asynchronously. Avoid publishing an
                # empty first layout while keeping slow or failed tags diagnosable.
                first_limit = loop.time() + 2.0
                while (usda and not self._stopping and self.receiver.state == "Connected"
                       and not self.receiver.selected.issubset(self.receiver.samples)
                       and loop.time() < first_limit):
                    await asyncio.sleep(.04)
                deadline = loop.time()
                while True:
                    self._wake_writer.clear()
                    stopping = self._stopping
                    if stopping and not usda:
                        break
                    try:
                        rows = self.receiver.snapshot(for_excel=True)
                        for row in rows:
                            record = self.active_manual.get(address_key(row["namespace_uri"], row["identifier"]))
                            apply_override(row, record)
                        if usda:
                            state = self._final_connection or self.receiver.state
                            await asyncio.to_thread(usda.save, self.receiver.url, state, not stopping, rows)
                            saved = True
                        else:
                            tables = await asyncio.to_thread(save_latest, path, rows, self.definitions, preview=True)
                            saved = bool(tables)
                        if saved:
                            self.save_status.setText(f"{path.name} 저장 완료 · {seconds:g}초 간격 · 값 수신 {received_count(rows):,}/{len(rows):,}")
                            stamp = datetime.now(KST).strftime("%H:%M:%S")
                            self.last_save.setText("마지막 저장 성공 (KST)  " + stamp)
                            if not usda:
                                self.preview.saved(path, stamp, tables)
                        else:
                            self.save_status.setText("첫 수신 대기 중")
                    except OSError as exc:
                        if stopping:
                            raise
                        self.save_status.setText(f"저장 실패, 다음 주기에 재시도: {exc}")
                    if stopping:
                        break
                    if self._stopping:
                        continue
                    deadline = next_save(deadline, seconds, loop.time())
                    try:
                        await asyncio.wait_for(self._wake_writer.wait(), max(0, deadline - loop.time()))
                        deadline = loop.time()
                    except asyncio.TimeoutError:
                        pass
            self.save_status.setText("파일 저장 중지")
        except Timeout:
            self.save_status.setText("다른 수신기가 이 파일에 저장 중입니다. 다른 결과 파일을 선택하세요.")
        except Exception as exc:
            if self._stopping and usda:
                self.stop_warning = str(exc)
            self.save_status.setText(f"파일 저장 중지: {exc}")
        finally:
            self.recording = None
            self.fold.setChecked(False)
            if self.receiver.selected:
                self.note.setText(f"태그 {len(self.receiver.selected):,}개 수신 중 · " + (self.stop_warning or "파일 저장 중지"))
            self.update_controls()

    async def stop(self):
        if self.recording:
            self._stopping = True
            self._wake_writer.set()
            await asyncio.shield(self.recording)

    async def disconnect(self):
        self._final_connection = "Disconnected"
        await self.stop()
        await super().disconnect()

    async def pause_receiving(self):
        await self.stop()
        await super().pause_receiving()

    async def run(self):
        refresh = 0
        try:
            while not self.closed:
                QApplication.processEvents()
                if asyncio.get_running_loop().time() >= refresh:
                    if self.browser_client is not self.receiver.client:
                        self.reset_browser()
                    status = {"Connected": "연결됨", "Connecting": "연결 중", "Reconnecting": "재연결 중",
                              "Disconnected": "연결 안 됨"}.get(self.receiver.state, self.receiver.state)
                    detail = (f"수신 중 {self.receiver.subscription_count}개" if self.receiver.selected and self.receiver.subscription_count
                              else "구독 대기" if self.receiver.selected else "수신 대기")
                    if self.paused_samples is not None:
                        detail = "수신 중지 · 마지막 수신값 표시"
                    connecting = self.receiver.state in ("Connecting", "Reconnecting")
                    if self.receiver.state == "Reconnecting" and self.receiver.restoring:
                        detail = "태그 경로 확인 중"
                    elif connecting:
                        detail = f"{self.diagnostics.stage} · {self.diagnostics.attempt}번째 시도"
                    self.state.setText(f"{status}   ·   {detail}")
                    self.state.setToolTip(self.diagnostics.failure)
                    retrying = connecting and bool(self.diagnostics.failure)
                    if retrying:
                        self.connection_error.setText(
                            f"최근 오류  {self.diagnostics.failure}\n‘진단 기록 저장’을 눌러 담당자에게 파일을 보내세요.")
                    self.connection_error.setVisible(retrying)
                    self.sync_tree()
                    refresh = asyncio.get_running_loop().time()+0.6
                await asyncio.sleep(.04)
        finally:
            for task in list(self.pending):
                task.cancel()
            await asyncio.gather(*list(self.pending),return_exceptions=True)
            await self.disconnect()
            await self.preview.shutdown()
            self.hide()


if __name__ == "__main__":
    if sys.platform == "win32":
        from ctypes import windll
        windll.shell32.SetCurrentProcessExplicitAppUserModelID("OPCUA.Receiver")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if getattr(sys, "frozen", False) and (sys.platform == "win32" or sys.platform.startswith("linux")):
        prefix = LEGACY_PREFIX.upper() + " " if sys.platform == "win32" else LEGACY_PREFIX + "-"
        previous = DATA_DIR.with_name(prefix + DATA_DIR.name) / CONFIG.name
        try:
            migrate_settings(CONFIG, previous)
        except OSError as exc:
            logging.warning("이전 설정을 복사할 수 없습니다: %s", exc)
    logging.basicConfig(level=logging.WARNING)
    app = QApplication([])
    configure_display(app)
    panel = Panel()
    panel.show()
    asyncio.run(panel.run())
