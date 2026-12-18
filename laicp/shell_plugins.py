"""Resolve data-only desktop packs without importing any graphics toolkit."""
import configparser
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from launcher.fast_start import sci_root

_DEFAULT = "tk"
_BUILTIN = dict(id="tk", title="Ablate · Tk", version="1", backend="tk", layout="left",
                description="Ablate", start="signal", log_y=True, accent="#7134A5")
_UNAVAILABLE = "Оболочка недоступна. Проверьте плагин и его разрешения."


def _profile():
    override = os.environ.get("ABLATE_LOCAL_DATA_DIR")
    return Path(override).expanduser() if override else sci_root() / "apps" / "ablate"


def preference():
    """Only store a plugin ID. Paths, import names and commands are never configurable."""
    try:
        key = json.loads((_profile() / "shell.json").read_text(encoding="utf-8"))["id"]
        return key if isinstance(key, str) and key else _DEFAULT
    except (OSError, KeyError, TypeError, ValueError):
        return _DEFAULT


def _spec(manager, key):
    from importlib.util import find_spec
    recipe = manager.host.details.get(key, {})
    if ("shell" not in recipe or key in manager.errors
            or not manager.center.allowed(key, "ui.shell")):
        return None
    if recipe["shell"]["backend"] == "qt":
        if key != "shell-qt":
            return None
    elif not find_spec("tkinter") or not find_spec("_tkinter"):
        return None
    pin = manager.host.verify(key)
    return dict(id=key, version=pin.version, title=recipe["title"],
                description=recipe["description"], **recipe["shell"])


def choices():
    from . import extensions
    options = [(_DEFAULT, _BUILTIN["title"])]
    manager = extensions.controller()
    for key in manager.center.inventory():
        try:
            spec = _spec(manager, key)
            if spec:
                title = spec["title"] if key == "shell-qt" else spec["title"] + " · " + key
                options.append((key, title))
        except (OSError, ValueError, KeyError, ImportError):
            continue
    return options


def selected():
    key = preference()
    return key if key == _DEFAULT or key in dict(choices()) else _DEFAULT


def select(identifier):
    if identifier != _DEFAULT and identifier not in dict(choices()):
        raise ValueError(_UNAVAILABLE)
    folder = _profile()
    folder.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=folder, delete=False, mode="w", encoding="utf-8") as file:
        path = Path(file.name)
        try:
            json.dump({"id": identifier}, file)
            file.close()
            os.replace(path, folder / "shell.json")
        finally:
            file.close()
            path.unlink(missing_ok=True)


def configure_desktop(qt):
    """Installer only, in the original user's Sci. No download on normal startup."""
    try:
        if not qt:
            select("tk")
            return 0
        from launcher import sci
        from . import extensions
        key = "shell-qt"
        manager = extensions.controller()
        manager.host.verify(key)
        if manager.host.details[key].get("shell", {}).get("backend") != "qt":
            raise ValueError(_UNAVAILABLE)
        sci.install_qt()
        manager.configure(key, True, ["ui.shell"], manager.center.policy(key)["settings"])
        select(key)
        return 0
    except Exception:
        import sys
        import traceback
        if sys.stderr:
            traceback.print_exc()
        if qt:
            try:
                select("tk")
                return 81
            except OSError:
                pass
        return 82


def _language(manager):
    config = configparser.ConfigParser(interpolation=None)
    try:
        config.read(_profile() / "appearance.ini", encoding="utf-8-sig")
        if config.get("appearance", "language", fallback="ru") != "ru":
            return "en"
    except (configparser.Error, OSError, UnicodeError):
        pass
    for key in manager.center.inventory():
        if (manager.host.details.get(key, {}).get("language") == "ru"
                and manager.center.allowed(key, "ui.language")):
            return "ru"
    return "en"


def launch(paths, *, builtin=False, fallback=False):
    """Only an enabled and verified Qt pack can route a normal launch to Qt."""
    from . import extensions
    key = _DEFAULT if builtin else preference()
    spec = dict(_BUILTIN)
    try:
        manager = extensions.controller()
        if key != _DEFAULT:
            spec = _spec(manager, key)
            if not spec:
                raise ValueError(_UNAVAILABLE)
            if spec["backend"] == "qt":
                return None
        lang = _language(manager)
    except (OSError, KeyError, ValueError):
        if not builtin:
            raise
        lang = "en"
    if fallback:
        spec["fallback"] = True
    from .tk_shell import run
    return run(spec, paths, reset=lambda: select(_DEFAULT), lang=lang)
