"""Measurement states in the sidebar, counted before applying the state filter."""
from PySide6.QtCore import QSignalBlocker, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics
from PySide6.QtWidgets import QComboBox, QListView, QSizePolicy, QStyle, QStyledItemDelegate

from laicp.language import tr
from .style import colors


_COUNT = Qt.UserRole + 1


class _StateRows(QStyledItemDelegate):
    """Keep the text column and count badges aligned, including for iconless rows."""
    def sizeHint(self, option, index):
        font = QFont(option.font)
        font.setWeight(QFont.DemiBold)
        metrics = QFontMetrics(font)
        return QSize(metrics.horizontalAdvance(index.data()) + metrics.horizontalAdvance("0000")
                     + metrics.height() + 56, metrics.height() + 12)

    def paint(self, painter, option, index):
        c = self.palette
        available = bool(index.flags() & Qt.ItemIsEnabled)
        selected = available and bool(option.state & QStyle.State_Selected)
        count = index.data(_COUNT)
        font = QFont(option.font)
        if available:
            font.setWeight(QFont.DemiBold)
        painter.save()
        painter.setFont(font)
        painter.setRenderHint(painter.RenderHint.Antialiasing)
        metrics = painter.fontMetrics()
        area = option.rect.adjusted(0, 1, 0, -1)
        painter.setPen(Qt.NoPen)
        if selected:
            painter.setBrush(QColor(c["selected"]))
            painter.drawRoundedRect(area, 4, 4)
        elif not available:
            painter.setOpacity(.48)
        content = area.adjusted(8, 0, -8, 0)
        size = metrics.height()
        symbol = index.data(Qt.DecorationRole)
        if symbol:
            symbol.paint(painter, content.left(), content.center().y() - size // 2, size, size)
        badge = content.adjusted(0, 2, 0, -2)
        badge.setLeft(badge.right() - metrics.horizontalAdvance("0" * max(2, len(str(count)))) - 10)
        if count and not selected:
            painter.setBrush(QColor(c["hover"]))
            painter.drawRoundedRect(badge, 5, 5)
        painter.setPen(QColor(c["selection_text"] if selected else c["text"]))
        content.setLeft(content.left() + size + 7)
        content.setRight(badge.left() - 8)
        painter.drawText(content, Qt.AlignVCenter | Qt.AlignLeft, index.data())
        if count and not selected:
            painter.setPen(QColor(c["accent_text"]))
        painter.drawText(badge, Qt.AlignCenter, str(count))
        painter.restore()


class StateFilter(QComboBox):
    def __init__(self, filters):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setView(QListView(self))
        self.rows = _StateRows(self)
        self.rows.palette = colors()
        self.setItemDelegate(self.rows)
        for key, title in filters.items():
            self.addItem(title, key)
        self.setMaxVisibleItems(self.count())
        self.set_counts({})

    def exhausted(self, counts):
        """Only release a previously populated state when another row can be shown."""
        key = self.currentData()
        return key != "all" and counts["all"] > 0 and not counts.get(key) and self.currentData(_COUNT) > 0

    def set_counts(self, counts):
        self.setToolTip(self.currentText())
        with QSignalBlocker(self):
            for row in range(self.count()):
                key = self.itemData(row)
                n = counts.get(key, 0)
                item = self.model().item(row)
                enabled = key == "all" or n > 0 or (key == "warnings" and counts.get("all", 0) > 0)
                if self.itemData(row, _COUNT) != n or item.isEnabled() != enabled:
                    item.setData(n, _COUNT)
                    item.setAccessibleDescription(str(n))
                    item.setEnabled(enabled)

    def showPopup(self):
        self.rows.palette = colors()
        self.setItemData(self.findData("warnings"),
                         tr("Измерения с замечаниями по результатам «Проверки серии»."), Qt.ToolTipRole)
        view = self.view()
        # A narrow sidebar should not force the popup to abbreviate long states.
        width = view.sizeHintForColumn(0) + view.verticalScrollBar().sizeHint().width() + 16
        view.setMinimumWidth(min(width, self.screen().availableGeometry().width() - 16))
        super().showPopup()
