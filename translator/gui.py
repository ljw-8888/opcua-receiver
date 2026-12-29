"""Windows editor for the Kit Translator's tag mappings."""
import sys
from hashlib import sha256
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QSignalBlocker, QFileSystemWatcher, QStringListModel
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QShortcut
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QPushButton, QSplitter, QTabBar, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget, QDialog, QPlainTextEdit, QCheckBox, QMenu,
    QToolButton, QCompleter,
)

ROOT = Path(__file__).resolve().parent
if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(ROOT.parent / "exts" / "hd.usda.translator"))
    sys.path.append(str(ROOT.parent / "opcua-test"))

from hd_usda_translator.mapping import make_exclusion, make_rule, read_rules, save_rules, signature, validate
from hd_usda_translator.measurements import current_reading, translate
from hd_usda_translator.telemetry import SnapshotFile, publication_status
from workbook import TemplateErrors, export_results, inspect_template, template
from table_layout import TableLayout, PrecisionBox, TagItem
from display_format import korea_time, natural_key, search_words
from mapping_review import MappingReview, contains_word


LIVE = {"Stopped": "파일 갱신 중지", "Live": "정상", "No update": "갱신 지연",
        "Reconnecting": "재연결 중", "Disconnected": "연결 끊김", "Clock skew": "시각 확인",
        "Unavailable": "값 없음", "Waiting": "수신 대기", "Stale": "이전 값",
        "Unmapped": "미매핑", "Mapping changed": "원본 변경", "Duplicate": "중복",
        "Unit unknown": "단위 미확인", "Excluded": "제외", "Check unit": "단위 확인", "Out of range": "범위 초과", "Saved": "저장값"}
REVIEW = {"Mapping changed", "Check unit", "Unit unknown"}
ISSUES = REVIEW | {"Duplicate", "Out of range"}
RECEIVE_FILTERS = ("품질 불량", "이전 값", "수신 대기", "수신 이상")


def receive_issue(sample, status):
    if sample.state == "Waiting" or status == "Waiting":
        return "수신 대기"
    if sample.quality and not sample.quality.startswith("Good") and sample.quality != "UnitMismatch":
        return "품질 불량"
    if sample.state == "Stale" or status == "Stale":
        return "이전 값"
    if (sample.state != "Current" or sample.encoding or sample.value is None
            or not sample.quality.startswith("Good")):
        return "수신 이상"
    return ""
ROLE = Qt.ItemDataRole.UserRole
STYLE = """
QWidget { color: #1c3330; }
QWidget#window {background: #f4f7f6;}
QLabel#title {font-size: 23px; font-weight: bold;}
QLabel#muted {color: #516b65;}
QLabel#section {font-weight: bold; color: #175841;}
QLabel#error {color:#9c381e;}
QLineEdit, QComboBox, QTreeWidget, QFrame#editor {
 background: white; border: 1px solid #b5c8bf; border-radius: 4px;
}
QLineEdit, QComboBox {padding: 5px 8px; min-height: 22px;}
QLineEdit:focus, QComboBox:focus {border: 1px solid #21704f;}
QLineEdit:disabled {background: #f5f8f6;}
QLineEdit#source {background: transparent; border: none; padding: 0; color:#324740;}
QToolButton {background:white; border:1px solid #96aea3; border-radius:4px; padding:5px 22px 5px 12px; min-height:22px;}
QToolButton::menu-button {width:20px; border-left:1px solid #c5d5ce;}
QToolButton:disabled {background:#eef2f0; color:#81928c; border-color:#d2dbd6;}
QToolButton:hover {background:#e3f2eb;}
QMenu {background:white; border:1px solid #b5c8bf; padding:4px;}
QMenu::item {padding:6px 14px;}
QMenu::item:selected {background:#e3f2eb;}
QPushButton {background: white; border:1px solid #96aea3; border-radius: 4px; padding: 5px 13px; min-height:22px;}
QPushButton:hover {background: #e3f2eb;}
QPushButton#primary {background:#206047; color:white; border-color:#206047; font-weight:bold;}
QPushButton#primary:hover {background:#134a35;}
QPushButton:disabled, QPushButton#primary:disabled {background:#eef2f0; color:#81928c; border-color:#d2dbd6;}
QTreeWidget {alternate-background-color:#f4f8f6; outline:none; selection-background-color:#cee8da; selection-color:#123d2f;}
QTreeWidget::item {padding:4px 3px;min-height:22px;}
QHeaderView::section {background:#e7efeb; border:0; border-right:1px solid #cbdad2; padding:6px; font-weight:bold;}
QTabBar::tab {padding:7px 16px; background:#e8eeeb; border-bottom:2px solid #d2ddd7;}
QTabBar::tab:selected {font-weight:bold; color:#19583e; background:#ffffff; border-bottom:2px solid #206047;}
QSplitter::handle {width:7px;}
QSplitter::handle:hover {background:#b5c8bf;}
"""


def configure(app):
    app.setStyle("Fusion")
    app.setApplicationName("USDA Translator")
    fonts = ROOT / "fonts" if getattr(sys, "frozen", False) else ROOT.parent / "opcua-test" / "fonts"
    for weight in ("Regular", "Bold"):
        QFontDatabase.addApplicationFont(str(fonts / f"NotoSansCJK-{weight}.ttc"))
    app.setFont(QFont("Noto Sans CJK KR", 11))
    app.setStyleSheet(STYLE)
    app.setWindowIcon(QIcon(str(ROOT / "translator.ico")))


def label(text="", style=""):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(style)
    return widget


def button(text, callback, primary=False):
    widget = QPushButton(text)
    if primary:
        widget.setObjectName("primary")
    widget.clicked.connect(lambda: callback())
    return widget


def entry(placeholder):
    edit = QLineEdit()
    edit.setPlaceholderText(placeholder)
    edit.setMaxLength(1024)
    return edit


def source_text():
    field = QLineEdit()
    field.setObjectName("source")
    field.setReadOnly(True)
    field.setMinimumWidth(0)
    return field


def location(sample, prefix=(), words=(), full=False):
    if not sample.paths:
        return "경로 미확인"
    candidates = [p for p in sample.paths if tuple((s.namespace_uri, s.identifier) for s in p[:len(prefix)]) == prefix]
    route = max(candidates or sample.paths,
                key=lambda p: sum(contains_word(" ".join(n.name for n in p).casefold(), word) for word in words))
    shown = " › ".join(s.name for s in (route[:-1] if full else route[1:-1])) or "Objects"
    return shown + (f" (+{len(sample.paths)-1})" if len(sample.paths) > 1 else "")


def percent_preview(sample, source, output):
    if output.strip() != "%" or not source:
        return ""
    reading = replace(sample, unit=source)
    value, _, state = current_reading(reading, "Live", "percent")
    if state == "Out of range":
        return "원본값이 비율 범위를 벗어났습니다."
    if state != "Live":
        return "원본값과 단위를 확인하세요."
    return f"{sample.value:.7g} {source} → {value:.7g} %"


def preview(snapshot, status, rules):
    # Only the desktop offers an explicitly marked last-saved preview.
    rows = translate(snapshot, status, rules)
    if status == "Stopped":
        saved = replace(snapshot, tags={key: replace(sample, state="Current")
                                      if sample.state == "Stale" and sample.received_at else sample
                                      for key, sample in snapshot.tags.items()})
        rows = tuple(replace(m, status="Saved") if m.status == "Live" else m
                     for m in translate(saved, "Live", rules))
    return {(snapshot.source, m.namespace_uri, m.identifier): m for m in rows}


class Translator(QWidget):
    # Bridge can qualify the same measurement by its data origin.
    mapping_backend = None
    validate_rules = staticmethod(validate)
    read_mapping = staticmethod(read_rules)
    save_mapping = staticmethod(save_rules)

    def create_rule(self, *args, **kwargs):
        return make_rule(*args, **kwargs)

    def __init__(self, *, file_input=True):
        super().__init__()
        self.setWindowTitle("USDA Translator")
        self.setObjectName("window")
        self.resize(1320, 790)
        self.file_input = file_input
        self.pool = ThreadPoolExecutor(max_workers=1) if file_input else None
        self.file = self.future = self.snapshot = None
        self.status = ""
        self.rules = {}
        self.rows = {}
        self.items = {}
        self.tree_keys = {}
        self.layout_key = None
        self.dirty = False
        self.form_dirty = False
        self.current = None
        self.mapping_path = self.recent_path = None
        self.saved_rules = {}
        self.undo_stack, self.redo_stack = [], []
        self.paused = False
        self.source = None
        self.receiving = {}
        self.mode = 0
        self.show_uri = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 13, 18, 13)
        layout.setSpacing(7)
        top = QHBoxLayout()
        layout.addLayout(top)
        if file_input:
            top.addWidget(label("USDA 태그 변환", "title"))
        top.addStretch()
        self.live = label("파일 대기", "section")
        self.health = label("", "muted")
        self.health.setToolTip("USDA 전체 태그 중 현재 값과 정상 품질을 수신한 수입니다. 매핑 여부와 무관합니다.")
        top.addWidget(self.health)
        top.addSpacing(14)
        top.addWidget(self.live)

        files = QGridLayout()
        layout.addLayout(files)
        files.setColumnStretch(1, 1)
        files.setHorizontalSpacing(9)
        if file_input:
            files.addWidget(label("수신 파일"), 0, 0)
            self.path = entry("수신기가 저장한 USDA 파일")
            self.path.setReadOnly(True)
            self.path.setToolTip("수신기가 저장하는 USDA를 읽습니다. 매핑을 바꿔도 원본 파일은 그대로 유지됩니다.")
            files.addWidget(self.path, 0, 1)
            self.open_usda = button("USDA 열기", self.pick_usda, True)
            self.pause_button = button("화면 일시정지", self.toggle_pause)
            self.pause_button.setToolTip("수신기와 파일 저장은 계속됩니다. 멈춘 값으로 매핑을 편집할 수 있습니다.")
            self.close_file = button("닫기", self.close_usda)
            self.close_file.setToolTip("현재 USDA와 매핑 설정을 닫습니다.")
            files.addWidget(self.open_usda, 0, 2)
            files.addWidget(self.pause_button, 0, 3)
            files.addWidget(self.close_file, 0, 4)
        files.addWidget(label("매핑 설정"), 1, 0)
        self.map_name = entry("Windows와 Kit에서 사용할 JSON 파일")
        self.map_name.setReadOnly(True)
        files.addWidget(self.map_name, 1, 1)
        self.recent = button("최근 JSON", lambda: self.load_json(self.recent_path))
        self.recent.hide()
        files.addWidget(self.recent, 1, 2)
        self.open_json = button("JSON 불러오기", self.load_json)
        self.open_json.setToolTip("현재 매핑을 저장된 설정으로 교체합니다.")
        files.addWidget(self.open_json, 1, 3)
        self.save_json = QToolButton()
        self.save_json.setText("JSON 저장")
        self.save_json.setToolTip("태그의 측정 대상, 측정 항목, 단위 등 매핑 설정을 저장합니다.")
        self.save_json.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.save_json.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.save_json.setToolTip("현재 매핑을 JSON으로 저장합니다. Ctrl+S")
        menu = QMenu(self.save_json)
        menu.addAction("다른 이름으로 JSON 저장…", self.save_json_as)
        self.save_json.setMenu(menu)
        self.save_json.clicked.connect(self.save_current)
        files.addWidget(self.save_json, 1, 4)
        if file_input:
            QShortcut("Ctrl+S", self, activated=self.save_current)

        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.tabs = QTabBar()
        self.tabs.addTab("태그 매핑")
        self.tabs.addTab("변환 결과")
        self.tabs.setDrawBase(False)
        bar.addWidget(self.tabs)
        bar.addStretch()
        self.absent_button = button("누락 확인", self.review_absent)
        self.absent_button.hide()
        bar.addWidget(self.absent_button)
        self.undo_button = button("실행 취소", lambda: self.history(False))
        self.mapping_toolbar = bar
        self.redo_button = button("다시 실행", lambda: self.history(True))
        for widget, shortcut in ((self.undo_button, "Ctrl+Z"), (self.redo_button, "Ctrl+Y")):
            QShortcut(shortcut, self, activated=lambda b=widget: b.click() if b.isVisible() else None)
            widget.setToolTip(widget.text() + "  " + shortcut)
            bar.addWidget(widget)
        self.template_button = button("매핑 Excel 만들기", lambda: self.export(True))
        self.template_button.setToolTip("현재 USDA의 모든 태그를 기록합니다. 이미 지정한 매핑도 함께 저장합니다.")
        self.import_button = button("매핑 Excel 불러오기", self.import_excel)
        self.import_button.setToolTip("Excel에 입력한 측정 대상, 측정 항목, 단위를 수신 태그와 대조합니다.")
        bar.addWidget(self.template_button)
        bar.addWidget(self.import_button)
        self.result_button = QPushButton("변환 결과 내보내기 (Excel)  ")
        self.result_button.setToolTip("현재 시점의 값과 단위를 Excel에 기록합니다.")
        menu = QMenu(self.result_button)
        self.export_all = menu.addAction("전체 태그", lambda: self.export(False))
        self.export_mapped = menu.addAction("매핑 완료", lambda: self.export(False, mapped=True))
        self.filtered_button = menu.addAction("현재 목록", lambda: self.export(False, visible=True))
        self.result_button.setMenu(menu)
        bar.addWidget(self.result_button)

        alerts = QHBoxLayout()
        layout.addLayout(alerts)
        self.alerts = {}
        for title in RECEIVE_FILTERS:
            badge = button(title, lambda name=title: self.focus_issue(name))
            badge.setStyleSheet("QPushButton {color:#953710;border:1px solid #e3b89b;background:#fffbf6;}")
            badge.setToolTip("전체 태그에서 이 상태만 표시합니다.")
            badge.hide()
            self.alerts[title] = badge
            alerts.addWidget(badge)
        alerts.addStretch()

        split = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(split, 1)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabel("서버 경로")
        self.tree.setIndentation(14)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.tree.setMinimumWidth(170)
        split.addWidget(self.tree)
        right = QWidget()
        body = QVBoxLayout(right)
        body.setContentsMargins(0, 0, 0, 0)
        toolbar = QHBoxLayout()
        self.search_bar = toolbar
        self.search = entry("서버 경로, 태그, NodeId, 측정 대상 또는 항목 검색")
        self.search.setClearButtonEnabled(True)
        toolbar.addWidget(self.search, 1)
        self.filter = QComboBox()
        self.filter.addItems(["전체 상태", "미매핑", "매핑 완료", "제외", "확인 필요", "매핑 오류", *RECEIVE_FILTERS])
        self.tab_filters = ["전체 상태", "매핑 완료"]
        self.filter.setMinimumWidth(124)
        toolbar.addWidget(self.filter)
        self.found = label("0개", "muted")
        toolbar.addWidget(self.found)
        body.addLayout(toolbar)
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.setUniformRowHeights(True)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.header().setStretchLastSection(False)
        body.addWidget(self.table)
        self.empty = label("수신기에서 저장한 USDA를 여세요.", "muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        QVBoxLayout(self.table.viewport()).addWidget(self.empty)
        split.addWidget(right)
        self.columns = TableLayout(self.table, "translator", split)

        self.precision = PrecisionBox(self.columns.settings, 8)
        self.precision.currentIndexChanged.connect(lambda: self.update_rows() if self.snapshot else None)
        toolbar.insertWidget(1, self.precision)
        self.original = QFrame()
        self.original.setObjectName("editor")
        layout.addWidget(self.original)
        original = QGridLayout(self.original)
        original.setContentsMargins(12, 7, 12, 7)
        original.setHorizontalSpacing(12)
        original.setVerticalSpacing(2)
        self.detail, self.reading, self.node, self.namespace = [source_text() for _ in range(4)]
        for row, col, title, field in ((0, 0, "원본 태그", self.detail), (0, 2, "수신값", self.reading),
                                       (1, 0, "NodeId", self.node), (1, 2, "Namespace URI", self.namespace)):
            original.addWidget(label(title, "section" if not row else "muted"), row, col)
            original.addWidget(field, row, col+1)
            field.setAccessibleName(title)
        original.setColumnStretch(1, 3)
        original.setColumnStretch(3, 2)
        self.editor = QFrame()
        self.editor.setObjectName("editor")
        layout.addWidget(self.editor)
        edit = QGridLayout(self.editor)
        edit.setHorizontalSpacing(10)
        edit.setContentsMargins(12, 7, 12, 10)
        self.input_unit = entry("원본 단위")
        self.input_unit.setAccessibleName("원본 단위")
        self.input_unit.setToolTip("수신 단위가 비어 있으면 확인한 단위를 입력하세요. 0~1 비율은 fraction입니다.")
        self.input_unit.textEdited.connect(self.mark_edited)
        self.input_unit.returnPressed.connect(self.apply)
        edit.addWidget(label("원본 단위"), 1, 2)
        edit.addWidget(self.input_unit, 2, 2)
        edit.setColumnStretch(2, 2)
        self.inputs = []
        for col, (name, hint, width) in enumerate((("측정 대상", "", 3), ("측정 항목", "", 3),
                                                   ("출력 단위", "", 2), ("설명", "선택 사항", 4))):
            col = col if col < 2 else col + 1
            if col == 3:
                unit_header = QHBoxLayout()
                unit_header.addWidget(label(name))
                unit_header.addSpacing(8)
                unit_header.addStretch()
                edit.addLayout(unit_header, 1, col)
            else:
                edit.addWidget(label(name), 1, col)
            field = entry(hint)
            field.setAccessibleName(name)
            field.textEdited.connect(self.mark_edited)
            field.returnPressed.connect(self.apply)
            edit.addWidget(field, 2, col)
            edit.setColumnStretch(col, width)
            self.inputs.append(field)
        self.setTabOrder(self.inputs[1], self.input_unit)
        self.setTabOrder(self.input_unit, self.inputs[2])
        self.completions = []
        for field in self.inputs[:3]:
            model = QStringListModel(field)
            completer = QCompleter(model, field)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            completer.activated.connect(self.mark_edited)
            field.setCompleter(completer)
            self.completions.append(model)
        self.unitless = QCheckBox("단위 없음")
        self.unitless.clicked.connect(self.mark_edited)
        self.unitless.setToolTip("서버가 단위를 보내지 않고, 실제로도 단위가 없는 값에만 사용합니다.")
        unit_header.addWidget(self.unitless)
        self.inputs[2].setToolTip("비우면 원본 단위를 사용합니다. fraction을 %로 지정하면 100을 곱합니다.")
        for field in self.inputs[:2]:
            field.textChanged.connect(self.enable_apply)
        self.apply_button = button("매핑 적용", self.apply, True)
        self.clear_button = button("매핑 해제", self.clear_rule)
        self.cancel_button = button("입력 취소", self.cancel_draft)
        self.cancel_button.setToolTip("이 행에 입력한 변경 취소 (Esc)")
        edit.addWidget(self.apply_button, 2, 5)
        edit.addWidget(self.clear_button, 2, 6)
        edit.addWidget(self.cancel_button, 2, 6)
        self.exclude_button = button("매핑 제외", self.exclude)
        self.exclude_button.setToolTip("계속 수신하면서 매핑에서만 제외합니다.")
        edit.addWidget(self.exclude_button, 2, 7)
        self.note = label("", "muted")
        self.note.setWordWrap(True)
        self.note.setMinimumHeight(self.note.fontMetrics().height())
        footer = QHBoxLayout()
        layout.addLayout(footer)
        footer.addWidget(self.note, 1)
        self.summary = label("", "muted")
        footer.addWidget(self.summary)
        self.tree.currentItemChanged.connect(self.filter_rows)
        self.filter.currentIndexChanged.connect(self.filter_rows)
        self.search.textChanged.connect(self.filter_rows)
        self.table.currentItemChanged.connect(self.select_tag)
        self.tabs.currentChanged.connect(self.set_mode)
        self.set_mode(0)
        self.controls()
        self.resuming = False
        if file_input:
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.poll)
            self.timer.setInterval(1000)
            self.watcher = QFileSystemWatcher(self)
            self.changed = QTimer(self)
            self.changed.setSingleShot(True)
            self.changed.timeout.connect(self.poll)
            self.watcher.directoryChanged.connect(self.schedule_read)
            self.watcher.fileChanged.connect(self.schedule_read)

    def schedule_read(self, *_):
        if self.file and not self.paused and not self.changed.isActive():
            self.changed.start(25)

    def focus_issue(self, title):
        if self.ready():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
            self.search.clear()
            self.filter.setCurrentText(title)

    def cancel_draft(self):
        self.edit_row()
        self.message("입력을 취소했습니다.")

    def message(self, text, error=False):
        self.note.setText(str(text))
        self.note.setObjectName("error" if error else "muted")
        self.note.style().polish(self.note)

    def controls(self):
        ready = bool(self.snapshot and self.rows)
        for widget in (self.open_json, self.template_button, self.import_button, self.absent_button, self.recent,
                       self.result_button, self.filtered_button, self.tree, self.search, self.filter,
                       *self.alerts.values()):
            widget.setEnabled(ready and not self.form_dirty)
        self.table.setEnabled(ready)
        if self.file_input:
            self.close_file.setEnabled(bool(self.file))
            self.pause_button.setEnabled(bool(self.file and (self.snapshot or self.paused)))
            self.pause_button.setText("화면 갱신 재개" if self.paused else "화면 일시정지")
        self.undo_button.setEnabled(bool(ready and not self.form_dirty and self.undo_stack))
        self.redo_button.setEnabled(bool(ready and not self.form_dirty and self.redo_stack))
        backup = bool(not self.snapshot and self.source and self.rules)
        self.save_json.setEnabled((ready and not self.form_dirty) or backup)
        self.save_json.setText("JSON 사본 저장" if backup else "JSON 저장")
        editing = ready and self.current in self.items and not self.items[self.current].isHidden() and not self.mode
        for field in self.inputs:
            field.setEnabled(editing)
        unknown = editing and not self.snapshot.tags[self.current].unit.strip()
        self.unitless.setVisible(unknown)
        self.inputs[2].setEnabled(editing and not (unknown and self.unitless.isChecked()))
        self.input_unit.setEnabled(unknown and not self.unitless.isChecked())
        self.enable_apply()
        self.clear_button.setEnabled(editing and self.current in self.rules)
        self.clear_button.setVisible(not self.form_dirty)
        self.cancel_button.setVisible(self.form_dirty)
        excluded = self.current in self.rules and self.rules[self.current].excluded
        self.clear_button.setText("제외 해제" if excluded else "매핑 해제")
        self.exclude_button.setEnabled(editing and not excluded and not self.form_dirty)
        name = self.mapping_path.name if self.mapping_path else "새 매핑" if self.source else ""
        text = name + ("  ·  JSON 저장 전" if self.dirty else "")
        if self.map_name.text() != text:
            self.map_name.setText(text)
        self.map_name.setToolTip(str(self.mapping_path or ""))
        self.recent.setVisible(bool(self.recent_path and self.mapping_path != self.recent_path))

    def enable_apply(self):
        self.apply_button.setEnabled(all(f.isEnabled() and f.text().strip() for f in self.inputs[:2]))

    def mark_edited(self):
        self.form_dirty = True
        self.controls()
        hint = ""
        if self.snapshot and self.current in self.snapshot.tags and not self.unitless.isChecked():
            hint = percent_preview(self.snapshot.tags[self.current], self.input_unit.text().strip(), self.inputs[2].text())
        self.message(hint)

    def ask(self, title, text, ok, details=""):
        if details:
            dialog = QDialog(self)
            dialog.setWindowTitle(title)
            dialog.resize(660, 370)
            layout = QVBoxLayout(dialog)
            layout.addWidget(label(text))
            review = QPlainTextEdit()
            review.setReadOnly(True)
            review.setPlainText(details)
            layout.addWidget(review)
            actions = QHBoxLayout()
            actions.addStretch()
            actions.addWidget(button(ok, dialog.accept, True))
            cancel = button("취소", dialog.reject)
            cancel.setDefault(True)
            actions.addWidget(cancel)
            layout.addLayout(actions)
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
            dialog.deleteLater()
            return accepted
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        yes = box.addButton(ok, QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.exec()
        return box.clickedButton() == yes

    def discard(self):
        return not (self.dirty or self.form_dirty) or self.ask(
            "매핑 설정", "아직 적용하거나 저장하지 않은 변경 사항이 있습니다.", "변경 사항 버리기")

    def pick_usda(self):
        path, _ = QFileDialog.getOpenFileName(self, "수신기 USDA 열기", "", "USDA (*.usda)")
        if path:
            self.load(path)

    def load(self, path):
        reader = SnapshotFile(Path(path).resolve())
        try:
            snapshot = reader.read()
        except Exception as exc:
            self.message(f"수신기 USDA를 열 수 없습니다. {exc}", True)
            return
        if not self.discard():
            return
        self.reset_file()
        self.file, self.source = reader, snapshot.source
        self.path.setText(str(reader.path))
        self.path.setToolTip(snapshot.source)
        recent = self.columns.settings.value(self.settings_key(), "", type=str)
        if recent and Path(recent).is_file():
            self.recent_path = Path(recent)
            self.recent.setToolTip(f"이 서버에서 마지막으로 사용한 매핑을 확인합니다.\n{recent}")
        self.refresh(snapshot)
        self.resume()
        self.message("‘매핑 Excel 만들기’로 전체 태그를 내보내거나 작성한 매핑 Excel을 불러오세요.")

    def settings_key(self):
        return "mapping/" + sha256(self.source.encode()).hexdigest()

    def remember(self, path):
        self.mapping_path = self.recent_path = Path(path).resolve()
        self.saved_rules = self.rules
        self.dirty = False
        self.columns.settings.setValue(self.settings_key(), str(self.mapping_path))
        self.recent.setToolTip(str(self.mapping_path))
        self.controls()

    def unwatch(self):
        if not self.file_input:
            return
        self.timer.stop()
        self.changed.stop()
        self.future = None
        self.resuming = False
        watched = self.watcher.directories() + self.watcher.files()
        if watched:
            self.watcher.removePaths(watched)

    def resume(self):
        self.paused = False
        self.watcher.addPaths([str(self.file.path.parent), str(self.file.path)])
        self.timer.start()

    def toggle_pause(self):
        if not self.file:
            return
        if self.paused:
            self.resume()
            self.resuming = True
            self.live.setText("최신 파일 확인 중")
            self.poll()
        elif self.snapshot:
            self.unwatch()
            self.paused = True
            self.refresh(self.snapshot)
        self.controls()

    def close_usda(self):
        if self.discard():
            self.reset_file()

    def reset_file(self):
        self.unwatch()
        self.file = self.snapshot = self.mapping_path = self.recent_path = self.source = None
        self.paused = self.form_dirty = self.dirty = False
        self.status = ""
        self.saved_rules, self.rules, self.rows, self.receiving = {}, {}, {}, {}
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.suggestions()
        self.current = self.layout_key = None
        with QSignalBlocker(self.tree), QSignalBlocker(self.table):
            self.tree.clear()
            self.table.clear()
            self.items.clear()
            self.tree_keys.clear()
        if self.file_input:
            self.path.clear()
            self.path.setToolTip("")
        self.search.clear()
        self.tabs.setCurrentIndex(0)
        self.tab_filters = ["전체 상태", "매핑 완료"]
        self.filter.setCurrentIndex(0)
        self.edit_row()
        for widget in (*self.alerts.values(), self.absent_button):
            widget.hide()
        self.health.clear()
        self.live.setText("파일 대기")
        self.live.setToolTip("")
        self.found.setText("0개")
        self.summary.clear()
        self.message("")
        self.empty.setText("수신기에서 저장한 USDA를 여세요.")
        self.empty.show()

    def poll(self):
        if not self.file or self.paused:
            return
        if self.future is not None:
            self.schedule_read()
            return
        if str(self.file.path) not in self.watcher.files():
            self.watcher.addPath(str(self.file.path))
        self.future = self.pool.submit(self.file.read)
        QTimer.singleShot(20, self.finish_read)

    def finish_read(self):
        future = self.future
        if future is None:
            return
        if not future.done():
            QTimer.singleShot(30, self.finish_read)
            return
        self.future = None
        resuming, self.resuming = self.resuming, False
        try:
            snapshot = future.result()
        except Exception as exc:
            self.health.clear()
            self.live.setToolTip("")
            self.live.setText("파일 읽기 실패")
            self.message(f"USDA 읽기 실패 · 매핑 사본 저장 가능   {exc}", True)
            self.snapshot = self.layout_key = None
            self.summary.clear()
            self.found.setText("—")
            for widget in (*self.alerts.values(), self.absent_button):
                widget.hide()
            self.update_source()
            with QSignalBlocker(self.table):
                for item in self.items.values():
                    item.setHidden(True)
            self.empty.setText("파일을 읽을 때까지 값 표시를 중지합니다.")
            self.empty.show()
            self.controls()
            return
        if self.snapshot is None:
            self.message("USDA를 다시 읽었습니다.")
        if snapshot is not self.snapshot or self.status != publication_status(snapshot, 10) or resuming:
            self.refresh(snapshot)

    def refresh(self, snapshot, measurements=None):
        self.snapshot = snapshot
        if not self.paused:
            if measurements is None:
                self.status = publication_status(snapshot, 10)
            else:
                self.status = "Live" if snapshot.connection == "Connected" else snapshot.connection
        self.rows = (preview(snapshot, self.status, self.rules) if measurements is None
                     else {(snapshot.source, m.namespace_uri, m.identifier): m for m in measurements})
        self.receiving = {k: receive_issue(s, self.rows[k].status) if self.status == "Live" else ""
                          for k, s in snapshot.tags.items()}
        active = self.status == "Live" and not self.paused and not self.resuming
        count = sum(not issue for issue in self.receiving.values())
        self.health.setText(f"수신 정상 {count:,} / {len(self.rows):,}" if active else "")
        stamp = korea_time(snapshot.published_at)[11:19] + " KST"
        state = "수신기 저장 시각" if self.status == "Live" else LIVE.get(self.status, self.status)
        if self.status == "Stopped":
            state = "수신기 저장 중지 · 마지막 저장값"
        if self.paused:
            state = "화면 일시정지 · " + ("화면 기준" if self.status == "Live" else state)
        self.live.setText(f"{state}    {stamp}" if not self.resuming else "최신 파일 확인 중")
        period = f"\n저장 주기 {snapshot.period_seconds:g}초" if snapshot.period_seconds else ""
        self.live.setToolTip(f"{snapshot.source}\n수신기가 USDA에 기록한 시각 (KST)  {korea_time(snapshot.published_at)}{period}")
        shape = {key: (signature(s), s.display_name, s.server_name, s.path_text) for key, s in snapshot.tags.items()}
        if shape != self.layout_key:
            self.layout_key = shape
            multiple = len({k[1] for k in shape}) > 1
            if multiple != self.show_uri:
                self.show_uri = multiple
                self.configure_table()
            self.rebuild()
        else:
            self.update_rows()
        self.controls()

    def set_mode(self, index):
        if self.form_dirty and index != self.mode:
            with QSignalBlocker(self.tabs):
                self.tabs.setCurrentIndex(self.mode)
            self.message("입력한 내용을 먼저 적용하세요. Esc를 누르면 입력을 취소합니다.", True)
            return
        self.tab_filters[self.mode] = self.filter.currentText()
        self.mode = index
        with QSignalBlocker(self.filter):
            self.filter.setCurrentText(self.tab_filters[index])
        self.original.setVisible(not index or self.current is not None)
        self.editor.setVisible(not index)
        for widget in (self.template_button, self.import_button, self.undo_button, self.redo_button):
            widget.setVisible(not index)
        self.result_button.setVisible(bool(index))
        self.filtered_button.setVisible(False)
        self.configure_table()
        if self.snapshot:
            self.update_rows()
            self.edit_row()
            self.message("")
        self.controls()

    def configure_table(self):
        if self.mode:
            key = "results_kst"
            layout = ((158, 140, 110, 77, 85, 105, 158, 183, 135),
                      (4, 2, 1, 1, 1, 2, 3, 4, 1), (0, 1, 2, 3, 4, 8, 7, 6, 5),
                      (142, 137, 102, 68, 77, 83, 105, 123, 129))
            headers = ["측정 대상", "측정 항목", "값", "단위", "상태", "설명", "서버 경로", "원본 태그", "수신 시각 (KST)"]
        else:
            key = "mapping_id"
            layout = ((194, 110, 137, 102, 132, 135, 88, 104, 91),
                      (4, 2, 3, 1, 2, 2, 1, 1, 1), (1, 0, 2, 3, 8, 4, 5, 6, 7),
                      (150, 88, 112, 92, 103, 109, 78, 90, 80))
            headers = ["서버 경로", "원본 태그", "NodeId", "수신값", "측정 대상", "측정 항목",
                       "출력 단위", "매핑 상태", "원본 단위"]
        widths, weights, order, compact = layout
        if self.show_uri:
            key += "_uri"
            headers.append("Namespace URI")
            after = 7 if self.mode else 3
            order = (*order[:after], len(widths), *order[after:])
            widths, weights, compact = (*widths, 180), (*weights, 3), (*compact, 148)
        if not self.file_input:
            # Keep both the status and the current unit visible on small Bridge windows.
            key = "bridge_" + key
            if self.mode:
                widths = (*widths[:4], 110, *widths[5:])
                compact = (*compact[:4], 104, *compact[5:])
            else:
                order = (*order[:2], 7, *order[2:-1])
                widths = (*widths[:7], 110, widths[8], *widths[9:])
                compact = (*compact[:7], 104, compact[8], *compact[9:])
        if self.mapping_backend:
            key += "_origin"
            if not self.mode:
                # Keep names and mappings readable. The full address is in the details panel.
                order = (1, 0, 7, 4, 5, 6, 3, 8, 2) + ((9,) if self.show_uri else ())
                widths = (220, 184, 170, 110, 160, 150, 90, 110, 96, *widths[9:])
                compact = (155, 166, 140, 98, 143, 134, 82, 104, 90, *compact[9:])
            headers.append("데이터 출처")
            widths, weights, compact = (*widths, 120), (*weights, 1), (*compact, 104)
            pos = 0 if self.mode else 2
            order = (*order[:pos], len(widths) - 1, *order[pos:])
        self.columns.configure(key, widths, weights, order, compact)
        self.table.setHeaderLabels(headers)
    def rebuild(self):
        old_key = self.current
        was_unitless = self.unitless.isChecked()
        draft = [field.text() for field in self.inputs] if self.form_dirty else None
        draft_unit = self.input_unit.text() if self.input_unit.isEnabled() else ""
        previous = self.tree.currentItem()
        choice = previous.data(0, ROLE) if previous else ()
        with QSignalBlocker(self.tree), QSignalBlocker(self.table):
            self.tree.clear()
            self.table.clear()
            self.items.clear()
            self.tree_keys.clear()
            root = QTreeWidgetItem(self.tree, [f"전체 태그 ({len(self.rows)})"])
            root.setData(0, ROLE, ())
            nodes = {(): root}
            self.tree_keys[()] = set(self.rows)
            for key, sample in sorted(self.snapshot.tags.items(),
                                      key=lambda pair: (natural_key(pair[1].path_text),
                                                        natural_key(pair[1].display_name), pair[0])):
                item = TagItem(self.table)
                item.setData(0, ROLE, key)
                self.items[key] = item
                for path in sample.paths or [()]:
                    prefix = ()
                    for seg in path[:-1] or [None]:
                        addr = (seg.namespace_uri, seg.identifier) if seg else ("", "")
                        parent, prefix = prefix, (*prefix, addr)
                        if prefix not in nodes:
                            node = QTreeWidgetItem(nodes[parent], [seg.name if seg else "경로 미확인"])
                            node.setData(0, ROLE, prefix)
                            node.setToolTip(0, "\n".join(addr))
                            nodes[prefix] = node
                            self.tree_keys[prefix] = set()
                        self.tree_keys[prefix].add(key)
            self.tree.expandToDepth(2)
            self.tree.setCurrentItem(nodes.get(choice, root))
        self.current = None
        self.form_dirty = False
        self.update_rows()
        self.edit_row()
        if old_key in self.items and not self.items[old_key].isHidden():
            self.table.setCurrentItem(self.items[old_key])
            if draft:
                for field, text in zip(self.inputs, draft):
                    field.setText(text)
                if not self.snapshot.tags[old_key].unit:
                    self.input_unit.setText(draft_unit)
                self.unitless.setChecked(was_unitless and not self.snapshot.tags[old_key].unit)
                self.form_dirty = True
                self.message("원본 정보가 바뀌었습니다. 입력 내용을 확인한 뒤 다시 적용하세요.", True)
        elif draft:
            self.message("편집 중인 태그가 목록에서 빠져 적용하지 않았습니다.", True)

    def category(self, key):
        row = self.rows[key]
        if row.status == "Excluded":
            return "제외"
        if row.status in REVIEW:
            return "확인 필요"
        if row.status in ISSUES:
            return "매핑 오류"
        if key in self.rules:
            return "매핑 완료"
        return "미매핑"

    def update_rows(self):
        reorder = False
        totals = Counter()
        counts = dict.fromkeys(RECEIVE_FILTERS, 0)
        for key, item in self.items.items():
            m = self.rows[key]
            s = self.snapshot.tags[key]
            rule = self.rules.get(key)
            desc = rule.description if rule else ""
            category = self.category(key)
            totals[category] += 1
            problem = self.receiving.get(key)
            if problem:
                counts[problem] += 1
            code = s.server_name or s.browse_name or s.display_name or key[2]
            info = f"{s.path_text or '경로 미확인'}\n{key[1]}\n{key[2]}\n{s.data_type}  {s.quality}"
            if s.received_at:
                info += f"\n수신 시각 (KST)  {korea_time(s.received_at)}"
            state = LIVE.get(m.status, m.status)
            output_unit = "단위 없음" if rule and rule.unitless else m.unit
            if self.paused and m.status == "Live":
                state = "일시정지"
            if problem and m.status not in ISSUES and m.target:
                state = problem
            if self.mode:
                reorder |= item.set_order((1, not m.target, natural_key(m.target), natural_key(m.quantity),
                                           natural_key(code), key))
                values = (m.target, m.quantity if m.target else "", self.precision.display(m.value), output_unit, state, desc, location(s), code, korea_time(s.received_at)[11:19] or "—")
            else:
                reorder |= item.set_order((0, natural_key(s.path_text), natural_key(code), key))
                values = (location(s), code, key[2], self.precision.display(s.value), m.target,
                          m.quantity if m.target else "", output_unit, state if m.status in ISSUES else category,
                          s.unit or (rule.input_unit if rule else "") or "미제공")
            if self.mapping_backend:
                col = 0 if self.mode else 4
                values = (*values[:col], getattr(rule, "target_text", values[col]), *values[col+1:])
            if self.show_uri:
                values += (key[1],)
            if self.mapping_backend:
                values += (getattr(rule, "origin", "") or "—",)
            for col, text in enumerate(values):
                shown = text
                if col == (0 if self.mode else 4) and getattr(rule, "extra_targets", ()):
                    shown = f"{rule.target} 외 {len(rule.extra_targets)}개"
                if item.text(col) != shown:
                    item.setText(col, shown)
                raw = m.value if self.mode else s.value
                tooltip = (str(raw) if col == (2 if self.mode else 3) and raw is not None else text) + "\n" + info
                if item.toolTip(col) != tooltip:
                    item.setToolTip(col, tooltip)
            color = ("#63716e" if category == "제외" else "#a44425" if m.status in ISSUES or problem
                     else "#905618" if not m.target else "#176147")
            for col in range(len(values)):
                pen = QColor(color if col in ((4,) if self.mode else (4, 7)) else "#1c3330")
                if item.foreground(col).color() != pen:
                    item.setForeground(col, pen)
        if reorder:
            self.table.sortItems(0, Qt.SortOrder.AscendingOrder)
            self.items = dict(sorted(self.items.items(), key=lambda pair: pair[1].order))
        missing = len(self.rules.keys() - self.snapshot.tags.keys())
        self.show_totals(totals)
        for name, count in counts.items():
            self.alerts[name].setText(f"{name} {count:,}개")
            self.alerts[name].setVisible(bool(count))
        self.absent_button.setVisible(bool(missing))
        self.absent_button.setText(f"누락 {missing}개 확인")
        self.filter_rows()

    def show_totals(self, totals):
        self.summary.setText(f"전체 {len(self.rows):,}    매핑 완료 {totals['매핑 완료']:,}    미매핑 {totals['미매핑']:,}    "
                             f"제외 {totals['제외']:,}    확인 필요 {totals['확인 필요']:,}    오류 {totals['매핑 오류']:,}")
        self.summary.setStyleSheet("color:#983310" if totals["매핑 오류"] else "")

    def matches_origin(self, key):
        return True

    def filter_rows(self, *_):
        if not self.snapshot:
            return
        node = self.tree.currentItem()
        prefix = node.data(0, ROLE) if node else ()
        visible = self.tree_keys.get(prefix, set())
        words = search_words(self.search.text())
        category = self.filter.currentText() if self.filter.currentIndex() else ""
        total = 0
        self.filtered_out = Counter()
        for key, item in self.items.items():
            m, s = self.rows[key], self.snapshot.tags[key]
            same_status = (self.receiving.get(key) if category in RECEIVE_FILTERS else self.category(key))
            show = key in visible and self.matches_origin(key)
            if show and words:
                rule = self.rules.get(key)
                text = " ".join((key[2], s.display_name, s.browse_name, s.server_name,
                                 getattr(rule, "target_text", m.target), getattr(rule, "origin", ""), m.quantity, rule.description if rule else "")).casefold()
                other = [word for word in words if not contains_word(text, word)
                         and (word.isdecimal() or word not in key[1].casefold())]
                if other:
                    show = any(tuple((n.namespace_uri, n.identifier) for n in route[:len(prefix)]) == prefix
                               and all(contains_word(" ".join(n.name for n in route).casefold(), word) for word in other)
                               for route in s.paths)
            if show and category and category != same_status:
                self.filtered_out[self.category(key)] += 1
                show = False
            item.setHidden(not show)
            if show and len(s.paths) > 1:
                item.setText(6 if self.mode else 0, location(s, prefix, words))
            total += int(show)
        self.found.setText(f"{total:,} / {len(self.rows):,}개")
        count = sum(self.category(k) == "매핑 완료" for k in self.rows)
        self.export_all.setText(f"전체 태그 ({len(self.rows):,}개)")
        self.export_mapped.setText(f"매핑 완료 ({count:,}개)")
        self.export_mapped.setEnabled(count > 0)
        self.export_mapped.setVisible(count < len(self.rows))
        same_as_mapped = category == "매핑 완료" and total == count
        self.filtered_button.setVisible(bool(self.mode and 0 < total < len(self.rows) and not same_as_mapped))
        self.filtered_button.setText(f"현재 목록 ({total:,}개)")
        if self.mode and category == "매핑 완료" and not count:
            self.empty.setText("‘태그 매핑’에서 매핑 Excel이나 저장한 JSON을 불러오세요.")
        else:
            self.empty.setText("조건에 맞는 태그가 없습니다.")
        self.empty.setVisible(not total)
        if self.current in self.items and self.items[self.current].isHidden() and not self.form_dirty:
            self.table.setCurrentItem(None)
            self.current = None
            self.edit_row()
        elif self.form_dirty:
            self.controls()
        self.update_source()

    def select_tag(self, item, previous):
        if self.form_dirty and previous and previous is not item and not self.ask(
                "입력 중인 매핑", "현재 태그에 적용하지 않은 내용이 있습니다.", "입력 취소 후 이동"):
            with QSignalBlocker(self.table):
                self.table.setCurrentItem(previous)
            return
        self.current = item.data(0, ROLE) if item else None
        self.edit_row()

    def update_source(self):
        fields = (self.detail, self.reading, self.node, self.namespace)
        has_tag = self.snapshot is not None and self.current in self.rows
        self.original.setVisible(not self.mode or has_tag)
        if not has_tag:
            for field in fields:
                field.clear()
                field.setToolTip("")
            return
        key = self.current
        sample = self.snapshot.tags[key]
        item = self.items[key]
        node = self.tree.currentItem()
        prefix = node.data(0, ROLE) if node else ()
        path = location(sample, prefix, search_words(self.search.text()), full=True)
        name = item.text(7 if self.mode else 1)
        original = str(sample.value) if sample.value is not None else "—"
        if type(sample.value) is float and sample.value == 0:
            original = "0"
        value = f"{original}  {sample.unit or '(단위 미제공)'}"
        if sample.unit:
            value += "   ·   " + ("서버 제공" if sample.server_unit else "수신기 지정")
        elif (rule := self.rules.get(key)) and rule.unit:
            source = rule.input_unit or rule.unit
            value = f"{original}  {source}   ·   매핑에서 지정"
            if source != rule.unit:
                value += f" → {rule.unit}"
        if self.mode and sample.quality:
            value += f"   ·   {sample.quality}"
        values = (f"{name}    ·    {path}", value, key[2], key[1])
        for field, text in zip(fields, values):
            if field.text() != text:
                field.setText(text)
                field.setCursorPosition(0)
                field.setToolTip(text)
        self.detail.setToolTip(sample.path_text or name)
        self.reading.setToolTip(f"{value}\n서버 단위  {sample.server_unit or '미제공'}\n수신 시각 (KST)  {korea_time(sample.received_at) or "—"}\n{sample.quality}")

    def edit_row(self):
        self.form_dirty = False
        values = ("", "", "", "")
        self.update_source()
        self.unitless.setChecked(False)
        self.input_unit.clear()
        self.inputs[2].setPlaceholderText("원본 단위 유지")
        if self.snapshot and self.current in self.rows:
            key = self.current
            sample, rule = self.snapshot.tags[key], self.rules.get(key)
            m = self.rows[key]
            if rule:
                values = (getattr(rule, "target_text", rule.target), rule.quantity, rule.unit, rule.description)
                self.unitless.setChecked(rule.unitless and not sample.unit.strip())
            self.input_unit.setText(sample.unit or (rule.input_unit if rule else ""))
            if m.status == "Mapping changed":
                self.message("경로, 자료형 또는 단위가 바뀌었습니다. 원본 정보를 확인한 뒤 다시 적용하세요.", True)
        for field, value in zip(self.inputs, values):
            field.setText(value)
        self.inputs[0].setCursorPosition(0)
        self.controls()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.form_dirty:
            self.cancel_draft()
        else:
            super().keyPressEvent(event)

    def suggestions(self):
        for model, field in zip(self.completions, ("target", "quantity", "unit")):
            values = {getattr(rule, field) for rule in self.rules.values()}
            model.setStringList(sorted(values - {""}, key=natural_key))

    def replace_rules(self, updated, record=True):
        if record and self.rules != updated:
            self.undo_stack.append((self.rules, self.mapping_path, self.saved_rules))
            del self.undo_stack[:-50]
            self.redo_stack.clear()
        self.rules = updated
        self.suggestions()
        self.form_dirty = False
        self.dirty = self.rules != self.saved_rules
        self.refresh(self.snapshot)
        self.edit_row()

    def history(self, redo):
        stack, other = (self.redo_stack, self.undo_stack) if redo else (self.undo_stack, self.redo_stack)
        if stack and self.ready():
            other.append((self.rules, self.mapping_path, self.saved_rules))
            restored, path, baseline = stack.pop()
            if self.mapping_path != path:
                self.mapping_path, self.saved_rules = path, baseline
            self.replace_rules(restored, record=False)
            self.message("다시 실행" if redo else "실행 취소")

    def exclude(self):
        key = self.current
        if self.ready() and key in self.rows:
            rule = self.rules.get(key)
            self.replace_rules(self.rules | {key: make_exclusion(self.snapshot.tags[key], rule.description if rule else "")})
            self.message(f"{key[2]}  ·  매핑 제외")

    def apply(self):
        key = self.current
        if not self.snapshot or key not in self.items or self.items[key].isHidden():
            self.message("목록에 보이는 태그를 선택한 뒤 적용하세요.", True)
            return
        try:
            target, quantity, unit, desc = (f.text() for f in self.inputs)
            unitless = self.unitless.isVisibleTo(self) and self.unitless.isChecked()
            source = "" if unitless else self.input_unit.text().strip()
            if not source and unit and not unitless:
                raise ValueError("원본 단위를 먼저 입력하세요. 같은 단위로 표시할 때는 출력 단위를 비웁니다.")
            rule = self.create_rule(self.snapshot.tags[key], target, quantity, "" if unitless else unit, desc,
                             unitless=unitless, input_unit=source)
            if not self.mapping_backend and any(k != key and (m.target, m.quantity) == rule.output for k, m in self.rows.items()):
                raise ValueError(f"{rule.target} / {rule.quantity}에 이미 연결한 태그가 있습니다.")
            updated = self.rules | {key: rule}
            self.validate_rules(self.snapshot.source, updated)
        except ValueError as exc:
            self.message(exc, True)
            return
        self.replace_rules(updated)
        if not rule.unit and not rule.unitless:
            self.message("원본 단위를 입력하거나 ‘단위 없음’을 선택해야 값이 표시됩니다.", True)
        else:
            self.message(f"{key[2]}  →  {rule.target} / {rule.quantity}  {rule.unit}")

    def clear_rule(self):
        if self.current in self.rules:
            self.replace_rules({key: r for key, r in self.rules.items() if key != self.current})
            self.message(f"{self.current[2]}  ·  미매핑" if self.current else "미매핑")

    def ready(self):
        if self.form_dirty:
            self.message("‘매핑 적용’을 누르거나 Esc로 입력을 취소하세요.", True)
            return False
        return bool(self.snapshot and self.rows)

    def review_absent(self):
        if not self.ready():
            return
        missing = self.rules.keys() - self.snapshot.tags.keys()
        details = "\n".join(f"{self.rules[k].target} / {self.rules[k].quantity}    {k[1]}    {k[2]}"
                            for k in sorted(missing))
        if self.ask("누락된 태그", f"설정에 있는 태그 {len(missing)}개가 현재 USDA에 없습니다.\n"
                    "수신기에서 일시적으로 제외했다면 설정을 유지하세요.", "누락된 매핑 삭제", details):
            if not self.snapshot or missing & self.snapshot.tags.keys():
                self.message("태그 목록이 변경됐습니다. 누락 항목을 다시 확인하세요.", True)
                return
            self.replace_rules({key: rule for key, rule in self.rules.items() if key not in missing})
            self.message(f"누락된 매핑 {len(missing)}개를 제외했습니다. 파일에 반영하려면 JSON을 저장하세요.")

    def save_path(self, title, name, kind):
        dialog = QFileDialog(self, title)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setDefaultSuffix(kind)
        dialog.setNameFilter(f"{kind.upper()} (*.{kind})")
        dialog.selectFile(name)
        if dialog.exec():
            return Path(dialog.selectedFiles()[0])
        return None

    def save_current(self):
        if not self.save_json.isEnabled():
            return
        if self.mapping_path and self.ready():
            self.write_json(self.mapping_path)
        else:
            self.save_json_as()

    def save_json_as(self):
        backup = self.snapshot is None
        if backup and not (self.rules and self.source):
            return
        if not backup and not self.ready():
            return
        name = "tag-mapping-copy.json" if backup else "tag-mapping.json"
        path = self.save_path("매핑 설정 JSON 저장", name, "json")
        if path:
            self.write_json(path, backup)

    def original_tags(self):
        if not self.snapshot:
            return {}
        return {key: dict(browse_name=s.browse_name, display_name=s.server_name,
                          paths=[[part.name for part in path] for path in s.paths],
                          data_type=s.data_type, server_unit=s.server_unit)
                for key, s in self.snapshot.tags.items()
                if key in self.rules and self.rules[key].matches(s)}

    def write_json(self, path, backup=False):
        try:
            self.save_mapping(path, self.source, self.rules, originals=self.original_tags())
        except Exception as exc:
            self.message(f"매핑을 저장하지 못했습니다. {exc}", True)
            return
        if backup:
            self.message(f"적용한 매핑 {len(self.rules)}개를 사본으로 저장했습니다. 입력 중인 내용은 제외됩니다. {path}")
        else:
            previous = self.mapping_path
            self.remember(path)
            for stack in (self.undo_stack, self.redo_stack):
                for i, (rules, old_path, baseline) in enumerate(stack):
                    if old_path == previous:
                        stack[i] = (rules, self.mapping_path, self.saved_rules)
            self.message(f"{path.name} 저장 완료")

    @staticmethod
    def describe(rule):
        if not rule:
            return "미매핑"
        if rule.excluded:
            return "제외"
        unit = rule.unit or ("단위 없음" if rule.unitless else "단위 미확인")
        if rule.input_unit and rule.input_unit != unit:
            unit = f"{rule.input_unit} → {unit}"
        return f"{rule.target} / {rule.quantity}  {unit}" + (f"  ·  {rule.description}" if rule.description else "")

    def changes(self, updated, missing, changed):
        added = updated.keys() - self.rules.keys()
        removed = self.rules.keys() - updated.keys()
        modified = {k for k in updated.keys() & self.rules.keys() if self.rules[k] != updated[k]}
        same = len(updated) - len(added) - len(modified)
        summary = (f"신규 {len(added)}개   변경 {len(modified)}개   해제 {len(removed)}개   변경 없음 {same}개\n"
                   f"현재 USDA에 없음 {len(missing)}개   원본 확인 필요 {len(changed)}개")
        excluded = sum(r.excluded and k in self.rows for k, r in updated.items())
        if excluded:
            summary += f"   제외 설정 {excluded}개"
        lines = []
        for title, keys in (("원본 확인 필요", changed), ("현재 USDA에 없음", missing),
                            ("해제", removed), ("변경", modified), ("신규", added)):
            for key in sorted(keys):
                if title in ("신규", "변경") and (key in missing or key in changed):
                    continue
                sample = self.snapshot.tags.get(key)
                path = sample.path_text if sample else ""
                lines.append(f"[{title}]  {path}\n{key[1]}   {key[2]}\n"
                             f"{self.describe(self.rules.get(key))}   →   {self.describe(updated.get(key))}")
        return summary, "\n\n".join(lines)

    def confirm_import(self, title, source, updated, missing, changed, action, note):
        summary, detail = self.changes(updated, missing, changed)
        if source != self.snapshot.source:
            summary = (f"서버 주소가 다릅니다.\n파일    {source}\nUSDA    {self.snapshot.source}\n"
                       "같은 서버인지 확인하세요. 주소와 경로, 자료형, 단위가 일치하는 태그만 추가합니다.\n" + summary)
            action = "같은 서버로 확인 후 반영"
        before = self.layout_key
        if not self.ask(title, summary + "\n" + note, action, detail):
            return False
        if not self.snapshot or self.layout_key != before:
            self.message("원본 태그가 변경됐습니다. 파일을 다시 불러오세요.", True)
            return False
        self.replace_rules(updated)
        return True

    def load_json(self, name=None):
        if not self.ready():
            return
        if not name:
            name, _ = QFileDialog.getOpenFileName(self, "매핑 JSON 불러오기", "", "JSON (*.json)")
        if not name or not self.snapshot:
            return
        try:
            endpoint, rules = self.read_mapping(name)
            cross = endpoint != self.snapshot.source
            updated, missing, changed = {}, [], []
            for (_, uri, node), rule in rules.items():
                key = (self.snapshot.source, uri, node)
                sample = self.snapshot.tags.get(key)
                if not sample:
                    missing.append(key)
                elif not rule.matches(sample) or (cross and (not sample.paths or not sample.data_type)):
                    changed.append(key)
                elif cross:
                    updated[key] = rule
            if cross:
                if not updated:
                    raise ValueError("서버 주소가 다르고 대조할 수 있는 태그가 없습니다. 현재 매핑을 유지합니다.")
                updated = self.rules | updated
                self.validate_rules(self.snapshot.source, updated)
            else:
                updated = rules
        except Exception as exc:
            self.message(exc, True)
            return
        note = ("적용한 뒤 새 JSON 파일로 저장하세요." if cross else
                "현재 매핑을 교체합니다. 파일에만 있는 태그는 설정에 남습니다.")
        if not self.confirm_import("매핑 설정 확인", endpoint, updated, missing, changed, "불러오기", note):
            return
        if cross:
            self.mapping_path = None
            self.saved_rules = {}
            self.dirty = True
            self.controls()
            self.message("현재 서버 주소로 매핑을 적용했습니다. 새 JSON으로 저장하세요.")
        else:
            self.remember(name)
            self.saved_rules = rules.copy()
            self.dirty = self.rules != rules
            self.controls()
            self.message(f"{Path(name).name} 불러오기 완료")

    def export(self, mapping, visible=False, mapped=False):
        if not self.ready():
            return
        title, name = ("매핑 Excel 만들기", "태그_매핑.xlsx") if mapping else ("변환 결과 내보내기 (Excel)", "measurements.xlsx")
        keys = [k for k, item in self.items.items() if not item.isHidden()] if visible else None
        if mapped:
            keys = [k for k in self.items if self.category(k) == "매핑 완료"]
        if (visible or mapped) and not keys:
            return
        # Both files should describe the publication on screen when the user clicked.
        snapshot, rules, paused = self.snapshot, self.rules, self.paused
        if not mapping:
            rows = {k: self.rows[k] for k in (keys if keys is not None else self.items)}
        path = self.save_path(title, "filtered.xlsx" if visible else "mapped.xlsx" if mapped else name, "xlsx")
        if not path or not self.snapshot:
            return
        try:
            if mapping:
                template(path, snapshot, rules, backend=self.mapping_backend)
            else:
                if paused:
                    rows = {k: replace(m, status="Paused") if m.status == "Live" else m for k, m in rows.items()}
                count = export_results(path, snapshot, rules, rows, backend=self.mapping_backend)
        except Exception as exc:
            self.message(f"Excel 파일을 저장하지 못했습니다. {exc}", True)
            return
        if mapping:
            if self.mapping_backend:
                self.message(f"{path.name} 저장 · 원본 단위와 측정 대상·항목을 채우고, 출처를 구분할 때는 H열에서 선택하세요.")
            else:
                self.message(f"전체 {len(snapshot.tags):,}개 저장 · {path.name}   |   C열 원본 단위, D열 측정 대상, E열 측정 항목을 채운 뒤 ‘매핑 Excel 불러오기’를 누르세요.")
        else:
            self.message(f"{path.name} 저장 완료 · {count:,}개")

    def import_excel(self):
        if not self.ready():
            return
        name, _ = QFileDialog.getOpenFileName(self, "매핑 Excel 불러오기", "", "Excel (*.xlsx)")
        if not name or not self.snapshot:
            return
        try:
            report = inspect_template(name, self.snapshot, self.rules, backend=self.mapping_backend)
        except Exception as exc:
            self.message(str(exc).splitlines()[0], True)
            box = QMessageBox(self)
            box.setWindowTitle("Excel 매핑 확인")
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.setText(str(exc))
            if isinstance(exc, TemplateErrors):
                box.setDetailedText("\n".join(exc.issues))
                save = box.addButton("오류 목록 저장", QMessageBox.ButtonRole.ActionRole)
                box.addButton("닫기", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if isinstance(exc, TemplateErrors) and box.clickedButton() == save:
                path = self.save_path("오류 목록 저장", "mapping-errors.txt", "txt")
                if path:
                    try:
                        path.write_text("\n".join(exc.issues), encoding="utf-8-sig")
                        self.message(f"오류 {len(exc.issues)}개 저장 · {path}")
                    except OSError as err:
                        self.message(str(err), True)
            return
        before = self.layout_key
        dialog = self.review_dialog(self, Path(name).name, report)
        try:
            if not dialog.exec():
                return
            entries = dialog.selected()
        finally:
            dialog.deleteLater()
        if not self.snapshot or self.layout_key != before:
            self.message("수신 태그가 변경됐습니다. 매핑 Excel을 다시 불러오세요.", True)
            return
        if not entries:
            return
        updated = self.rules | entries
        try:
            self.validate_rules(self.snapshot.source, updated)
            self.check_import(entries, updated)
        except ValueError as exc:
            self.message(str(exc), True)
            return
        self.replace_rules(updated)
        self.search.clear()
        self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self.filter.setCurrentIndex(0)
        self.message(f"매핑 {len(entries):,}개 적용   ·   ‘변환 결과’에서 값을 확인하세요."
                     + ("   설정을 보관하려면 ‘JSON 저장’을 누르세요." if self.dirty else ""))

    review_dialog = MappingReview

    def check_import(self, entries, updated):
        outputs = {rule.output for rule in entries.values()}
        for m in translate(self.snapshot, "Live", updated):
            if m.status == "Duplicate" and (m.target, m.quantity) in outputs:
                raise ValueError(f"{m.target} / {m.quantity}에 이미 연결한 태그가 있습니다.")

    def closeEvent(self, event):
        if self.discard():
            self.unwatch()
            self.file = None
            if self.pool:
                self.pool.shutdown(wait=True, cancel_futures=True)
            event.accept()
        else:
            event.ignore()


if __name__ == "__main__":
    if sys.platform == "win32":
        from ctypes import windll
        windll.shell32.SetCurrentProcessExplicitAppUserModelID("OPCUA.Translator")
    app = QApplication([])
    configure(app)
    window = Translator()
    if len(sys.argv) > 1 and sys.argv[1].lower().endswith(".usda"):
        window.load(sys.argv[1])
    window.show()
    sys.exit(app.exec())
