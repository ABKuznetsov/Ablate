"""Share application and core checks between startup and the Help command."""
import os
from queue import Empty, SimpleQueue
import sys
from time import monotonic, time

from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication

from laicp import component_updates, components, core_manager, core_updates, update_sources
from laicp.update_sources import lookup, preferred as _preferred, shell_version as _shell_version


_KEY = "updates/checkAtStartup"
_DELAY_MS = 5000
_POLL_MS = 120
_LIMIT_SECONDS = 30
_generation = 0

def enabled() -> bool:
    return QSettings("SCI", "Ablate").value(_KEY, True, type=bool)


def set_enabled(value: bool):
    global _generation
    if not value:
        # Re-enabling checks must not revive results from an earlier request.
        _generation += 1
    QSettings("SCI", "Ablate").setValue(_KEY, bool(value))


def _sources():
    return update_sources.sources(os.name, sys.platform)


def _stamp(source):
    return update_sources.stamp(source, sys.platform)


def _recent(settings, source):
    return update_sources.recent(settings.value(_stamp(source), "", type=str), time())


class _CheckTimer(QTimer):
    def __init__(self, window):
        super().__init__(window)
        self.generation = _generation
        self.results = SimpleQueue()
        self.answers = {}
        self.success = set()
        self.deadline = None
        self.notice = None
        self.timeout.connect(self.tick)
        QApplication.instance().aboutToQuit.connect(self.stop)
        self.start(_DELAY_MS)

    def _start(self, sources):
        self.deadline = monotonic() + _LIMIT_SECONDS
        self.start(_POLL_MS)
        generation = self.generation if self.notice is None else None
        active = None if generation is None else lambda: generation == _generation
        update_sources.start(sources, self.results, active, fetch=lookup, current=_shell_version)

    def manual(self, notice):
        # Reuse in-flight results, but bypass the daily limit on explicit checks.
        if self.isActive() and self.deadline is not None and self.generation == _generation:
            running = self.pending
        else:
            running = set()
            self.results = SimpleQueue()
            self.answers.clear()
            self.success.clear()
        self.notice = notice
        self.recent = {}
        self.pending = _sources()
        self._start(self.pending - running)

    def cancel(self):
        self.notice = None
        self.stop()

    def tick(self):
        if self.notice is None and (self.generation != _generation or not self.parent().isVisible()):
            self.stop()
            return
        if self.deadline is None:
            if not enabled():
                self.stop()
                return
            sources = _sources()
            settings = QSettings("SCI", "Ablate")
            self.recent = {s: _recent(settings, s) for s in sources}
            self.pending = {s for s in sources if self.recent[s] is None}
            if not self.pending:
                self.stop()
                return
            self._start(self.pending)
            return
        while True:
            try:
                source, release, notes, success = self.results.get_nowait()
            except Empty:
                break
            self.answers[source] = release, notes
            if success:
                self.success.add(source)
        if len(self.answers) < len(self.pending) and monotonic() < self.deadline:
            return
        self.stop()
        notice, self.notice = self.notice, None
        if notice is None and not enabled():
            return
        if components.INSTALLED:
            settings = QSettings("SCI", "Ablate")
            for source in self.success:
                release, _ = self.answers[source]
                version = getattr(release, "version", "")
                settings.setValue(_stamp(source), f"{int(time())}|{version}")
        shell, _ = self.answers.get("shell", (None, ""))
        app, _ = self.answers.get("app", (None, ""))
        shell, app = _preferred(shell, app, self.recent)
        core, notes = self.answers.get("core", (None, ""))
        plugins, _ = self.answers.get("plugins", (None, ""))
        if notice is not None:
            notice.checked(shell, core, notes, app, self.pending - self.success, plugins=plugins)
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
