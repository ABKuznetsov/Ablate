"""Resizable work areas. Only a deliberate handle drag persists proportions."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QLayout, QSplitter, QSplitterHandle, QWidget

from .appearance import QSettings
from .style import colors
from laicp.language import tr


class Grip(QSplitterHandle):
    def __init__(self, orientation, splitter):
        super().__init__(orientation, splitter)
        self.setMouseTracking(True)
        self.setToolTip(tr("Потяните границу панели. Двойной щелчок вернёт исходные размеры."))

    def paintEvent(self, event):
        super().paintEvent(event)
        palette = colors()
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            active = self.underMouse() or self.splitter().highlight
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(palette["accent"] if active else palette["border"]))
            if self.orientation() == Qt.Horizontal:
                painter.drawRoundedRect(self.width()//2-1, self.height()//2-23, 3, 46, 1, 1)
            else:
                painter.drawRoundedRect(self.width()//2-23, self.height()//2-1, 46, 3, 1, 1)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.splitter().reset()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)


class Panels(QSplitter):
    def __init__(self, key, vertical=False):
        super().__init__(Qt.Vertical if vertical else Qt.Horizontal)
        self.key = "panels/v1/" + key
        self.setObjectName(key)
        self.defaults = []
        self.sidebar_index = None
        self.highlight = False
        self.setHandleWidth(9)
        self.setChildrenCollapsible(False)
        self.splitterMoved.connect(self.remember)

    def createHandle(self):
        return Grip(self.orientation(), self)

    def initialize(self, sizes):
        self.defaults = list(sizes)
        self.last_sizes = self.defaults
        values = QSettings("SCI", "Ablate").value(self.key)
        if isinstance(values, (tuple, list)) and len(values) == len(sizes):
            try:
                values = list(map(int, values))
                if all(0 < v < 100000 for v in values):
                    self.last_sizes = values
                    self.setSizes(values)
                    return
            except (TypeError, ValueError, OverflowError):
                pass
        self.setSizes(sizes)

    def remember(self, *_):
        sizes = self.sizes()
        nav = self.sidebar_index
        if nav is not None and self.widget(nav).isHidden():
            # The plot temporarily occupies the hidden sidebar and its handle.
            sizes[nav] = self.last_sizes[nav]
            sizes[1] = max(1, sizes[1] - sizes[nav] - self.handleWidth())
        if all(sizes):
            self.last_sizes = sizes
            QSettings("SCI", "Ablate").setValue(self.key, sizes)

    def reset(self):
        QSettings("SCI", "Ablate").remove(self.key)
        if self.defaults:
            self.last_sizes = self.defaults
            self.setSizes(self.defaults)


def split(key, widgets, sizes, *, vertical=False, stretch=0):
    panel = Panels(key, vertical)
    for i, widget in enumerate(widgets):
        if isinstance(widget, QLayout):
            container = QWidget()
            container.setLayout(widget)
            widget = container
        panel.addWidget(widget)
        panel.setStretchFactor(i, int(i == stretch))
    panel.initialize(sizes)
    return panel
