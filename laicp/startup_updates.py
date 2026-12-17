"""Defer installed-release checks and remember successful queries for one day."""
import os
from queue import Empty, SimpleQueue
import re
import sys
from threading import Thread
from time import monotonic, time

from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication

from . import CORE_VERSION, component_updates, components, core_manager, core_updates, plugin_catalogue
from .core_loader import version_key as _pin_key


_KEY = "updates/checkAtStartup"
_DELAY_MS = 5000
_POLL_MS = 120
_LIMIT_SECONDS = 30
_generation = 0

# Host manifests can use "1.2" as well as "1.2.0". Early hosts only had
# the three-part version comparator used by installed pins.
version_key = getattr(component_updates, "_key", _pin_key)


def enabled() -> bool:
    return QSettings("SCI", "Ablate").value(_KEY, True, type=bool)


def set_enabled(value: bool):
    global _generation
    if not value:
        # Re-enabling checks must not revive results from an earlier request.
        _generation += 1
    QSettings("SCI", "Ablate").setValue(_KEY, bool(value))


def _shell_version():
    if not components.INSTALLED:
        return component_updates.app_version()
    selected = components.state("shell").selected.version
    return max(selected, components.RUNNING.get("shell") or selected, key=version_key)


def lookup(source, generation=None, *, shell_version=None):
    """Fetch one offer without Qt. Manual callers also receive lookup failures."""
    notes = ""
    if source == "app":
        release = component_updates.check_app()
        # app.json belongs to the host. A newer Shell may already be running
        # or selected for the next launch without replacing that host.
        if release is not None and components.INSTALLED:
            current = shell_version or _shell_version()
            if version_key(release.version) <= max(version_key(current), version_key(components.APP["version"])):
                release = None
    elif source == "shell":
        release = component_updates.check_layer("shell", shell_version or _shell_version())
    elif source == "core":
        version = core_manager.status()["selected"]
        previews = bool(re.search(r"(?:a|b|rc)[0-9]+$", version))
        release = core_manager.check(previews)
        if release is not None and generation in (None, _generation):
            try:
                notes = core_updates.changelog(release)
            except Exception:
                # Optional release notes should never hide the update itself.
                pass
    else:
        raise ValueError("Неизвестный компонент обновления.")
    return release, notes


def _check(source, results, generation, shell_version=None):
    # Workers have no Qt objects, project data, or references to the window.
    try:
        release, notes = lookup(source, generation, shell_version=shell_version)
    except Exception:
        # Only explicit checks display connection errors.
        results.put((source, None, "", False))
    else:
        results.put((source, release, notes, True))


def _program(sources, results, generation):
    """Verify local wheels only once, then let both catalogues run independently."""
    try:
        version = _shell_version()
    except Exception:
        for source in sources:
            results.put((source, None, "", False))
        return
    if generation != _generation:
        return
    if "app" in sources:
        Thread(target=_check, args=("app", results, generation, version),
               name="ablate-update-app", daemon=True).start()
    layers = sources & {"shell", "plugins"}
    if not layers:
        return
    try:
        # The shell and both plugin formats share one GitHub manifest.
        catalog = component_updates._manifest("layers.json")
    except Exception:
        for source in layers:
            results.put((source, None, "", False))
        return
    for source in ("shell", "plugins"):
        if source not in layers or generation != _generation:
            continue
        try:
            release = (component_updates.check_layer("shell", version, _catalog=catalog)
                       if source == "shell" else plugin_catalogue.discover(catalog=catalog))
        except Exception:
            results.put((source, None, "", False))
        else:
            results.put((source, release, "", True))


def _stamp(source):
    version = CORE_VERSION if source == "core" else components.RUNNING.get("shell", "")
    return f"updates/lastSuccess/{sys.platform}/{components.APP['version']}/{version or 'base'}/{source}"


def _recent(settings, source):
    # Keep the offer version too. Retrying a failed catalogue must not produce
    # another prompt for the same release from the other catalogue.
    try:
        saved, version = settings.value(_stamp(source), "", type=str).split("|")
        if version:
            version_key(version)
        if 0 <= time() - int(saved) < 86400:
            return version
    except (TypeError, ValueError):
        pass
    return None


def _preferred(shell, app, recent):
    if shell and app:
        if version_key(app.version) > version_key(shell.version):
            shell = None
        else:
            app = None
    if shell and recent.get("app") and version_key(shell.version) <= version_key(recent["app"]):
        shell = None
    if app and recent.get("shell") and version_key(app.version) <= version_key(recent["shell"]):
        app = None
    return shell, app


class _CheckTimer(QTimer):
    def __init__(self, window):
        super().__init__(window)
        self.generation = _generation
        self.results = SimpleQueue()
        self.answers = {}
        self.success = set()
        self.deadline = None
        self.timeout.connect(self.tick)
        QApplication.instance().aboutToQuit.connect(self.stop)
        self.start(_DELAY_MS)

    def tick(self):
        if self.generation != _generation or not self.parent().isVisible():
            self.stop()
            return
        if self.deadline is None:
            if not enabled():
                self.stop()
                return
            sources = {"shell", "core", "plugins"}
            if (os.name == "nt" and sys.platform == "win32"
                    and callable(getattr(component_updates, "check_app", None))):
                sources.add("app")
            settings = QSettings("SCI", "Ablate")
            self.recent = {s: _recent(settings, s) for s in sources}
            self.pending = {s for s in sources if self.recent[s] is None}
            if not self.pending:
                self.stop()
                return
            self.deadline = monotonic() + _LIMIT_SECONDS
            self.setInterval(_POLL_MS)
            # Unlike executor pools, these one-shot threads do not join at exit
            # while a remote server or DNS resolver is unresponsive.
            if "core" in self.pending:
                Thread(target=_check, args=("core", self.results, self.generation),
                       name="ablate-update-core", daemon=True).start()
            if program := self.pending - {"core"}:
                Thread(target=_program, args=(program, self.results, self.generation),
                       name="ablate-update-shell", daemon=True).start()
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
        if not enabled():
            return
        settings = QSettings("SCI", "Ablate")
        for source in self.success:
            release, _ = self.answers[source]
            version = release.version if release and source != "plugins" else ""
            settings.setValue(_stamp(source), f"{int(time())}|{version}")
        shell, _ = self.answers.get("shell", (None, ""))
        app, _ = self.answers.get("app", (None, ""))
        shell, app = _preferred(shell, app, self.recent)
        core, notes = self.answers.get("core", (None, ""))
        plugins, _ = self.answers.get("plugins", (None, ""))
        options = {}
        if app:
            options["app"] = app
        if plugins:
            options["plugins"] = plugins
        if shell or core or options:
            self.parent().offer_updates(shell, core, notes, **options)


def attach(window):
    """Schedule an optional update offer, never a download or installation."""
    if (not components.INSTALLED or getattr(window, "_startup_updates", None) is not None
            or QApplication.platformName() in {"offscreen", "minimal", "minimalegl"}
            or any(arg in {"--cli", "--probe"} for arg in sys.argv[1:]) or not enabled()):
        return
    window._startup_updates = _CheckTimer(window)
