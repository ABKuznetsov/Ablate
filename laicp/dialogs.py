"""Remember each Ablate dialog independently of its translated title or project."""
from PySide6.QtCore import QByteArray, QSettings
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QDialog

from .appearance import layout_file


def settings():
    return QSettings(str(layout_file("windows.ini")), QSettings.IniFormat)


class Dialog(QDialog):
    def __init__(self, parent=None, *, layout_key=None):
        super().__init__(parent)
        self._geometry_key = "windows/v1/" + (layout_key or type(self).__name__)
        self._opening = None
        self._restored = False

    def _state(self):
        return self.geometry(), self.isMaximized()

    def resize_default(self, width, height):
        """A later preview can grow to fit its contents until the user resizes it."""
        if not self._restored and (self._opening is None or self._state() == self._opening):
            self.resize(width, height)
            if self._opening is not None:
                self._opening = self._state()

    def showEvent(self, event):
        super().showEvent(event)
        if event.spontaneous() or self._opening is not None:
            return
        data = settings().value(self._geometry_key)
        self._restored = isinstance(data, QByteArray) and self.restoreGeometry(data)
        if self._restored and not self.isMaximized():
            # A previously attached monitor may have disappeared or changed scale.
            frame = self.frameGeometry()
            screen = QGuiApplication.screenAt(frame.center()) or self.screen()
            area = screen.availableGeometry()
            margins = frame.size() - self.size()
            self.resize(self.size().boundedTo(area.size() - margins))
            frame = self.frameGeometry()
            x = max(area.left(), min(frame.left(), area.right() - frame.width() + 1))
            y = max(area.top(), min(frame.top(), area.bottom() - frame.height() + 1))
            self.move(x, y)
        self._opening = self._state()

    def hideEvent(self, event):
        if not event.spontaneous() and self._opening is not None:
            if self._state() != self._opening and not self.isMinimized():
                settings().setValue(self._geometry_key, self.saveGeometry())
            self._opening = None
        super().hideEvent(event)
