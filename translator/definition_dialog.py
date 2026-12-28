"""Match a supplier workbook against one receiver snapshot before applying rules."""
from collections import Counter
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QHBoxLayout, QLineEdit, QScrollArea,
    QStackedWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from definition_columns import Columns, DATA, button, label
from definitions import compare_many, merge_checked, percent_preview, read_sheets


def table(headers, widths):
    tree = QTreeWidget()
    tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
    tree.setRootIsDecorated(False)
    tree.setUniformRowHeights(True)
    tree.setAlternatingRowColors(True)
    tree.setHeaderLabels(headers)
    for i, width in enumerate(widths):
        tree.setColumnWidth(i, width)
    return tree


def add_row(tree, fields):
    item = QTreeWidgetItem(tree, fields)
    for i, value in enumerate(fields):
        item.setToolTip(i, value)
    return item


def search(tree, text, category="전체"):
    words = text.casefold().split()
    first = None
    for i in range(tree.topLevelItemCount()):
        item = tree.topLevelItem(i)
        body = " ".join(item.text(j) for j in range(tree.columnCount())).casefold()
        visible = (category == "전체" or item.text(1) == category) and all(w in body for w in words)
        item.setHidden(not visible)
        if visible and first is None:
            first = item
    tree.setCurrentItem(first)


class PickTag(QDialog):
    def __init__(self, parent, match):
        super().__init__(parent)
        self.setWindowTitle("수신 태그 선택")
        self.resize(905, 440)
        layout = QVBoxLayout(self)
        v = match.values
        layout.addWidget(label(f"{match.sheet}  {match.line}행     {v['target']}   /   {v['quantity']}", "section"))
        layout.addWidget(label("    ".join(filter(None, (v.get(k) for k in ("path", "code", "node", "uri"))))))
        self.query = QLineEdit()
        self.query.setPlaceholderText("서버 경로, 태그 코드, NodeId, Namespace URI 검색")
        layout.addWidget(self.query)
        self.tree = table(["수신 경로", "태그 코드", "NodeId", "Namespace URI"], (320, 110, 148, 245))
        layout.addWidget(self.tree)
        for key in match.choices:
            sample = parent.snapshot.tags[key]
            item = add_row(self.tree, (sample.path_text, sample.browse_name, key[2], key[1]))
            item.setData(0, DATA, list(key))
        self.query.textChanged.connect(self.filter)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        bar.addWidget(label("정의서의 주소와 일치하는 수신 태그 중에서 선택하세요.", "muted"))
        bar.addStretch()
        self.ok = button("선택한 태그로 대조", self.accept, True)
        bar.addWidget(self.ok)
        bar.addWidget(button("취소", self.reject))
        self.ok.setEnabled(False)
        self.tree.currentItemChanged.connect(lambda item, _: self.ok.setEnabled(item is not None))
        self.tree.itemClicked.connect(lambda item, _: self.ok.setEnabled(item is not None))
        self.tree.setCurrentItem(None)

    def filter(self, text):
        search(self.tree, text)
        self.tree.setCurrentItem(None)


class DefinitionDialog(QDialog):
    def __init__(self, parent, filename, snapshot, rules):
        super().__init__(parent)
        self.snapshot, self.rules = snapshot, rules
        self.matches = []
        self.updated = None
        self.accept_count = 0
        self.overrides = {}
        self.setWindowTitle("태그 정의서 대조")
        self.resize(1140, 745)
        layout = QVBoxLayout(self)
        self.title = label("1   Excel 열 지정", "section")
        top = QHBoxLayout()
        top.addWidget(self.title)
        top.addStretch()
        top.addWidget(label(Path(filename).name, "muted"))
        layout.addLayout(top)
        self.setStyleSheet("QDialog {background:#f4f7f6;} QListWidget {background:white; border:1px solid #b5c8bf;"
                           "alternate-background-color:#f4f8f6; selection-background-color:#cee8da;"
                           "selection-color:#123d2f;} QListWidget::item {padding:5px;}")
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        sheets = read_sheets(filename)
        mapping = sheets.get("태그 매핑")
        if mapping and "원본 확인" in mapping[0] and "NodeId" in mapping[0]:
            raise ValueError("Translator에서 만든 파일입니다. ‘매핑 Excel 불러오기’를 사용하세요.")
        self.form = Columns(sheets, snapshot)
        scroll = QScrollArea()
        scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget {background:#f4f7f6;}")
        scroll.setWidget(self.form)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.stack.addWidget(scroll)
        self.scroll = scroll
        review = QWidget()
        self.stack.addWidget(review)
        results = QVBoxLayout(review)
        results.setContentsMargins(0, 0, 0, 0)
        filters = QHBoxLayout()
        results.addLayout(filters)
        self.query = QLineEdit()
        self.query.setPlaceholderText("시트, 태그, 경로, 주소 또는 측정 항목 검색")
        self.query.textChanged.connect(self.filter_rows)
        filters.addWidget(self.query)
        self.filter = QComboBox()
        self.filter.addItems(["전체", "일치", "직접 지정", "매핑 다름", "후보", "확인 필요", "중복", "정의서만", "수신만"])
        self.filter.currentTextChanged.connect(self.filter_rows)
        filters.addWidget(self.filter)
        self.pick = button("수신 태그 선택…", self.pick_tag)
        filters.addWidget(self.pick)
        self.reset_pick = button("지정 취소", lambda: self.assign(None))
        filters.addWidget(self.reset_pick)
        self.table = table(["시트 / 행", "대조 결과", "서버 경로", "NodeId", "측정 대상", "측정 항목",
                            "원본 → 출력", "Namespace URI", "확인 내용"],
                           (115, 91, 223, 104, 114, 122, 108, 217, 234))
        self.table.currentItemChanged.connect(self.show_detail)
        results.addWidget(self.table, 1)
        self.detail = label("")
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.detail.setWordWrap(True)
        results.addWidget(self.detail)
        self.summary = label("", "section")
        self.summary.setWordWrap(True)
        results.addWidget(self.summary)
        options = QHBoxLayout()
        layout.addLayout(options)
        self.english = QCheckBox("측정 항목 영문 표기")
        self.english.setChecked(True)
        self.english.setToolTip("압력은 Pressure, 온도는 Temperature 등으로 표시합니다. 원문은 설명에 남깁니다.")
        self.percent = QCheckBox("fraction을 %로 환산")
        self.changes = QCheckBox("기존 매핑을 정의서 기준으로 교체")
        self.candidates = QCheckBox("주소 확인을 마친 후보 전체 포함")
        for box in (self.english, self.percent, self.changes, self.candidates):
            options.addWidget(box)
        self.changes.toggled.connect(self.count)
        self.candidates.toggled.connect(self.count)
        options.addStretch()
        self.back = button("열 지정으로 돌아가기", self.edit)
        self.run = button("대조하기", self.review, True)
        self.apply = button("매핑 적용", self.accept, True)
        for b in (self.back, self.run, self.apply, button("취소", self.reject)):
            options.addWidget(b)
        self.edit()

    def edit(self):
        self.title.setText("1   Excel 열 지정")
        self.stack.setCurrentIndex(0)
        self.matches.clear()
        self.table.clear()
        self.updated = None
        self.accept_count = 0
        self.overrides.clear()
        for w in (self.back, self.apply, self.changes, self.candidates):
            w.hide()
        for w in (self.run, self.english, self.percent):
            w.show()
        self.apply.setEnabled(False)
        self.changes.setChecked(False)
        self.candidates.setChecked(False)
        self.filter.setCurrentIndex(0)
        self.query.clear()

    def review(self):
        try:
            matches = compare_many(self.snapshot, self.rules, self.form.plans(), self.english.isChecked(),
                                   self.percent.isChecked(), self.overrides)
        except ValueError as exc:
            self.form.note.setText(str(exc))
            self.scroll.ensureWidgetVisible(self.form.note)
            return
        self.title.setText("2   태그 대조 결과")
        self.stack.setCurrentIndex(1)
        for w in (self.run, self.english, self.percent):
            w.hide()
        for w in (self.back, self.apply):
            w.show()
        self.table.clear()
        self.matches = matches
        counts = Counter(m.category for m in matches)
        self.changes.setVisible(bool(counts["매핑 다름"]))
        self.candidates.setVisible(any(m.candidate and m.rule for m in matches))
        self.table.setUpdatesEnabled(False)
        for m in matches:
            r = m.rule
            v = m.values
            unit = r.reference[2] if r else v.get("unit", "")
            if r and r.unit != unit:
                unit += " → " + r.unit
            fields = (f"{m.sheet} / {m.line}" if m.line else "—", m.category, m.path.removeprefix("Objects › ") or v.get("code", ""),
                      m.node, r.target if r else v.get("target", ""), r.quantity if r else v.get("quantity", ""),
                      unit, m.key[1] if m.key else v.get("uri", ""), m.reason)
            item = add_row(self.table, fields)
            if m.category not in ("일치", "직접 지정"):
                item.setForeground(1, Qt.GlobalColor.darkRed)
        self.table.setUpdatesEnabled(True)
        self.totals = "    ".join(f"{k} {v}개" for k, v in counts.items())
        self.count()
        self.filter_rows()

    def current(self):
        i = self.table.indexOfTopLevelItem(self.table.currentItem())
        if 0 <= i < len(self.matches):
            return self.matches[i]

    def show_detail(self, *_):
        m = self.current()
        self.reset_pick.setEnabled(bool(m and m.row_id in self.overrides))
        self.pick.setEnabled(bool(m and m.choices))
        if not m:
            self.detail.clear()
            return
        conversion = percent_preview(self.snapshot.tags[m.key], m.rule.reference[2], m.rule.unit) if m.rule else ""
        v = m.values
        source = "   ".join(filter(None, (v.get(k) for k in ("path", "code", "node", "uri"))))
        received = "   ".join(filter(None, (m.path, m.node, m.key[1]))) if m.key else "—"
        self.detail.setText(f"Excel     {source or '—'}\n수신       {received}\n{m.reason}    {conversion}")

    def filter_rows(self, *_):
        search(self.table, self.query.text(), self.filter.currentText())
        self.show_detail()

    def pick_tag(self):
        dlg = PickTag(self, self.current())
        if dlg.exec() and dlg.tree.currentItem():
            self.assign(tuple(dlg.tree.currentItem().data(0, DATA)))
        dlg.deleteLater()

    def assign(self, key):
        row = self.current().row_id
        if key is None:
            self.overrides.pop(row, None)
        else:
            self.overrides[row] = key
        self.review()
        for i, m in enumerate(self.matches):
            if m.row_id == row and not self.table.topLevelItem(i).isHidden():
                self.table.setCurrentItem(self.table.topLevelItem(i))
                break

    def count(self):
        self.updated = None
        self.accept_count = 0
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
        self.summary.setText(self.totals + "    ·    필터로 가린 행도 적용합니다. 미적용 행은 기존 매핑을 유지합니다.")
        self.apply.setEnabled(True)
        self.apply.setText(f"전체 대조 결과 중 {self.accept_count:,}개 적용")
