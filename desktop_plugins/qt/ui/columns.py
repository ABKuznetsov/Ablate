"""Resizable Qt columns. Only a user's drag or double click pins a width."""
from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QAbstractItemView, QHeaderView

from .appearance import QSettings


def columns(grid, key, widths=(), expand=None, *, measured=False):
    """Apply initial widths in logical pixels and share spare space among unpinned columns."""
    header = grid.horizontalHeader()
    if not hasattr(header, "_column_layout"):
        grid.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        header.setMinimumSectionSize(32)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.Interactive)
        header._column_layout = _Columns(header)
    header._column_layout.configure(key, widths, expand, measured)


class _Columns(QObject):
    def __init__(self, header):
        super().__init__(header)
        self.dragging = False
        self.changed = False
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.layout)
        header.sectionCountChanged.connect(self.schedule)
        header.sectionResized.connect(self.resized)
        header.sectionHandleDoubleClicked.connect(self.fit)
        header.viewport().installEventFilter(self)

    def configure(self, key, widths, expand, measured):
        self.key = "columns/v1/" + key if key else ""
        self.widths = tuple(widths)
        self.expand = expand
        self.measured = measured
        self.pinned = {}
        if self.key:
            saved = QSettings("SCI", "Ablate").value(self.key)
            if isinstance(saved, dict):
                for i, size in saved.items():
                    if isinstance(i, str) and i.isdecimal() and len(i) <= 6 and type(size) is int and 0 < size < 100000:
                        self.pinned[int(i)] = size
        self.layout()

    def schedule(self, *_):
        self.timer.start(0)

    def layout(self):
        header = self.parent()
        if self.dragging or not header.count():
            return
        grid = header.parentWidget()
        scale = 1 if self.measured else max(1, grid.font().pixelSize() / 13)
        row_height = grid.fontMetrics().height() + 6
        # A few representative rows cover the embedded calibration and plugin
        # editors without walking every measurement of a long series.
        if grid.model() is not None:
            for row in range(min(3, grid.model().rowCount())):
                for col in range(min(12, header.count())):
                    widget = grid.indexWidget(grid.model().index(row, col))
                    if widget is not None:
                        row_height = max(row_height, widget.sizeHint().height() + 2)
        vertical = grid.verticalHeader()
        if vertical.defaultSectionSize() != getattr(self, "_last_height", None):
            self._base_height = vertical.defaultSectionSize()
        vertical.setMinimumSectionSize(row_height)
        self._last_height = max(self._base_height, row_height)
        if vertical.defaultSectionSize() != self._last_height:
            vertical.setDefaultSectionSize(self._last_height)
        sizes = {}
        for i in range(header.count()):
            if header.isSectionHidden(i):
                continue
            default = self.widths[i] if i < len(self.widths) else header.defaultSectionSize()
            preferred = max(round(default * scale), min(420, header.sectionSizeHint(i) + 8))
            sizes[i] = max(header.minimumSectionSize(), self.pinned.get(i, preferred))
        flexible = [i for i in sizes if i not in self.pinned and (self.expand is None or i in self.expand)]
        if flexible:
            extra = max(0, header.viewport().width() - sum(sizes.values()))
            share, remainder = divmod(extra, len(flexible))
            for n, i in enumerate(flexible):
                sizes[i] += share + (n < remainder)
        for i, width in sizes.items():
            if header.sectionSize(i) != width:
                header.resizeSection(i, width)
        if grid.property("fitAllRows"):
            grid.setMinimumHeight(header.height() + vertical.length() +
                                  grid.horizontalScrollBar().sizeHint().height() + 4)

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind in (QEvent.Show, QEvent.FontChange) or (kind == QEvent.Resize and event.size().width() != event.oldSize().width()):
            self.schedule()
        elif kind == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            self.dragging = True
        elif kind == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            self.dragging = False
            self.save()
        return False

    def resized(self, i, old, size):
        if self.dragging and size > 0:
            self.pinned[i] = size
            self.changed = True

    def fit(self, i):
        # Native content hints can omit the cell margins of the current Qt style.
        header = self.parent()
        header.resizeSection(i, header.sectionSize(i) + 2 * header.fontMetrics().averageCharWidth())
        self.pinned[i] = header.sectionSize(i)
        self.changed = True
        self.save()

    def save(self):
        if self.changed and self.key:
            QSettings("SCI", "Ablate").setValue(self.key, {str(i): w for i, w in self.pinned.items()})
        self.changed = False
