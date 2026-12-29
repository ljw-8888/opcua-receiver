"""Review a standard workbook without changing its column assignments or source data."""
from collections import Counter
import re

from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from display_format import search_words
from hd_usda_translator.mapping import validate

CHECKED = Qt.CheckState.Checked
UNCHECKED = Qt.CheckState.Unchecked
ROLE = Qt.ItemDataRole.UserRole


def contains_word(text, word):
    # An equipment number must not match a longer ID, a decimal or a version like v1.
    if word.isdecimal():
        return bool(re.search(r"(?<![a-z0-9.-])" + word + r"(?![a-z0-9.-])", text))
    return word in text


def text(value, style=""):
    widget = QLabel(value)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(style)
    widget.setWordWrap(True)
    widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return widget


class MappingReview(QDialog):
    """Each checkbox applies one Excel row. Unchecked rows retain the current rule."""

    def __init__(self, editor, filename, report):
        super().__init__(editor)
        self.editor = editor
        self.snapshot = editor.snapshot
        self.report = report
        self.items = {}
        self.selectable = {}
        self.setWindowTitle("Excel 매핑 확인")
        self.setObjectName("window")
        bounds = editor.screen().availableGeometry()
        self.resize(min(1180, bounds.width() - 48), min(650, bounds.height() - 72))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        self.summary = text("", "section")
        layout.addWidget(self.summary)
        self.cross = None
        if report.source != editor.snapshot.source:
            layout.addWidget(text(f"서버 주소가 다릅니다.   Excel  {report.source}\n"
                                  f"현재 서버  {editor.snapshot.source}", "error"))
            self.cross = QCheckBox("두 주소가 같은 서버임을 확인했습니다.")
            self.cross.toggled.connect(self.update_selection)
            layout.addWidget(self.cross)
        actions = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("경로, 태그 코드, NodeId, URI, 측정 대상 또는 항목 검색")
        self.filter = QComboBox()
        self.filter.setMinimumWidth(145)
        self.select_visible = QPushButton("목록 전체 선택")
        self.clear_visible = QPushButton("목록 선택 해제")
        actions.addWidget(self.search, 1)
        for widget in (self.filter, self.select_visible, self.clear_visible):
            actions.addWidget(widget)
        layout.addLayout(actions)

        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.setUniformRowHeights(True)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.setHorizontalScrollMode(QTreeWidget.ScrollMode.ScrollPerPixel)
        self.table.setHeaderLabels(("적용", "Excel 행", "상태", "서버 경로", "태그 코드",
                                    "측정 대상", "측정 항목", "단위", "기존 매핑", "Namespace URI"))
        self.table.header().setMinimumSectionSize(42)
        self.table.header().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        multiple = len({key[1] for key in report.rows}) > 1
        self.table.setColumnHidden(9, not multiple)
        self.table.setColumnHidden(8, not any(k in editor.rules for k in report.rows))
        self.compact = None
        self.fit_columns()
        layout.addWidget(self.table, 1)
        self.address = text("", "muted")
        self.detail = text("")
        layout.addWidget(self.address)
        layout.addWidget(self.detail)
        bottom = QHBoxLayout()
        self.status = text("")
        self.apply = QPushButton("매핑 적용")
        self.apply.setObjectName("primary")
        self.cancel = QPushButton("취소")
        bottom.addWidget(self.status, 1)
        bottom.addWidget(self.apply)
        bottom.addWidget(self.cancel)
        layout.addLayout(bottom)
        for btn in self.findChildren(QPushButton):
            btn.setAutoDefault(False)

        counts = Counter()
        missing = set(report.missing)
        for key, (line, path, code, target, quantity, unit, desc) in report.rows.items():
            rule = report.entries.get(key)
            old = editor.rules.get(key)
            if rule is None:
                state = "수신 없음" if key in missing else "원본 변경"
            elif rule == old:
                state = "변경 없음"
            elif rule.excluded:
                state = "제외"
            else:
                state = "변경" if old else "신규"
            counts[state] += 1
            if rule and not rule.excluded:
                target, quantity = getattr(rule, "target_text", rule.target), rule.quantity
                if getattr(rule, "origin", ""):
                    target = f"[{rule.origin}] {target}"
                unit = rule.unit or ("단위 없음" if rule.unitless else "단위 미확인")
                source = rule.input_unit or editor.snapshot.tags[key].unit
                if source and source != unit:
                    unit = f"{source} → {unit}"
            previous = editor.describe(old) if old else "—"
            values = ["", str(line), state, path.replace("\n", " · "), code, target, quantity, unit, previous, key[1]]
            item = QTreeWidgetItem(self.table, values)
            item.setData(0, ROLE, key)
            item.setData(1, ROLE, " ".join((*values[3:9], key[2], desc)).casefold())
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignCenter)
            for col in range(2, len(values)):
                item.setToolTip(col, values[col])
            self.items[key] = item
            if rule and rule != old:
                self.selectable[key] = item
                item.setCheckState(0, CHECKED)
            else:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
            if state == "신규":
                item.setForeground(2, QColor("#116344"))
            elif state != "변경 없음":
                item.setForeground(2, QColor("#944406"))
            if unit == "단위 미확인":
                item.setForeground(7, QColor("#9C381E"))

        self.filter.addItem("전체 상태")
        self.filter.addItems(list(counts))
        if report.skipped:
            counts["미입력"] = report.skipped
        self.summary.setText(filename + "     " + "    ".join(f"{k} {n:,}개" for k, n in counts.items()))
        self.search.textChanged.connect(self.filter_rows)
        self.filter.currentIndexChanged.connect(self.filter_rows)
        self.select_visible.clicked.connect(lambda: self.select_rows(CHECKED))
        self.clear_visible.clicked.connect(lambda: self.select_rows(UNCHECKED))
        self.table.itemChanged.connect(self.update_selection)
        self.table.currentItemChanged.connect(self.show_detail)
        self.apply.clicked.connect(self.accept)
        self.cancel.clicked.connect(self.reject)
        self.filter_rows()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "compact"):
            self.fit_columns()

    def fit_columns(self):
        compact = self.width() < 940
        if self.compact == compact:
            return
        self.compact = compact
        widths = ((48, 72, 98, 131, 81, 91, 120, 124, 164, 162) if compact else
                  (54, 80, 110, 185, 95, 122, 155, 132, 205, 188))
        for column, width in enumerate(widths):
            self.table.setColumnWidth(column, width)
        # The server path takes the spare space. All headings remain draggable.
        used = sum(self.table.columnWidth(c) for c in range(self.table.columnCount()))
        if self.width() - used > 58:
            self.table.setColumnWidth(3, widths[3] + self.width() - used - 58)

    def show_detail(self, item):
        if item is None:
            self.address.clear()
            self.detail.clear()
            return
        key = item.data(0, ROLE)
        sample = self.snapshot.tags.get(key)
        state = item.text(2)
        path = sample.path_text if sample else ""
        self.address.setText("     ".join(filter(None, ("  ·  ".join(path.splitlines()), key[2], key[1]))))
        if state == "수신 없음":
            message = "현재 수신 목록에 없는 주소입니다. 수신할 태그를 확인하세요."
        elif state == "원본 변경":
            message = "Excel과 수신한 태그의 정보가 다릅니다. 경로, 자료형과 원본 단위를 확인하세요."
        elif state == "변경 없음":
            message = "이미 같은 매핑을 사용하고 있습니다."
        else:
            rule = self.report.entries[key]
            message = f"Excel {item.text(1)}행     {item.text(4)}  →  {self.editor.describe(rule)}"
            if state == "변경" or (state == "제외" and key in self.editor.rules):
                message += f"     기존  {item.text(8)}"
        self.detail.setText(message)

    def filter_rows(self):
        words = search_words(self.search.text())
        state = self.filter.currentText() if self.filter.currentIndex() else ""
        first = None
        for item in self.items.values():
            show = (not state or item.text(2) == state) and all(
                contains_word(item.data(1, ROLE), word) or
                (not word.isdecimal() and word in item.data(0, ROLE)[1].casefold()) for word in words)
            item.setHidden(not show)
            if show and first is None:
                first = item
        current = self.table.currentItem()
        if current is None or current.isHidden():
            self.table.setCurrentItem(first)
        self.update_selection()

    def select_rows(self, state):
        with QSignalBlocker(self.table):
            for item in self.selectable.values():
                if not item.isHidden():
                    item.setCheckState(0, state)
        self.update_selection()

    def selected(self):
        return {k: self.report.entries[k] for k, item in self.selectable.items() if item.checkState(0) == CHECKED}

    def update_selection(self):
        selected = self.selected()
        visible = {k for k, item in self.selectable.items() if not item.isHidden()}
        self.select_visible.setEnabled(bool(visible - selected.keys()))
        self.clear_visible.setEnabled(bool(visible & selected.keys()))
        hidden = len(selected.keys() - visible)
        self.apply.setEnabled(bool(selected) and (self.cross is None or self.cross.isChecked()))
        note = f"선택 {len(selected):,}개"
        if hidden:
            note += f" (목록에 보이지 않는 {hidden:,}개 포함)"
        unknown = sum(not (r.excluded or r.unitless or r.unit) for r in selected.values())
        if unknown:
            note += f"   단위 미확인 {unknown:,}개는 값이 표시되지 않습니다."
        elif not self.selectable:
            note = "적용할 변경 사항이 없습니다."
        else:
            note += "   체크하지 않은 행은 기존 매핑을 유지합니다."
        # A valid whole workbook can become ambiguous if only half of a swap is selected.
        try:
            getattr(self.editor, 'validate_rules', validate)(self.snapshot.source, self.editor.rules | selected)
        except ValueError as error:
            self.apply.setEnabled(False)
            note = f"{error}   함께 변경할 행을 모두 선택하세요."
        self.status.setText(note)
