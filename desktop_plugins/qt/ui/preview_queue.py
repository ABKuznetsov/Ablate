"""Deliver preview results on the Qt event loop."""
from PySide6.QtCore import QCoreApplication, QTimer
from laicp import ui_preview


class PreviewQueue(ui_preview.PreviewQueue):
    def __init__(self, owner, *, priority=None, worker=None, delay=35):
        super().__init__(priority=priority, worker=worker)
        self.delay = delay
        # Keep polling cancelled requests until Core returns their resource grants.
        app = QCoreApplication.instance()
        self.timer = QTimer(app, interval=35)
        self.timer.timeout.connect(self.poll)
        self.timer.queue = self
        owner.destroyed.connect(self.dispose)
        app.aboutToQuit.connect(self.close)

    def arm(self):
        self.timer.start(self.delay)

    def close(self):
        if self.timer is None:
            return
        self.timer.stop()
        super().close()
        if self.disposed:
            self.timer.parent().aboutToQuit.disconnect(self.close)
            self.timer.queue = None
            self.timer.deleteLater()
            self.timer = None
