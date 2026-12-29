"""Side-by-side readings from one immutable Bridge frame."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QDialog, QHeaderView, QLabel, QLineEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from display_format import natural_key, korea_time
from source_rules import ORIGINS


class SourceView(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("실측 · 해석 비교")
        self.resize(890, 570)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.items = {}
        layout = QVBoxLayout(self)
        self.count = QLabel()
        layout.addWidget(self.count)
        self.search = QLineEdit()
        self.search.setPlaceholderText("측정 대상 또는 항목 검색")
        self.search.setClearButtonEnabled(True)
        layout.addWidget(self.search)
        self.table = QTreeWidget()
        self.table.setHeaderLabels(["측정 대상", "측정 항목", "HYCONIS  실측", "HYSYS  해석"])
        self.table.header().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.setUniformRowHeights(True)
        layout.addWidget(self.table)
        layout.addWidget(QLabel("매핑 없음    이 출처로 연결한 태그가 없습니다.   |   각 값에 마우스를 올리면 원본 태그와 수신 시각이 보입니다."))
        self.search.textChanged.connect(self.filter_rows)

    def filter_rows(self):
        words = self.search.text().casefold().split()
        for key, item in self.items.items():
            item.setHidden(not all(word in " ".join(key).casefold() for word in words))

    def render(self, rows, display, states):
        fields = {}
        for m in rows:
            if getattr(m, "origin", "") and m.target:
                fields.setdefault((m.target, m.quantity), {})[m.origin] = m
        if self.items.keys() != fields.keys():
            self.table.clear()
            self.items = {key: QTreeWidgetItem(self.table, list(key)) for key in
                          sorted(fields, key=lambda pair: tuple(map(natural_key, pair)))}
            self.filter_rows()
        both = sum(len(group) == 2 for group in fields.values())
        self.count.setText(f"측정 항목 {len(fields)}개     두 출처 모두 매핑 {both}개     한쪽만 매핑 {len(fields)-both}개")
        for key, group in fields.items():
            item = self.items[key]
            for col, name in enumerate(ORIGINS, 2):
                m = group.get(name)
                live = m is not None and m.status == "Live" and m.value is not None
                if m is None:
                    text, detail = "매핑 없음", ""
                else:
                    text = f"{display(m.value)} {m.unit}".strip() if live else states.get(m.status, m.status)
                    detail = f"{m.identifier}    {m.quality}\n{korea_time(m.received_at)} KST\n{m.namespace_uri}"
                item.setText(col, text)
                item.setToolTip(col, detail)
                item.setForeground(col, QColor("#144536" if live else "#8b421f" if m else "#697979"))
