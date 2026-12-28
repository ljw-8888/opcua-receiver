"""Review a supplier's columns, source identifiers and proposed assignments."""
from collections import Counter
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel,
    QPushButton, QSpinBox, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)
from openpyxl.utils import get_column_letter

from definitions import COLUMNS, best_header, common_namespace, compare, guess, merge_checked, percent_preview, read_sheets


class DefinitionDialog(QDialog):
    def __init__(self, parent, filename, snapshot, rules):
        super().__init__(parent)
        self.snapshot, self.rules = snapshot, rules
        self.sheets = read_sheets(filename)
        self.matches = []
        self.updated = None
        self.setWindowTitle("태그 정의서 대조")
        self.resize(1100, 707)
        layout = QVBoxLayout(self)
        layout.setSpacing(9)
        top = QHBoxLayout()
        layout.addLayout(top)
        file_label = QLabel(Path(filename).name)
        file_label.setObjectName("section")
        top.addWidget(file_label)
        top.addStretch()
        self.sheet = QComboBox()
        self.sheet.addItems(list(self.sheets))
        self.header = QSpinBox()
        for label, control in (("시트", self.sheet), ("제목 행", self.header)):
            top.addWidget(QLabel(label))
            top.addWidget(control)
        self.columns = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        layout.addLayout(grid)
        for i, (name, names) in enumerate(COLUMNS.items()):
            box = self.columns[name] = QComboBox()
            box.setMinimumContentsLength(11)
            box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            box.setAccessibleName(names[0])
            r, c = divmod(i, 3)
            grid.addWidget(QLabel(names[0]), r, 2*c)
            grid.addWidget(box, r, 2*c+1)
            grid.setColumnStretch(2*c+1, 1)
            box.currentIndexChanged.connect(self.stale)
        self.common = QComboBox()
        self.common.setEditable(True)
        self.common.addItems(["", *sorted({k[1] for k in snapshot.tags})])
        self.common.lineEdit().setPlaceholderText("정의서에 URI 열이 없을 때 선택")
        self.common.setCurrentText(common_namespace(self.sheets))
        self.common.setAccessibleName("공통 Namespace URI")
        grid.addWidget(QLabel("공통 URI"), 3, 0)
        grid.addWidget(self.common, 3, 1, 1, 3)
        self.common.setToolTip("정의서의 공통 URI를 사용합니다. 빈칸이면 수신한 URI 중에서 선택하거나 입력하세요.")
        self.run = QPushButton("다시 대조")
        self.run.clicked.connect(self.review)
        grid.addWidget(self.run, 3, 5)
        options = QHBoxLayout()
        layout.addLayout(options)
        self.english = QCheckBox("측정 항목 영문 표기")
        self.english.setChecked(True)
        self.english.setToolTip("압력은 Pressure, 온도는 Temperature 등으로 표시하고 원문은 설명에 남깁니다.")
        self.percent = QCheckBox("fraction을 %로 환산")
        for field in (self.english, self.percent):
            options.addWidget(field)
            field.toggled.connect(self.review)
        options.addStretch()
        self.filter = QComboBox()
        self.filter.addItems(["전체", "일치", "매핑 다름", "후보", "확인 필요", "중복", "정의서만", "수신만"])
        self.filter.currentTextChanged.connect(self.filter_rows)
        options.addWidget(self.filter)
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setUniformRowHeights(True)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setHeaderLabels(["행", "대조 결과", "서버 경로", "NodeId", "측정 대상", "측정 항목",
                                    "원본 → 출력", "확인 내용"])
        for i, width in enumerate((47, 92, 238, 122, 122, 132, 114, 190)):
            self.table.setColumnWidth(i, width)
        layout.addWidget(self.table, 1)
        self.detail = QLabel()
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.detail.setWordWrap(True)
        self.table.currentItemChanged.connect(self.show_detail)
        layout.addWidget(self.detail)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.summary)
        bottom = QHBoxLayout()
        layout.addLayout(bottom)
        self.changes = QCheckBox("다른 매핑을 정의서 기준으로 교체")
        self.candidates = QCheckBox("주소를 확인한 후보 포함")
        for b in (self.changes, self.candidates):
            bottom.addWidget(b)
            b.toggled.connect(self.count)
        bottom.addStretch()
        self.apply = QPushButton("매핑 적용")
        self.apply.setObjectName("primary")
        self.apply.clicked.connect(self.accept)
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.reject)
        bottom.addWidget(self.apply)
        bottom.addWidget(cancel)
        self.sheet.setCurrentIndex(max(range(len(self.sheets)), key=lambda i:
            len(guess(self.sheets[self.sheet.itemText(i)][best_header(self.sheets[self.sheet.itemText(i)])]))))
        self.common.currentTextChanged.connect(self.stale)
        self.sheet.currentIndexChanged.connect(self.choose_sheet)
        self.header.valueChanged.connect(self.choose_header)
        self.choose_sheet()

    def choose_sheet(self):
        self.rows = self.sheets[self.sheet.currentText()]
        self.header.blockSignals(True)
        self.header.setRange(1, len(self.rows))
        self.header.setValue(best_header(self.rows) + 1)
        self.header.blockSignals(False)
        self.choose_header()

    def choose_header(self):
        headers = self.rows[self.header.value()-1]
        selected = guess(headers)
        for name, box in self.columns.items():
            box.blockSignals(True)
            box.clear()
            box.addItem("지정 안 함", None)
            for i, name_in_sheet in enumerate(headers):
                box.addItem(f"{get_column_letter(i + 1)}   {name_in_sheet or '(빈 열)'}", i)
            box.setCurrentIndex(selected.get(name, -1)+1)
            box.blockSignals(False)
        self.review()

    def stale(self, *_):
        self.matches = []
        self.table.clear()
        self.changes.hide()
        self.candidates.hide()
        self.updated = None
        self.apply.setText("매핑 적용")
        self.common.setEnabled(self.columns["uri"].currentIndex() == 0)
        self.summary.setText("열 지정이 바뀌었습니다. ‘다시 대조’를 누르세요.")
        self.apply.setEnabled(False)

    def review(self, *_):
        self.stale()
        self.changes.setChecked(False)
        self.candidates.setChecked(False)
        self.filter.setCurrentIndex(0)
        columns = {k: b.currentData() for k, b in self.columns.items() if b.currentIndex() > 0}
        try:
            self.matches = compare(self.snapshot, self.rules, self.rows, self.header.value()-1, columns,
                                   self.common.currentText(), self.english.isChecked(), self.percent.isChecked())
        except ValueError as exc:
            self.summary.setText(str(exc))
            return
        counts = Counter(m.category for m in self.matches)
        self.changes.setVisible(bool(counts["매핑 다름"]))
        self.candidates.setVisible(any(m.candidate and m.rule for m in self.matches))
        self.table.setUpdatesEnabled(False)
        for m in self.matches:
            r = m.rule
            unit = r.reference[2] if r else ""
            if r and r.unit != unit:
                unit += " → " + r.unit
            fields = (str(m.line or "—"), m.category, m.path, m.node, r.target if r else "",
                      r.quantity if r else "", unit, m.reason)
            item = QTreeWidgetItem(self.table, fields)
            for i, value in enumerate(fields):
                item.setToolTip(i, value)
            if m.category != "일치":
                item.setForeground(1, Qt.GlobalColor.darkRed)
        self.table.setUpdatesEnabled(True)
        self.totals = "    ".join(f"{k} {v}개" for k, v in counts.items())
        self.count()
        self.filter_rows()

    def show_detail(self, item, *_):
        if item is None:
            self.detail.clear()
            return
        m = self.matches[self.table.indexOfTopLevelItem(item)]
        conversion = percent_preview(self.snapshot.tags[m.key], m.rule.reference[2], m.rule.unit) if m.rule else ""
        self.detail.setText("    ·    ".join(x for x in (m.key[1] if m.key else "", m.node,
                                                        m.reason, conversion) if x))

    def filter_rows(self, *_):
        first = None
        for i in range(self.table.topLevelItemCount()):
            widget = self.table.topLevelItem(i)
            hidden = bool(self.filter.currentIndex()) and widget.text(1) != self.filter.currentText()
            widget.setHidden(hidden)
            if not hidden and first is None:
                first = widget
        self.table.setCurrentItem(first)

    def count(self):
        self.updated = None
        if not self.matches:
            return
        try:
            self.updated, self.accept_count = merge_checked(self.snapshot, self.rules, self.matches,
                                                            self.changes.isChecked(), self.candidates.isChecked())
        except ValueError as exc:
            self.apply.setEnabled(False)
            self.apply.setText("매핑 적용")
            self.summary.setText(self.totals + "    ·    " + str(exc))
            return
        self.summary.setText(self.totals + "    ·    적용하지 않는 행은 기존 설정을 유지합니다.")
        self.apply.setEnabled(True)
        self.apply.setText(f"전체 대조 결과 중 {self.accept_count:,}개 적용")
