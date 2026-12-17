"""Format Qt item text without changing its edit role or saved representation."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QStyledItemDelegate, QToolTip


class NotationDelegate(QStyledItemDelegate):
    def __init__(self, parent, formatter):
        super().__init__(parent)
        self.formatter = formatter

    def helpEvent(self, event, view, option, index):
        tip = index.data(Qt.ToolTipRole)
        if isinstance(tip, str) and tip and event.type() == event.Type.ToolTip:
            value = self.formatter(tip)
            if value != tip:
                from html import escape
                QToolTip.showText(event.globalPos(), "<qt>" + escape(value).replace("\n", "<br>") + "</qt>", view)
                return True
        return super().helpEvent(event, view, option, index)

    def displayText(self, value, locale):
        text = super().displayText(value, locale)
        return self.formatter(text) if text else text
