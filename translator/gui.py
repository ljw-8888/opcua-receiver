"""Windows editor for the Kit Translator's tag mappings."""
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QSignalBlocker, QFileSystemWatcher
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QPushButton, QSplitter, QTabBar, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget, QDialog, QPlainTextEdit,
)

ROOT = Path(__file__).resolve().parent
if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(ROOT.parent / "exts" / "hd.usda.translator"))
    sys.path.append(str(ROOT.parent / "opcua-test"))

from hd_usda_translator.mapping import load_rules, make_rule, save_rules, signature, validate
from hd_usda_translator.measurements import TEST_NAMESPACE, translate, trial_rules
from hd_usda_translator.telemetry import SnapshotFile, publication_status
from workbook import TemplateErrors, export_results, read_template, template
from table_layout import TableLayout


LIVE = {"Stopped": "파일 갱신 중지", "Live": "정상", "No update": "갱신 지연",
        "Reconnecting": "재연결 중", "Disconnected": "연결 끊김", "Clock skew": "시각 확인",
        "Unavailable": "값 없음", "Waiting": "수신 대기", "Stale": "이전 값",
        "Unmapped": "미매핑", "Mapping changed": "원본 변경", "Duplicate": "중복",
        "Check unit": "단위 확인", "Out of range": "범위 초과", "Saved": "저장값"}
ISSUES = {"Mapping changed", "Duplicate", "Check unit", "Out of range"}
RECEIVE_FILTERS = ("품질 불량", "이전 값", "수신 대기", "수신 이상")


def receive_issue(sample, status):
    if sample.state == "Waiting" or status == "Waiting":
        return "수신 대기"
    if sample.quality and not sample.quality.startswith("Good") and sample.quality != "UnitMismatch":
        return "품질 불량"
    if sample.state == "Stale" or status == "Stale":
        return "이전 값"
    if sample.state != "Current" or status not in ("Live", "Unmapped", *ISSUES):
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


def number(value):
    if value is None:
        return "—"
    return f"{value:.8g}" if isinstance(value, float) else str(value)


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
                key=lambda p: sum(word in " ".join(n.name for n in p).casefold() for word in words))
    shown = " › ".join(s.name for s in (route[:-1] if full else route[1:-1])) or "Objects"
    return shown + (f" (+{len(sample.paths)-1})" if len(sample.paths) > 1 else "")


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
    def __init__(self):
        super().__init__()
        self.setWindowTitle("USDA Translator")
        self.setObjectName("window")
        self.resize(1320, 790)
        self.pool = ThreadPoolExecutor(max_workers=1)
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
        self.mapping_path = None
        self.source = None
        self.receiving = {}
        self.mode = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 13, 18, 13)
        layout.setSpacing(10)
        top = QHBoxLayout()
        layout.addLayout(top)
        top.addWidget(label("USDA 태그 변환", "title"))
        self.map_name = label("", "muted")
        self.map_name.setMinimumWidth(0)
        top.addSpacing(12)
        top.addWidget(self.map_name, 1)
        self.live = label("파일 대기", "section")
        top.addWidget(self.live)

        line = QHBoxLayout()
        layout.addLayout(line)
        self.path = entry("수신기 USDA 파일")
        self.path.setReadOnly(True)
        line.addWidget(self.path, 1)
        line.addWidget(button("USDA 열기", self.pick_usda, True))
        line.addSpacing(10)
        self.open_json = button("매핑 불러오기", self.load_json)
        self.open_json.setToolTip("저장한 매핑 파일(.json)을 현재 USDA에 적용합니다.")
        self.save_json = button("매핑 저장", self.save_json_as)
        self.save_json.setToolTip("적용한 매핑을 Kit와 Windows에서 사용할 JSON 파일로 저장합니다.")
        line.addWidget(self.open_json)
        line.addWidget(self.save_json)

        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.tabs = QTabBar()
        self.tabs.addTab("태그 매핑")
        self.tabs.addTab("변환 결과")
        self.tabs.setDrawBase(False)
        bar.addWidget(self.tabs)
        bar.addStretch()
        self.summary = label("", "muted")
        bar.addWidget(self.summary)
        self.absent_button = button("누락 확인", self.review_absent)
        self.absent_button.hide()
        bar.addWidget(self.absent_button)
        bar.addSpacing(8)
        self.template_button = button("매핑 양식 저장", lambda: self.export(True))
        self.template_button.setToolTip("현재 USDA의 전체 태그와 매핑을 Excel 양식으로 저장합니다.")
        self.trial_button = button("시험 태그 일괄 매핑", self.map_test_tags)
        self.trial_button.setToolTip("시험 서버의 미매핑 태그만 대상으로 합니다. 적용 전에 목록을 확인할 수 있습니다.")
        self.trial_button.hide()
        bar.addWidget(self.trial_button)
        self.import_button = button("매핑 Excel 불러오기", self.import_excel)
        self.result_button = button("전체 결과 저장", lambda: self.export(False))
        self.filtered_button = button("표시한 결과 저장", lambda: self.export(False, visible=True))
        self.filtered_button.hide()
        for b in (self.template_button, self.import_button, self.result_button, self.filtered_button):
            bar.addWidget(b)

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
        self.search = entry("설비명, 태그, NodeId, 대상 또는 측정 항목 검색")
        self.search.setClearButtonEnabled(True)
        toolbar.addWidget(self.search, 1)
        self.filter = QComboBox()
        self.filter.addItems(["전체 상태", "미매핑", "매핑 완료", "매핑 오류", *RECEIVE_FILTERS])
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
        self.inputs = []
        for col, (name, hint, width) in enumerate((("변환 대상", "", 3), ("측정 항목", "", 3),
                                                   ("출력 단위", "", 2), ("설명", "선택 사항", 4))):
            edit.addWidget(label(name), 1, col)
            field = entry(hint)
            field.setAccessibleName(name)
            field.textEdited.connect(self.mark_edited)
            field.returnPressed.connect(self.apply)
            edit.addWidget(field, 2, col)
            edit.setColumnStretch(col, width)
            self.inputs.append(field)
        self.inputs[2].setToolTip("비우면 수신 단위를 사용합니다. fraction을 %로 지정하면 100을 곱합니다.")
        for field in self.inputs[:2]:
            field.textChanged.connect(self.enable_apply)
        self.apply_button = button("매핑 적용", self.apply, True)
        self.clear_button = button("매핑 해제", self.clear_rule)
        self.cancel_button = button("입력 취소", self.cancel_draft)
        self.cancel_button.setToolTip("이 행에 입력한 변경 취소 (Esc)")
        edit.addWidget(self.apply_button, 2, 4)
        edit.addWidget(self.clear_button, 2, 5)
        edit.addWidget(self.cancel_button, 2, 5)
        self.note = label("", "muted")
        self.note.setWordWrap(True)
        self.note.setMinimumHeight(self.note.fontMetrics().height())
        layout.addWidget(self.note)
        self.tree.currentItemChanged.connect(self.filter_rows)
        self.filter.currentIndexChanged.connect(self.filter_rows)
        self.search.textChanged.connect(self.filter_rows)
        self.table.currentItemChanged.connect(self.select_tag)
        self.tabs.currentChanged.connect(self.set_mode)
        self.set_mode(0)
        self.controls()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(1000)
        self.watcher = QFileSystemWatcher(self)
        self.changed = QTimer(self)
        self.changed.setSingleShot(True)
        self.changed.timeout.connect(self.poll)
        self.watcher.directoryChanged.connect(self.schedule_read)
        self.watcher.fileChanged.connect(self.schedule_read)

    def schedule_read(self, *_):
        if not self.changed.isActive():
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
        for widget in (self.open_json, self.template_button, self.import_button, self.absent_button,
                       self.result_button, self.filtered_button, self.table):
            widget.setEnabled(ready)
        for widget in (self.tree, self.search, self.filter, *self.alerts.values()):
            widget.setEnabled(ready and not self.form_dirty)
        backup = bool(not self.snapshot and self.source and self.rules)
        self.save_json.setEnabled(ready or backup)
        self.save_json.setText("매핑 사본 저장" if backup else "매핑 저장")
        self.trial_button.setEnabled(ready and not self.form_dirty)
        editing = ready and self.current in self.items and not self.items[self.current].isHidden() and not self.mode
        for field in self.inputs:
            field.setEnabled(editing)
        self.enable_apply()
        self.clear_button.setEnabled(editing and self.current in self.rules)
        self.clear_button.setVisible(not self.form_dirty)
        self.cancel_button.setVisible(self.form_dirty)
        name = self.mapping_path.name if self.mapping_path else "새 매핑" if self.source else ""
        self.map_name.setText(name + ("  ·  저장 안 됨" if self.dirty else ""))
        self.map_name.setToolTip(str(self.mapping_path or ""))

    def enable_apply(self):
        self.apply_button.setEnabled(all(f.isEnabled() and f.text().strip() for f in self.inputs[:2]))

    def mark_edited(self):
        self.form_dirty = True
        self.controls()
        self.message("")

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
        self.file, self.future, self.mapping_path = reader, None, None
        self.source = snapshot.source
        self.changed.stop()
        watched = self.watcher.directories() + self.watcher.files()
        if watched:
            self.watcher.removePaths(watched)
        self.watcher.addPaths([str(reader.path.parent), str(reader.path)])
        self.rules = {}
        self.form_dirty = self.dirty = False
        self.current = self.layout_key = None
        self.path.setText(str(reader.path))
        self.path.setToolTip(snapshot.source)
        self.search.clear()
        self.filter.setCurrentIndex(0)
        self.tabs.setCurrentIndex(0)
        self.refresh(snapshot)
        self.message("")

    def poll(self):
        if not self.file:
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
        try:
            snapshot = future.result()
        except Exception as exc:
            self.live.setText("파일 읽기 실패")
            self.message(f"USDA 읽기 실패 · 매핑 사본 저장 가능   {exc}", True)
            self.snapshot = None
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
        if snapshot is not self.snapshot or self.status != publication_status(snapshot, 10):
            self.refresh(snapshot)

    def refresh(self, snapshot):
        self.snapshot = snapshot
        self.status = publication_status(snapshot, 10)
        self.rows = preview(snapshot, self.status, self.rules)
        self.receiving = {k: receive_issue(s, self.rows[k].status) if self.status == "Live" else ""
                          for k, s in snapshot.tags.items()}
        stamp = snapshot.published_at.astimezone().strftime("%H:%M:%S")
        state = "마지막 갱신" if self.status == "Live" else LIVE.get(self.status, self.status)
        if self.status == "Stopped":
            state = "파일 갱신 중지 · 마지막 저장값"
        self.live.setText(f"{state}    {stamp}")
        period = f"\n저장 주기 {snapshot.period_seconds:g}초" if snapshot.period_seconds else ""
        self.live.setToolTip(f"{snapshot.source}\n{snapshot.published_at.isoformat()}{period}")
        shape = {key: (signature(s), s.display_name, s.server_name, s.path_text) for key, s in snapshot.tags.items()}
        if shape != self.layout_key:
            self.layout_key = shape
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
        self.mode = index
        self.original.setVisible(not index)
        self.editor.setVisible(not index)
        self.template_button.setVisible(not index)
        self.import_button.setVisible(not index)
        self.result_button.setVisible(bool(index))
        self.filtered_button.hide()
        if index:
            self.columns.configure("results", (145, 135, 111, 86, 100, 99, 183, 151), (2, 2, 1, 1, 1, 2, 3, 3))
            headers = ["변환 대상", "측정 항목", "변환값", "출력 단위", "상태", "설명", "서버 경로", "원본 태그"]
        else:
            self.columns.configure("mapping", (183, 230, 138, 110, 115, 128, 83, 91, 83),
                                   (3, 4, 3, 1, 2, 2, 1, 1, 1), (1, 0, 3, 8, 4, 5, 6, 7, 2),
                                   compact=(124, 218, 138, 108, 100, 122, 79, 89, 79))
            headers = ["서버 경로", "원본 태그", "NodeId", "수신값", "변환 대상", "측정 항목",
                       "출력 단위", "매핑 상태", "수신 단위"]
        self.table.setHeaderLabels(headers)
        if self.snapshot:
            self.update_rows()
            self.edit_row()
            self.message("")
        self.controls()

    def rebuild(self):
        old_key = self.current
        draft = [field.text() for field in self.inputs] if self.form_dirty else None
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
                                      key=lambda pair: (pair[1].path_text, pair[1].display_name, pair[0])):
                item = QTreeWidgetItem(self.table)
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
                self.form_dirty = True
                self.message("원본 정보가 바뀌었습니다. 입력 내용을 확인한 뒤 다시 적용하세요.", True)
        elif draft:
            self.message("편집 중인 태그가 목록에서 빠져 적용하지 않았습니다.", True)

    def category(self, key):
        row = self.rows[key]
        if row.status in ISSUES:
            return "매핑 오류"
        if key in self.rules:
            return "매핑 완료"
        return "미매핑"

    def update_rows(self):
        unset = issues = 0
        counts = dict.fromkeys(RECEIVE_FILTERS, 0)
        for key, item in self.items.items():
            m = self.rows[key]
            s = self.snapshot.tags[key]
            rule = self.rules.get(key)
            desc = rule.description if rule else ""
            category = self.category(key)
            unset += int(category == "미매핑")
            issues += int(category == "매핑 오류")
            problem = self.receiving.get(key)
            if problem:
                counts[problem] += 1
            code = s.server_name or s.browse_name or s.display_name or key[2]
            info = f"{s.path_text or '경로 미확인'}\n{key[1]}\n{key[2]}\n{s.data_type}  {s.quality}"
            state = LIVE.get(m.status, m.status)
            if problem and m.status not in ISSUES and m.status != "Unmapped":
                state = problem
            if self.mode:
                values = (m.target, m.quantity if m.target else "", number(m.value), m.unit, state, desc, location(s), code)
            else:
                values = (location(s), code, key[2], number(s.value), m.target,
                          m.quantity if m.target else "", m.unit, state if m.status in ISSUES else category,
                          s.unit or "미제공")
            for col, text in enumerate(values):
                if item.text(col) != text:
                    item.setText(col, text)
                tooltip = text + "\n" + info
                if item.toolTip(col) != tooltip:
                    item.setToolTip(col, tooltip)
            color = "#a44425" if category == "매핑 오류" or problem else "#905618" if not m.target else "#176147"
            for col in range(len(values)):
                pen = QColor(color if col in ((4,) if self.mode else (4, 7)) else "#1c3330")
                if item.foreground(col).color() != pen:
                    item.setForeground(col, pen)
        missing = len(self.rules.keys() - self.snapshot.tags.keys())
        done = len(self.rows) - unset - issues
        self.summary.setText(f"전체 {len(self.rows):,}   완료 {done:,}   미매핑 {unset:,}   오류 {issues:,}")
        self.trial_button.setVisible(not self.mode and any(
            k[1] == TEST_NAMESPACE and k not in self.rules and k[2].startswith(("s=Stream/", "s=Equipment/"))
            for k in self.rows))
        self.summary.setStyleSheet("color:#983310" if issues else "")
        for name, count in counts.items():
            self.alerts[name].setText(f"{name} {count:,}개")
            self.alerts[name].setVisible(bool(count))
        self.absent_button.setVisible(bool(missing))
        self.absent_button.setText(f"누락 {missing}개 확인")
        self.filter_rows()

    def filter_rows(self, *_):
        if not self.snapshot:
            return
        node = self.tree.currentItem()
        prefix = node.data(0, ROLE) if node else ()
        visible = self.tree_keys.get(prefix, set())
        words = self.search.text().casefold().split()
        category = self.filter.currentText() if self.filter.currentIndex() else ""
        total = 0
        for key, item in self.items.items():
            m, s = self.rows[key], self.snapshot.tags[key]
            same_status = (self.receiving.get(key) if category in RECEIVE_FILTERS else self.category(key))
            show = key in visible and (not category or category == same_status)
            if show and words:
                rule = self.rules.get(key)
                text = " ".join((*key, s.display_name, s.browse_name, s.server_name,
                                 m.target, m.quantity, rule.description if rule else "")).casefold()
                other = [word for word in words if word not in text]
                if other:
                    show = any(tuple((n.namespace_uri, n.identifier) for n in route[:len(prefix)]) == prefix
                               and all(word in " ".join(n.name for n in route).casefold() for word in other)
                               for route in s.paths)
            item.setHidden(not show)
            if show and len(s.paths) > 1:
                item.setText(6 if self.mode else 0, location(s, prefix, words))
            total += int(show)
        self.found.setText(f"{total:,}개")
        self.result_button.setText(f"전체 {len(self.rows):,}개 Excel 저장")
        self.filtered_button.setVisible(bool(self.mode and 0 < total < len(self.rows)))
        self.filtered_button.setText(f"표시한 {total:,}개만 저장")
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
        if not self.snapshot or self.current not in self.rows or self.mode:
            for field in fields:
                field.clear()
                field.setToolTip("")
            return
        key = self.current
        sample = self.snapshot.tags[key]
        item = self.items[key]
        node = self.tree.currentItem()
        prefix = node.data(0, ROLE) if node else ()
        path = location(sample, prefix, self.search.text().casefold().split(), full=True)
        name = item.text(1)
        value = f"{number(sample.value)}  {sample.unit or '(단위 미제공)'}"
        values = (f"{name}    ·    {path}", value, key[2], key[1])
        for field, text in zip(fields, values):
            if field.text() != text:
                field.setText(text)
                field.setCursorPosition(0)
                field.setToolTip(text)
        self.detail.setToolTip(sample.path_text or name)
        self.reading.setToolTip(f"{value}\n서버 단위  {sample.server_unit or '미제공'}\n{sample.quality}")

    def edit_row(self):
        self.form_dirty = False
        values = ("", "", "", "")
        self.update_source()
        self.inputs[2].setPlaceholderText("")
        if self.snapshot and self.current in self.rows:
            key = self.current
            sample, rule = self.snapshot.tags[key], self.rules.get(key)
            m = self.rows[key]
            if rule:
                values = (rule.target, rule.quantity, rule.unit, rule.description)
            if sample.unit:
                self.inputs[2].setPlaceholderText("수신 단위 유지")
            if m.status == "Mapping changed":
                self.message("경로, 자료형 또는 단위가 바뀌었습니다. 원본 정보를 확인한 뒤 다시 적용하세요.", True)
        for field, value in zip(self.inputs, values):
            field.setText(value)
        self.controls()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.form_dirty:
            self.cancel_draft()
        else:
            super().keyPressEvent(event)

    def replace_rules(self, updated):
        self.rules = updated
        self.form_dirty = False
        self.dirty = True
        self.refresh(self.snapshot)
        self.edit_row()

    def map_test_tags(self):
        if not self.ready():
            return
        additions = trial_rules(self.snapshot, self.rules)
        if not additions:
            self.message("일괄 매핑할 시험 태그가 없습니다. 단위와 중복 여부를 확인하세요.")
            return
        details = "\n\n".join(self.mapping_detail(k, r) for k, r in additions.items())
        if not self.ask("시험 태그 일괄 매핑", f"시험 태그 {len(additions):,}개를 추가합니다. 기존 매핑은 유지합니다.",
                        "매핑 적용", details):
            return
        if not self.snapshot or trial_rules(self.snapshot, self.rules) != additions:
            self.message("원본 태그가 변경됐습니다. 목록을 다시 확인하세요.", True)
            return
        self.replace_rules(self.rules | additions)
        self.message(f"시험 태그 {len(additions):,}개 매핑 완료")

    def apply(self):
        key = self.current
        if not self.snapshot or key not in self.items or self.items[key].isHidden():
            self.message("목록에 보이는 태그를 선택한 뒤 적용하세요.", True)
            return
        try:
            rule = make_rule(self.snapshot.tags[key], *(f.text() for f in self.inputs))
            if any(k != key and (m.target, m.quantity) == rule.output for k, m in self.rows.items()):
                raise ValueError(f"{rule.target} / {rule.quantity}에 이미 연결한 태그가 있습니다.")
            updated = self.rules | {key: rule}
            validate(self.snapshot.source, updated)
        except ValueError as exc:
            self.message(exc, True)
            return
        self.replace_rules(updated)
        self.message(f"{key[2]}  →  {rule.target} / {rule.quantity}  {rule.unit}")

    def clear_rule(self):
        if self.current in self.rules:
            self.replace_rules({key: r for key, r in self.rules.items() if key != self.current})
            self.message("매핑 해제")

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
            self.message(f"누락된 매핑 {len(missing)}개를 제외했습니다. 파일에 반영하려면 설정을 저장하세요.")

    def save_path(self, title, name, kind):
        dialog = QFileDialog(self, title)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setDefaultSuffix(kind)
        dialog.setNameFilter(f"{kind.upper()} (*.{kind})")
        dialog.selectFile(name)
        if dialog.exec():
            return Path(dialog.selectedFiles()[0])
        return None

    def save_json_as(self):
        backup = self.snapshot is None
        if backup and not (self.rules and self.source):
            return
        if not backup and not self.ready():
            return
        name = "mapping-copy.json" if backup else str(self.mapping_path or "mapping.json")
        path = self.save_path("매핑 저장", name, "json")
        if path:
            try:
                save_rules(path, self.source, self.rules)
            except Exception as exc:
                self.message(exc, True)
                return
            if backup:
                self.message(f"적용한 매핑 {len(self.rules)}개를 사본으로 저장했습니다. 입력 중인 내용은 제외됩니다. {path}")
                return
            self.mapping_path = path
            self.dirty = False
            self.controls()
            self.message(f"매핑 {len(self.rules)}개 저장    ·    {path}")

    def mapping_detail(self, key, rule):
        sample = self.snapshot.tags.get(key)
        path = (sample.path_text or sample.server_name or sample.display_name) if sample else ""
        address = f"{key[1]}  ·  {key[2]}"
        return (f"{path}\n" if path else "") + address + f"\n→ {rule.target} / {rule.quantity}  {rule.unit}".rstrip()

    def load_json(self):
        if not self.ready():
            return
        name, _ = QFileDialog.getOpenFileName(self, "매핑 불러오기", "", "JSON (*.json)")
        if not name or not self.snapshot:
            return
        try:
            rules = load_rules(name, self.snapshot.source)
        except Exception as exc:
            self.message(exc, True)
            return
        missing = rules.keys() - self.snapshot.tags.keys()
        changed = [k for k in rules.keys() & self.snapshot.tags.keys() if not rules[k].matches(self.snapshot.tags[k])]
        unmatched = self.snapshot.tags.keys() - rules.keys()
        summary = (f"일치 {len(rules)-len(missing)-len(changed)}개 · 미매핑 {len(unmatched)}개 · "
                   f"원본 변경 {len(changed)}개 · USDA에 없음 {len(missing)}개")
        before = self.layout_key
        if not self.ask("매핑 불러오기", summary + "\n현재 매핑을 교체합니다.", "불러오기",
                        "\n\n".join([f"원본 변경  {self.mapping_detail(k, rules[k])}" for k in sorted(changed)]
                                    + [f"파일에 없음  {self.mapping_detail(k, rules[k])}" for k in sorted(missing)])):
            return
        if not self.snapshot or self.layout_key != before:
            self.message("원본 태그가 변경됐습니다. 매핑 파일을 다시 불러오세요.", True)
            return
        self.mapping_path = Path(name)
        self.replace_rules(rules)
        self.dirty = False
        self.controls()
        self.message(summary)

    def export(self, mapping, visible=False):
        if not self.ready():
            return
        title, name = ("매핑 양식 저장", "tag-mapping.xlsx") if mapping else ("변환 결과 저장", "measurements.xlsx")
        keys = [k for k, item in self.items.items() if not item.isHidden()] if visible else None
        if visible and not keys:
            return
        path = self.save_path(title, "filtered.xlsx" if visible else name, "xlsx")
        if not path or not self.snapshot:
            return
        try:
            if mapping:
                template(path, self.snapshot, self.rules)
            else:
                if visible and any(k not in self.rows for k in keys):
                    self.message("태그 목록이 변경됐습니다. 저장할 항목을 다시 확인하세요.", True)
                    return
                rows = {k: self.rows[k] for k in keys} if visible else self.rows
                export_results(path, self.snapshot, self.rules, rows)
        except Exception as exc:
            self.message(f"Excel 파일을 저장하지 못했습니다. {exc}", True)
            return
        self.message(f"{path.name} 저장 완료" + ("    ·    녹색 열을 채운 뒤 ‘매핑 Excel 불러오기’를 누르세요."
                                               if mapping else f" · {len(rows):,}개"))

    def import_excel(self):
        if not self.ready():
            return
        name, _ = QFileDialog.getOpenFileName(self, "매핑 양식 불러오기", "", "Excel (*.xlsx)")
        if not name or not self.snapshot:
            return
        try:
            entries = read_template(name, self.snapshot, self.rules)
            updated = self.rules | entries
            self.check_import(entries, updated)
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
        existing = len(self.rules.keys() & entries.keys())
        detail = "\n\n".join(self.mapping_detail(key, r) for key, r in entries.items())
        if self.ask("Excel 매핑 확인", f"신규 {len(entries)-existing}개 · 기존 매핑 교체 {existing}개\n"
                    "입력한 행만 반영합니다. 비워 둔 행은 그대로 유지됩니다.", "매핑 적용", detail):
            if self.snapshot is None or any(key not in self.snapshot.tags or not r.matches(self.snapshot.tags[key])
                                            for key, r in entries.items()):
                self.message("USDA가 변경됐습니다. Excel을 다시 불러오세요.", True)
                return
            try:
                self.check_import(entries, updated)
            except ValueError as exc:
                self.message(exc, True)
                return
            self.replace_rules(updated)
            self.message(f"{len(entries)}개 매핑 적용    ·    변환 결과 탭에서 값과 단위를 확인하세요.")

    def check_import(self, entries, updated):
        outputs = {rule.output for rule in entries.values()}
        for m in translate(self.snapshot, "Live", updated):
            if m.status == "Duplicate" and (m.target, m.quantity) in outputs:
                raise ValueError(f"{m.target} / {m.quantity}에 이미 연결한 태그가 있습니다.")

    def closeEvent(self, event):
        if self.discard():
            self.timer.stop()
            self.changed.stop()
            self.file = None
            self.future = None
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
