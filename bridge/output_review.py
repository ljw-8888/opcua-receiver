"""Review graphics-facing fields without matching tags by spelling or row order."""
from collections import Counter
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHeaderView, QHBoxLayout, QLineEdit, QPushButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout)
from hd_usda_translator.mapping import read_rules
from mapping_review import MappingReview, text
from project import load_project


def display_unit(rule):
    if rule.input_unit and rule.input_unit != rule.unit:
        return f"{rule.input_unit} → {rule.unit}"
    return rule.unit or ("단위 없음" if rule.unitless else "미확인")


def output_changes(before, after):
    """A rename is certain only when the original address is unchanged."""
    old = {k: r for k, r in before.items() if not r.excluded}
    new = {k: r for k, r in after.items() if not r.excluded}
    left, right = by_output(old), by_output(new)
    rows = []
    for name, k in left.items():
        if name in right:
            other = right[name]
            if display_unit(old[k]) != display_unit(new[other]):
                rows.append(("단위 변경", old[k], new[other]))
            if k != other:
                rows.append(("원본 변경", old[k], new[other]))
        elif k in new and new[k].output not in left:
            rows.append(("명칭 변경", old[k], new[k]))
            if display_unit(old[k]) != display_unit(new[k]):
                rows.append(("단위 변경", old[k], new[k]))
        else:
            rows.append(("누락", old[k], None))
    for name, k in right.items():
        if name not in left and not (k in old and old[k].output not in right):
            rows.append(("추가", None, new[k]))
    order = ("명칭 변경", "단위 변경", "누락", "추가", "원본 변경")
    return sorted(rows, key=lambda row: (order.index(row[0]), (row[1] or row[2]).output))


def summary(rows):
    counts = Counter(kind for kind, *_ in rows)
    return "    ".join(f"{k} {n:,}개" for k, n in counts.items()) or "변경 없음"


def describe(rule):
    return f"{rule.target} / {rule.quantity}  [{display_unit(rule)}]" if rule else "—"


def by_output(rules):
    return {r.output: addr for addr, r in rules.items() if not r.excluded}


class Comparison(QDialog):
    def __init__(self, parent, source, before, after):
        super().__init__(parent)
        rows = output_changes(before, after)
        left, right = by_output(before), by_output(after)
        self.setWindowTitle("매핑 비교")
        self.resize(min(1080, max(720, parent.width() - 40)), 480)
        layout = QVBoxLayout(self)
        layout.addWidget(text(source, "section"))
        matched = len(left.keys() & right.keys())
        layout.addWidget(text(f"기준 {len(left):,}개 중 대상·항목 일치 {matched:,}개    |    {summary(rows)}"))
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("측정 대상, 항목 또는 단위 검색")
        self.search.setClearButtonEnabled(True)
        filters.addWidget(self.search, 1)
        self.kind = QComboBox()
        self.kind.addItem("전체 변경 사항")
        self.kind.addItems(list(dict.fromkeys(row[0] for row in rows)))
        filters.addWidget(self.kind)
        layout.addLayout(filters)
        self.table = QTreeWidget()
        self.table.setHeaderLabels(["변경 내용", "기준 매핑", "비교 매핑"])
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for kind, a, b in rows:
            values = [kind, describe(a), describe(b)]
            if kind == "원본 변경":
                old, new = left[a.output], right[b.output]
                for i, addr in enumerate((old, new), 1):
                    values[i] += "\n" + "  ·  ".join(v for j, v in enumerate(addr) if old[j] != new[j])
            item = QTreeWidgetItem(self.table, values)
            for col, rule, lookup in ((1, a, left), (2, b, right)):
                if rule:
                    item.setToolTip(col, describe(rule) + "\n" + "\n".join(lookup[rule.output]))
        if not rows:
            QTreeWidgetItem(self.table, ["일치", "측정 대상, 항목, 단위와 원본 주소가 같습니다.", ""])
        self.search.textChanged.connect(self.filter_rows)
        self.kind.currentIndexChanged.connect(self.filter_rows)
        layout.addWidget(self.table, 1)
        layout.addWidget(text("측정 대상과 항목은 띄어쓰기까지 같아야 합니다. 주소가 다른 항목은 자동으로 연결하지 않습니다.", "muted"))
        close = QPushButton("닫기")
        close.clicked.connect(self.accept)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)

    def filter_rows(self):
        words = self.search.text().casefold().split()
        kind = self.kind.currentText() if self.kind.currentIndex() else ""
        for i in range(self.table.topLevelItemCount()):
            item = self.table.topLevelItem(i)
            line = " ".join(item.text(c) for c in range(3)).casefold()
            item.setHidden(bool(kind and kind != item.text(0)) or not all(word in line for word in words))


def compare_file(editor):
    path, _ = QFileDialog.getOpenFileName(editor, "비교할 기준 매핑 또는 프로젝트 선택", "",
                                           "매핑 또는 프로젝트 (*.json)")
    if not path:
        return
    try:
        try:
            _, old = read_rules(path)
        except (KeyError, ValueError):
            old = load_project(path).rules
    except Exception as exc:
        editor.message(f"기준 파일을 읽지 못했습니다. {exc}", True)
        return
    current = {k: rule for k, rule in editor.rules.items() if k in editor.rows}
    review = Comparison(editor, f"{Path(path).name}  →  현재 수신 목록의 매핑", old, current)
    review.exec()
    review.deleteLater()


class ExcelReview(MappingReview):
    def __init__(self, editor, filename, report):
        super().__init__(editor, filename, report)
        self.compare = QPushButton()
        self.compare.setAutoDefault(False)
        self.compare.clicked.connect(self.show_changes)
        self.layout().insertWidget(1, self.compare)
        self.update_selection()

    def update_selection(self):
        super().update_selection()
        if hasattr(self, "compare"):
            before = self.editor.rules
            self.diff = output_changes(before, before | self.selected())
            self.compare.setVisible(bool(before and self.diff))
            self.compare.setText("선택한 행 적용 전후 비교    " + summary(self.diff))

    def show_changes(self):
        before = self.editor.rules
        dialog = Comparison(self, "현재 매핑  →  선택한 Excel 행 적용 후", before, before | self.selected())
        dialog.exec()
        dialog.deleteLater()
