"""Read-only subscription summary and per-tag server responses."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from live_session import LiveReceiver
from subscription_info import interval_text


class TagDetails(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("태그별 구독 정보")
        self.resize(1050, 560)
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("태그, 서버 경로 또는 NodeId 검색")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_rows)
        self.caption = QLabel()
        tools = QHBoxLayout()
        tools.addWidget(self.search, 1)
        tools.addWidget(self.caption)
        layout.addLayout(tools)
        self.table = QTreeWidget()
        self.table.setHeaderLabels(["태그", "서버 경로", "NodeId", "샘플링 주기", "큐 크기", "상태", "Namespace URI"])
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.setUniformRowHeights(True)
        self.table.header().setStretchLastSection(True)
        for col, width in enumerate([86, 240, 134, 112, 78, 93, 250]):
            self.table.setColumnWidth(col, width)
        layout.addWidget(self.table)
        close = QPushButton("닫기")
        close.clicked.connect(self.close)
        layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)

    def fill(self, info):
        self.table.clear()
        self.caption.setText(f"서버 적용값    ·    발행 주기 {interval_text(info.publishing)}")
        for row in info.items:
            values = [row.name, row.path, row.node, interval_text(row.sampling),
                      str(row.queue) if row.queue is not None else "—", row.status, row.uri]
            item = QTreeWidgetItem(self.table, values)
            for col, text in enumerate(values):
                item.setToolTip(col, text)
        self.filter_rows()

    def filter_rows(self):
        query = self.search.text().strip().casefold()
        for i in range(self.table.topLevelItemCount()):
            row = self.table.topLevelItem(i)
            row.setHidden(not any(query in row.text(col).casefold() for col in (0, 1, 2, 6)))


class SubscriptionView(QWidget):
    def __init__(self):
        super().__init__()
        self.info = None
        self.dialog = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.toggle = QToolButton()
        self.toggle.setText("구독 정보")
        self.toggle.setCheckable(True)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setStyleSheet("QToolButton { border:0; color:#174c35; font-weight:bold; padding:4px; }"
                                  "QToolButton:hover { background:#e5f2e9; }")
        self.count = QLabel()
        self.details = QPushButton("태그별 적용값")
        self.details.clicked.connect(self.open_details)
        self.details.setEnabled(False)
        tools = QHBoxLayout()
        tools.addWidget(self.toggle)
        tools.addWidget(self.count)
        tools.addStretch()
        tools.addWidget(self.details)
        layout.addLayout(tools)

        self.body = QWidget()
        grid = QGridLayout(self.body)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(1)
        self.body.setStyleSheet("QLabel { background:white; padding:3px 10px; }"
                                "QLabel[heading=true] { background:#e6efe9; font-weight:bold; }")
        for col, name in enumerate(("항목", "요청값", "서버 적용값")):
            label = QLabel(name)
            label.setProperty("heading", True)
            grid.addWidget(label, 0, col)
            grid.setColumnStretch(col, (4, 2, 3)[col])
        self.applied = []
        self.requested = []
        settings = [
            ("샘플링 주기 (Sampling Interval)", interval_text(LiveReceiver.sampling_ms),
             "서버가 태그 값의 변화를 확인하는 주기입니다."),
            ("발행 주기 (Publishing Interval)", interval_text(LiveReceiver.publishing_ms),
             "서버가 변경된 값을 모아 Bridge로 보내는 주기입니다."),
            ("큐 크기 (Queue Size)", str(LiveReceiver.queue_size),
             "서버가 전송 전에 태그별로 보관하는 변경값 개수입니다. 1이면 최신값만 보관합니다."),
        ]
        for i, (name, value, tip) in enumerate(settings, 1):
            cells = [QLabel(name), QLabel(value), QLabel("—")]
            for col, cell in enumerate(cells):
                cell.setToolTip(tip)
                grid.addWidget(cell, i, col)
            self.requested.append(cells[1])
            self.applied.append(cells[2])
        layout.addWidget(self.body)
        self.toggle.toggled.connect(self.expand)
        self.expand(False)
        self.count.setText("수신을 시작하면 서버 적용값이 표시됩니다.")
        self.count.setObjectName("caption")

    def expand(self, opened):
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if opened else Qt.ArrowType.RightArrow)
        if not opened and self.dialog:
            self.dialog.close()
        for w in (self.count, self.details, self.body):
            w.setVisible(opened)

    def refresh(self, info):
        if info is self.info:
            return
        self.info = info
        self.details.setEnabled(bool(info and info.items))
        for label, value in zip(self.applied, info.summary() if info else ("—",) * 3):
            label.setText(value)
        if info:
            total = len(info.items)
            self.count.setText(f"구독 태그 {info.count:,}개" + (
                f"    ·    미승인 {total - info.count:,}개" if info.count < total else ""))
        else:
            self.count.setText("수신을 시작하면 서버 적용값이 표시됩니다.")
        if self.dialog and self.dialog.isVisible():
            if info:
                self.dialog.fill(info)
            else:
                self.dialog.close()

    def open_details(self):
        if self.info:
            if self.dialog is None:
                self.dialog = TagDetails(self)
            self.dialog.search.clear()
            self.dialog.fill(self.info)
            self.dialog.show()
            self.dialog.raise_()
