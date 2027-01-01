"""Share application and core checks between startup and the Help command."""
import sys
from time import monotonic, time

from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication

from laicp import components, update_sources


_KEY = "updates/checkAtStartup"
_DELAY_MS = 5000
_POLL_MS = 120
_generation = 0

def enabled() -> bool:
    return QSettings("SCI", "Ablate").value(_KEY, True, type=bool)


def set_enabled(value: bool):
    global _generation
    if not value:
        # Re-enabling checks must not revive results from an earlier request.
        _generation += 1
    QSettings("SCI", "Ablate").setValue(_KEY, bool(value))


class _CheckTimer(QTimer):
    def __init__(self, window):
        super().__init__(window)
        self.generation = _generation
        self.check = None
        self.notice = None
        self.shell_migration = None
        self.timeout.connect(self.tick)
        QApplication.instance().aboutToQuit.connect(self.stop)
        self.start(_DELAY_MS)

    def manual(self, notice):
        if self.isActive() and self.check and self.generation == _generation:
            self.check.manual()
        else:
            self.check = update_sources.Check()
        self._start_shell_migration()
        self.notice = notice
        self.start(_POLL_MS)

    def _start_shell_migration(self, read_stamp=None):
        if self.shell_migration is not None or hasattr(update_sources, "check_shell"):
            return
        if sys.platform != "win32" or not components.INSTALLED:
            return
        stamp = update_sources.stamp("shell-catalogue", sys.platform)
        if read_stamp and update_sources.recent(read_stamp(stamp), time()) is not None:
            return
        from .update_dialog import _shell_release
        self.shell_migration = update_sources.background_check(_shell_release)

    def cancel(self):
        self.notice = None
        self.shell_migration = None
        self.stop()

    def tick(self):
        if self.notice is None and (self.generation != _generation or not self.parent().isVisible()):
            self.stop()
            return
        if self.check is None:
            if not enabled():
                self.stop()
                return
            settings = QSettings("SCI", "Ablate")
            generation = self.generation
            def read_stamp(key):
                return settings.value(key, "", type=str)
            self.check = update_sources.Check(read_stamp, lambda: generation == _generation)
            self._start_shell_migration(read_stamp)
            if not self.check.sources and self.shell_migration is None:
                self.stop()
                return
            self.start(_POLL_MS)
            return
        if not self.check.ready():
            return
        migration = self.shell_migration
        if migration is not None and not migration.done() and monotonic() < self.check.deadline:
            return
        self.stop()
        self.shell_migration = None
        notice, self.notice = self.notice, None
        if notice is None and not enabled():
            return
        (shell, core, notes, app, plugins), failed, stamps = self.check.finish()
        if migration is not None:
            try:
                release = migration.result(timeout=0)
            except Exception:
                failed.add("shell")
            else:
                failed.discard("shell")
                key = update_sources.stamp("shell-catalogue", sys.platform)
                stamps[key] = f"{int(time())}|{release.version if release else ''}"
                if release is not None:
                    shell, app = release, None
        if components.INSTALLED:
            settings = QSettings("SCI", "Ablate")
            for key, value in stamps.items():
                settings.setValue(key, value)
        if notice is not None:
            notice.checked(shell, core, notes, app, failed, plugins=plugins)
        elif shell or core or app or plugins:
            self.parent().offer_updates(shell, core, notes, app=app, plugins=plugins)


def check_all(window, notice):
    timer = getattr(window, "_startup_updates", None)
    if timer is None:
        timer = window._startup_updates = _CheckTimer(window)
    timer.manual(notice)
    return timer


def attach(window):
    """Schedule an optional update offer, never a download or installation."""
    if (not components.INSTALLED or getattr(window, "_startup_updates", None) is not None
            or QApplication.platformName() in {"offscreen", "minimal", "minimalegl"}
            or any(arg in {"--cli", "--probe"} for arg in sys.argv[1:]) or not enabled()):
        return
    window._startup_updates = _CheckTimer(window)
