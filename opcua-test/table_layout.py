"""Resizable desktop tables with per-view column and navigation widths."""
from PySide6.QtCore import QObject, QEvent, QSettings, Qt
from PySide6.QtWidgets import QHeaderView, QAbstractItemView, QMenu


class TableLayout(QObject):
    def __init__(self, table, app, splitter=None):
        super().__init__(table)
        self.table = table
        self.splitter = splitter
        self.settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "OPCUA", app)
        self.key = None
        self.changing = False
        self.manual = False
        self.sidebar = self.settings.value("sidebar", 210, type=int)
        if splitter:
            splitter.setChildrenCollapsible(False)
            splitter.setHandleWidth(7)
            splitter.splitterMoved.connect(self._moved)
            self.restore_sidebar()
        table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        header = table.header()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(56)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.sectionResized.connect(self._resized)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self._menu)
        header.setToolTip("경계를 끌어 너비를 조절합니다. 오른쪽 클릭으로 기본 너비를 복원합니다.")
        table.viewport().installEventFilter(self)

    def _menu(self, point):
        menu = QMenu(self.table)
        reset = menu.addAction("열 너비 초기화")
        if menu.exec(self.table.header().mapToGlobal(point)) == reset:
            self.settings.remove(self.key)
            self.manual = False
            self._fit()

    def restore_sidebar(self):
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([self.sidebar, 1000])

    def _moved(self, pos, index):
        if index == 1:
            self.sidebar = self.splitter.sizes()[0]
            self.settings.setValue("sidebar", self.sidebar)

    def configure(self, key, widths, weights, order=None, compact=None):
        self.key = key
        self.widths, self.weights, self.compact = widths, weights, compact
        self.changing = True
        self.table.setColumnCount(len(widths))
        header = self.table.header()
        for i, col in enumerate(order or range(len(widths))):
            header.moveSection(header.visualIndex(col), i)
        saved = self.settings.value(key, [])
        self.manual = (isinstance(saved, list) and len(saved) == len(widths)
                       and all(str(w).isdigit() and 56 <= int(w) <= 10000 for w in saved))
        if self.manual:
            for col, width in enumerate(saved):
                self.table.setColumnWidth(col, int(width))
        self.changing = False
        self._fit()

    def _resized(self, *_):
        if self.key and not self.changing:
            self.manual = True
            self.settings.setValue(self.key, [self.table.columnWidth(i) for i in range(len(self.widths))])

    def _fit(self):
        if not self.key or self.changing or self.manual:
            return
        self.changing = True
        available = self.table.viewport().width()
        extra = max(0, available - sum(self.widths))
        # The trailing NodeId is also visible in the selection details. Keep
        # the mapping status in view before reserving space for that column.
        if self.compact and available < sum(self.widths):
            last = self.table.header().logicalIndex(len(self.widths) - 1)
            minimum = sum(self.compact) - self.compact[last]
            span = sum(self.widths) - self.widths[last] - minimum
            scale = max(0, min(1, (available - minimum) / max(1, span)))
        else:
            scale = 1
        for i, width in enumerate(self.widths):
            if scale < 1:
                width = self.compact[i] + int((width - self.compact[i]) * scale)
            self.table.setColumnWidth(i, width + extra * self.weights[i] // sum(self.weights))
        self.changing = False

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize:
            self._fit()
        return False
