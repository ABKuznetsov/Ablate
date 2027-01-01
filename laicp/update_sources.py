"""Release selection and parallel catalogue checks shared by Tk and Qt."""
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
import os
from queue import Empty, SimpleQueue
import re
import sys
from time import monotonic, time
from threading import Thread

from . import CORE_VERSION, component_updates, components, core_manager, core_updates
from .core_loader import version_key as _pin_key


# Keep component replacement off the runtime it may be updating.
installer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ablate-core")


def background_check(fn, *args):
    """A stalled catalogue or DNS lookup must not keep either desktop open."""
    result = Future()

    def run():
        if result.set_running_or_notify_cancel():
            try:
                result.set_result(fn(*args))
            except Exception as exc:
                result.set_exception(exc)
    Thread(target=run, daemon=True, name="ablate-check").start()
    return result


# Older hosts did not have the comparator for short versions like "1.2".
version_key = getattr(component_updates, "_key", _pin_key)


def shell_version():
    if not components.INSTALLED:
        return component_updates.app_version()
    selected = components.state("shell").selected.version
    return max(selected, components.RUNNING.get("shell") or selected, key=version_key)


def check_shell(current=None, *, allow_installer=False):
    """Offer a Shell wheel for a compatible Windows launcher."""
    if sys.platform != "win32":
        return None
    try:
        current = current or shell_version()
    except (OSError, ValueError):
        if allow_installer:
            return component_updates.check_app()
        raise

    catalog = component_updates._manifest("ablate_shell.json")
    release = component_updates.check_layer("shell", current, _catalog=catalog)
    if release is None:
        return None
    minimum = component_updates._layers(catalog)["shell"].get("minimum_host")
    if version_key(component_updates.app_version()) >= version_key(minimum):
        return release
    if allow_installer:
        installer = component_updates.check_app()
        if installer and version_key(installer.version) >= version_key(minimum):
            return installer
    return None


@dataclass(frozen=True)
class PluginUpdates:
    offers: tuple

    @property
    def summary(self):
        return "\n".join(f"{o.title}  ·  {o.current} → {o.asset.version}  ·  {o.repository}" for o in self.offers)


def offers(shell, core, core_notes, app, plugins=None):
    """Offer the full installer last as accepting it may close the workbench."""
    releases = (("shell", shell), ("core", core), ("plugins", plugins), ("app", app))
    return [(key, release, core_notes if key == "core" else release.summary)
            for key, release in releases if release is not None]


def cache_dir():
    from launcher.fast_start import sci_root
    return sci_root() / "updates" / "ablate"


def download(asset):
    return component_updates.download(asset, cache_dir() / asset.sha256)


def install(source, release):
    """After confirmation, stage the installer or activate a verified component."""
    if source == "core":
        core_manager.install(release)
        return
    if source not in ("shell", "app") or release.component != source:
        raise ValueError("Пакет не соответствует выбранному компоненту.")
    path = download(release)
    if source == "app":
        return path
    components.change("shell", "install", path, release.sha256)


def lookup(source, active=None, *, current_shell=None):
    """Fetch one offer. The optional predicate allows cancellation before fetching notes."""
    notes = ""
    if source == "plugins":
        from .plugin_catalogue import scan
        result = scan()
        installed = tuple(o for o in result.offers if o.current)
        if result.errors and not installed:
            raise ValueError(result.errors[0])
        release = PluginUpdates(installed) if installed else None
    elif source == "shell":
        release = check_shell(current_shell)
    elif source == "app":
        candidate = (component_updates.check_app() if sys.platform == "darwin"
                     else check_shell(current_shell, allow_installer=True))
        release = candidate if candidate and candidate.component == "app" else None
    elif source == "core":
        version = core_manager.status()["selected"]
        previews = bool(re.search(r"(?:a|b|rc)[0-9]+$", version))
        release = core_manager.check(previews)
        if release is not None and (active is None or active()):
            try:
                notes = core_updates.changelog(release)
            except Exception:
                pass  # Release notes must not hide an available update.
    else:
        raise ValueError("Неизвестный компонент обновления.")
    return release, notes


def start(sources, results, active=None, *, fetch=lookup, current=shell_version):
    """Check catalogues independently. A stalled request must not keep the app open."""
    def check(source):
        if active is not None and not active():
            return
        try:
            release, notes = fetch(source, active)
        except Exception:
            results.put((source, None, "", False))
        else:
            results.put((source, release, notes, True))

    # macOS installs a complete PKG. Only Windows combines the Shell and
    # bootstrap checks, since a wheel there can require a newer installer.
    program_sources = sources & {"app", "shell"} if sys.platform == "win32" else set()

    def check_program():
        if active is not None and not active():
            return
        allow_installer = "app" in program_sources
        try:
            version = current()
        except (ValueError, OSError):
            if "shell" in program_sources:
                results.put(("shell", None, "", False))
            if allow_installer:
                try:
                    results.put(("app", component_updates.check_app(), "", True))
                except (ValueError, OSError):
                    results.put(("app", None, "", False))
            return
        try:
            release = check_shell(version, allow_installer=allow_installer)
        except Exception:
            for source in program_sources:
                results.put((source, None, "", False))
        else:
            for source in program_sources:
                results.put((source, release if release and release.component == source else None, "", True))

    if program_sources:
        Thread(target=check_program, name="ablate-update-shell", daemon=True).start()
    for source in sources - program_sources:
        Thread(target=check, args=(source,), name=f"ablate-update-{source}", daemon=True).start()


def sources(os_name, platform):
    keys = {"core", "plugins"}
    if os_name == "nt" and platform == "win32":
        keys.update(("app", "shell"))
    elif platform == "darwin":
        keys.add("app")
    return keys


def stamp(source, platform):
    version = CORE_VERSION if source == "core" else components.RUNNING.get("shell", "")
    return f"updates/lastSuccess/{platform}/{components.APP['version']}/{version or 'base'}/{source}"


def recent(value, now):
    # Retrying a failed catalogue must not repeat a prompt from the other catalogue.
    try:
        saved, version = value.split("|")
        if version:
            version_key(version)
        if 0 <= now - int(saved) < 86400:
            return version
    except (AttributeError, TypeError, ValueError):
        pass
    return None


def preferred(shell, app, recent):
    # Older Qt builds also call this when collecting their background checks.
    if shell or (app and recent.get("shell") and version_key(app.version) <= version_key(recent["shell"])):
        app = None
    return shell, app


class Check:
    """One check shared by startup and Help, including partial failures and late replies."""
    def __init__(self, read_stamp=None, active=None):
        self.results = SimpleQueue()
        self.answers = {}
        self.sources = sources(os.name, sys.platform)
        self.recent = {}
        if read_stamp:
            now = time()
            self.recent = {k: recent(read_stamp(stamp(k, sys.platform)), now) for k in self.sources}
            self.sources = {k for k in self.sources if self.recent[k] is None}
        self.deadline = monotonic() + 30
        if self.sources:
            start(self.sources, self.results, active)

    def manual(self):
        extra = sources(os.name, sys.platform) - self.sources
        self.sources = self.sources | extra
        self.recent = {}
        self.deadline = monotonic() + 30
        if extra:
            start(extra, self.results, None)

    def ready(self):
        while True:
            try:
                key, release, notes, ok = self.results.get_nowait()
            except Empty:
                return len(self.answers) == len(self.sources) or monotonic() >= self.deadline
            self.answers[key] = (release, notes) if ok else None

    def finish(self):
        available = {k: v[0] for k, v in self.answers.items() if v}
        shell, app = preferred(available.get("shell"), available.get("app"), self.recent)
        notes = (self.answers.get("core") or (None, ""))[1]
        now = int(time())
        stamps = {stamp(k, sys.platform): f"{now}|{getattr(v, 'version', '')}" for k, v in available.items()}
        releases = shell, available.get("core"), notes, app, available.get("plugins")
        return releases, self.sources - available.keys(), stamps
