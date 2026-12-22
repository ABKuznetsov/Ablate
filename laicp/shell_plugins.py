"""Select an interpreter and approved layouts before importing a graphics toolkit."""
import configparser
from dataclasses import dataclass
from typing import Callable
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from launcher.fast_start import sci_root

_DEFAULT = "tk"
_BUILTIN = dict(id="tk", title="Ablate · Tk", version="1", backend="tk", layout="left",
                description="Ablate", start="signal", log_y=None, accent="#7134A5")
_UNAVAILABLE = "Оболочка недоступна. Проверьте плагин и его разрешения."


def _tk_start(spec, paths, lang, check_qt=None):
    from .tk_shell import run
    return run(spec, paths, reset=lambda: select(_DEFAULT), lang=lang)


def _qt_start(spec, paths, lang, check_qt=None):
    from . import qt_plugin
    return qt_plugin.launch(paths, spec["pin"], check_qt)


def _qt_install():
    from launcher import sci
    return sci.install_qt()


def _interpreter(identifier):
    """Only a separately installed distribution may supply executable Python."""
    from importlib.metadata import entry_points
    found = list(entry_points(group="ablate.desktop.v1", name=identifier))
    return found[0] if len(found) == 1 else None


def _plugin_start(spec, paths, lang, check_qt=None):
    from .desktop_api import Desktop
    from . import language
    entry = _interpreter(spec["id"])
    if entry is None:
        raise ValueError(_UNAVAILABLE)
    language.activate(lang)
    return entry.load()(Desktop(paths, lang))


@dataclass(frozen=True)
class DesktopAdapter:
    launch: Callable
    prepare: Callable | None = None
    hint: tuple[str, str] | None = None


# Downloadable Python is restricted to Qt. Other interpreters are installed separately.
ADAPTERS = {
    "tk": DesktopAdapter(_tk_start),
    "plugin": DesktopAdapter(_plugin_start),
    "qt": DesktopAdapter(_qt_start, _qt_install,
                         ("Расширенные графики и таблицы. Недостающие библиотеки загрузятся с PyPI.",
                          "Advanced charts and tables. Missing libraries will download from PyPI.")),
}


def candidates(manager, ids):
    """Recognised shell packs including ones awaiting user authorization."""
    from .recipes import validate_shell_id
    result = {}
    inventory = manager.center.inventory()
    for key in sorted(ids):
        recipe = manager.host.details.get(key, {})
        if ("shell" not in recipe or recipe["shell"]["backend"] not in ADAPTERS
                or inventory.get(key, {}).get("features") != ["ui.shell"] or manager.center.issues(key)):
            continue
        validate_shell_id(key, recipe)
        if recipe["shell"]["backend"] == "plugin" and _interpreter(key) is None:
            continue
        result[key] = recipe
    return result


def enable(manager, key):
    recipe = candidates(manager, {key}).get(key)
    if recipe is None:
        raise ValueError(_UNAVAILABLE)
    manager.host.verify(key)
    prepare = ADAPTERS[recipe["shell"]["backend"]].prepare
    folder = prepare() if prepare else None
    manager.host.verify(key)
    manager.configure(key, True, ["ui.shell"], manager.center.policy(key)["settings"])
    return folder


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
    if key not in candidates(manager, {key}):
        return None
    if recipe["shell"]["backend"] == "tk" and (not find_spec("tkinter") or not find_spec("_tkinter")):
        return None
    pin = manager.host.verify(key)
    spec = dict(id=key, version=pin.version, title=recipe["title"],
                description=recipe["description"], **recipe["shell"])
    if spec["backend"] == "qt":
        spec["pin"] = pin
    return spec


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
    """Compatibility entry point for earlier installers."""
    try:
        if not qt:
            select("tk")
            return 0
        from . import extensions
        enable(extensions.controller(), "shell-qt")
        select("shell-qt")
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


def launch(paths, *, builtin=False, fallback=False, check_qt=None):
    """Apply approved descriptions before the selected interpreter builds its window."""
    from . import extensions, ui_schema
    key = _DEFAULT if builtin else preference()
    spec = dict(_BUILTIN)
    try:
        manager = extensions.controller()
        if key != _DEFAULT:
            spec = _spec(manager, key)
            if not spec:
                raise ValueError(_UNAVAILABLE)
        lang = _language(manager)
    except (OSError, KeyError, ValueError):
        if not builtin:
            raise
        lang = "en"
    if fallback:
        spec["fallback"] = True
    layouts = () if builtin else ui_schema.enabled_layouts(manager)
    with ui_schema.use_layouts(layouts):
        return ADAPTERS[spec["backend"]].launch(spec, paths, lang, check_qt)
