"""Release selection and parallel catalogue checks shared by Tk and Qt."""
from dataclasses import dataclass
import re
from threading import Thread

from . import CORE_VERSION, component_updates, components, core_manager, core_updates
from .core_loader import version_key as _pin_key


# Older hosts did not have the comparator for short versions like "1.2".
version_key = getattr(component_updates, "_key", _pin_key)


def shell_version():
    if not components.INSTALLED:
        return component_updates.app_version()
    selected = components.state("shell").selected.version
    return max(selected, components.RUNNING.get("shell") or selected, key=version_key)


@dataclass(frozen=True)
class PluginUpdates:
    offers: tuple

    @property
    def summary(self):
        return "\n".join(f"{o.title}  ·  {o.current} → {o.asset.version}  ·  {o.repository}" for o in self.offers)


def lookup(source, active=None, *, current_shell=None):
    """Fetch one offer. The optional predicate allows cancellation before fetching notes."""
    notes = ""
    if source == "app":
        release = component_updates.check_app()
        # app.json belongs to the host. A newer shell can be running or awaiting a restart.
        if release is not None and components.INSTALLED:
            current = current_shell or shell_version()
            if version_key(release.version) < version_key(current):
                release = None
    elif source == "plugins":
        from .plugin_catalogue import scan
        result = scan()
        installed = tuple(o for o in result.offers if o.current)
        if result.errors and not installed:
            raise ValueError(result.errors[0])
        release = PluginUpdates(installed) if installed else None
    elif source == "shell":
        release = component_updates.check_layer("shell", current_shell or shell_version())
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
    def check(source, version=None):
        try:
            release, notes = fetch(source, active, current_shell=version)
        except Exception:
            results.put((source, None, "", False))
        else:
            results.put((source, release, notes, True))

    def program():
        try:
            version = current()  # Verify local wheels only once for both catalogues.
        except Exception:
            # The full installer can repair an unreadable local Shell wheel.
            version = None
        if active is not None and not active():
            return
        if "app" in sources:
            app_version = version or components.RUNNING.get("shell") or components.APP["version"]
            Thread(target=check, args=("app", app_version), name="ablate-update-app", daemon=True).start()
        if "shell" in sources:
            if version is None:
                results.put(("shell", None, "", False))
            else:
                check("shell", version)

    if "core" in sources:
        Thread(target=check, args=("core",), name="ablate-update-core", daemon=True).start()
    if "plugins" in sources:
        Thread(target=check, args=("plugins",), name="ablate-update-plugins", daemon=True).start()
    if sources & {"app", "shell"}:
        Thread(target=program, name="ablate-update-shell", daemon=True).start()


def sources(os_name, platform):
    keys = {"shell", "core", "plugins"}
    if os_name == "nt" and platform == "win32" and callable(getattr(component_updates, "check_app", None)):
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
    if shell and app:
        if version_key(app.version) >= version_key(shell.version):
            shell = None
        else:
            app = None
    if shell and recent.get("app") and version_key(shell.version) <= version_key(recent["app"]):
        shell = None
    if app and recent.get("shell") and version_key(app.version) < version_key(recent["shell"]):
        app = None
    return shell, app
