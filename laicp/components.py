"""Versioned application and optional extensions. No Qt or Core SDK imports."""
from dataclasses import dataclass
import csv
from email.parser import BytesParser
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import sys
import tempfile
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED
import zlib

from .core_loader import Pin, ROOT, VENDOR, read_pins, select, version_key
from .wheel_record import verify_record as _verify_record

PLUGIN_ID = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
INSTALLED = (ROOT / "launcher/programdata.flag").is_file()
APP = json.loads((ROOT / "app.json").read_text(encoding="utf-8-sig"))
RUNNING = {}
WARNINGS = {}
MAX_BYTES = 8 * 1024**2

# These are the only data files accepted in a Shell wheel. Older wheels
# without fonts remain readable. Require every licence when assets are present.
SHELL_FONTS = ("Carlito-Regular.ttf", "Carlito-Bold.ttf",
               "LiberationSerif-Regular.ttf", "LiberationSerif-Bold.ttf",
               "DejaVuSans.ttf", "DejaVuSans-Bold.ttf")
SHELL_FONT_ASSETS = frozenset("laicp/fonts/" + name for name in
                              (*SHELL_FONTS, "LICENSE_DEJAVU", "OFL-Carlito.txt", "OFL-LiberationSerif.txt"))


def module_name(key):
    if key == "shell":
        return "ablate_shell"
    name = key.removeprefix("plugin:")
    if (name == key or not 1 <= len(name) <= 48 or not PLUGIN_ID.fullmatch(name)
            or re.fullmatch("con|prn|aux|nul|com[1-9]|lpt[1-9]", name)):
        raise ValueError("Недопустимый идентификатор плагина Ablate.")
    return "ablate_plugin_" + name.replace("-", "_")


def folder(key):
    module_name(key)
    return ROOT / "Shell" if key == "shell" else ROOT / "Plugins" / key[7:]


def plugins():
    directory = ROOT / "Plugins"
    if not directory.is_dir():
        return []
    result = []
    for sub in sorted(directory.iterdir()):
        if not sub.is_symlink() and (sub / "bundled.txt").is_file():
            try:
                module_name("plugin:" + sub.name)
            except ValueError:
                continue
            result.append("plugin:" + sub.name)
    return result


def plugin_key(path):
    match = re.fullmatch(r"ablate_plugin_([a-z0-9_]+)-[0-9.]+-py3-none-any\.whl", path.name)
    if not match:
        raise ValueError("Выберите пакет расширения Ablate.")
    key = "plugin:" + match[1].replace("_", "-")
    module_name(key)
    return key


def filename(key, version):
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}", version):
        raise ValueError("Нужна стабильная версия компонента.")
    return f"{module_name(key)}-{version}-py3-none-any.whl"


def _verified_bytes(key, pin, path):
    if path.name != filename(key, pin.version) or path.is_symlink() or not path.is_file():
        raise ValueError(f"Файл {path.name} повреждён или не соответствует выбранной версии.")
    with path.open("rb") as stream:
        body = stream.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES or sha256(body).hexdigest() != pin.sha256:
        raise ValueError(f"Файл {path.name} повреждён или не соответствует выбранной версии.")
    return body


def verify(key, pin, path):
    _verified_bytes(key, pin, path)
    return path


def metadata_for(key, path):
    base = path.name.removesuffix("-py3-none-any.whl")
    with ZipFile(path) as archive:
        return BytesParser().parsebytes(archive.read(base + ".dist-info/METADATA"), headersonly=True)


def _dependencies(key, metadata):
    required = {}
    for spec in metadata.get_all("X-Ablate-Requires-Plugin", []):
        if not isinstance(spec, str):
            raise ValueError("Некорректная зависимость расширения.")
        dep, _, version = spec.partition(">=")
        filename("plugin:" + dep, version)
        if dep in required or key == "plugin:" + dep:
            raise ValueError("Повторная или циклическая зависимость расширения.")
        required[dep] = version
    return required


def dependencies(key, path, digest=None):
    if digest is not None:
        return _inspect(key, path, digest)[2]
    return _dependencies(key, metadata_for(key, path))


def _inspect(key, path, digest):
    """Parse only the bytes whose SHA-256 matched the expected pin."""
    name = module_name(key)
    version = path.name.removeprefix(name + "-").removesuffix("-py3-none-any.whl")
    pin = Pin(version, digest)
    body = _verified_bytes(key, pin, path)
    info = f"{name}-{version}.dist-info/"
    validated, required_plugins = None, {}
    required = ({"app.py", "laicp/shell.py",
                 "laicp/public.py", "laicp/session.py", "laicp/series.py", "laicp/adapter.py",
                 "laicp/plugin_api.py", "laicp/recipes.py"} if key == "shell" else {name + ".json"})
    try:
        with ZipFile(BytesIO(body)) as archive:
            members = {e.filename: e for e in archive.infolist()}
            if (len(members) != len(archive.infolist()) or len(members) > 1024 or
                    any(e.orig_filename != e.filename or e.flag_bits & 1
                        or e.compress_type not in (ZIP_STORED, ZIP_DEFLATED) for e in members.values()) or
                    sum(e.file_size for e in members.values()) > 32 * 1024**2 or not required <= members.keys()):
                raise ValueError("Неполный или слишком большой пакет.")
            if key == "shell":
                fonts = members.keys() & SHELL_FONT_ASSETS
                if fonts and fonts != SHELL_FONT_ASSETS:
                    raise ValueError("Неполный комплект шрифтов или лицензий оболочки.")
                # Older published shells still include their Qt UI. A split shell
                # carries only the desktop loader and the shared application modules.
                split = {"laicp/qt_plugin.py", "laicp/plugin_host/__init__.py", "laicp/plugin_host/controller.py",
                         "laicp/display/__init__.py", "laicp/display/series.py", "laicp/display/axis.py",
                         "laicp/display/web/svg.py", "laicp/display/web/view.py", "laicp/workload.py"}
                legacy = {"laicp/window.py", "laicp/update_dialog.py"}
                if not (split <= members.keys() or legacy <= members.keys()):
                    raise ValueError("Не хватает модулей оболочки Ablate.")
            for entry in members:
                if key == "shell" and entry in SHELL_FONT_ASSETS:
                    if not 0 < members[entry].file_size <= 2 * 1024**2:
                        raise ValueError("Недопустимый размер файла шрифтов оболочки.")
                    if entry.endswith(".ttf"):
                        with archive.open(entry) as stream:
                            if stream.read(4) != b"\x00\x01\x00\x00":
                                raise ValueError("Повреждён шрифт TrueType.")
                    continue
                if entry in (info + "METADATA", info + "WHEEL", info + "RECORD"):
                    continue
                if key != "shell" and entry == name + ".json":
                    continue
                if key == "shell" and (entry == "app.py" or re.fullmatch(
                        r"laicp/(?:display(?:/web)?|plugin_host)/(?:__init__|[a-z][a-z0-9_]*)\.py", entry)):
                    continue
                if (key != "shell" or not re.fullmatch(r"laicp/[a-z][a-z0-9_]*\.py", entry)
                        or entry[6:-3] in {"core_loader", "core_manager", "core_updates", "core_probe",
                                          "components", "component_updates"}):
                    raise ValueError(f"Недопустимый модуль {entry}.")
            if key != "shell":
                # The interpreter lives in the mounted Shell. Importing it when
                # components itself loads would precede the Shell bootstrap.
                from . import recipes
                limit = getattr(recipes, "MAX_LANGUAGE_BYTES", recipes.MAX_RECIPE_BYTES)
                if members[name + ".json"].file_size > limit:
                    raise ValueError(f"Файл JSON превышает допустимый размер {limit // 1024} КиБ.")
                validated = recipes.parse(archive.read(name + ".json"))
                if "shell" in validated and hasattr(recipes, "validate_shell_id"):
                    recipes.validate_shell_id(key[7:], validated)
            _verify_record(archive, members, info + "RECORD")
            wheel = BytesParser().parsebytes(archive.read(info + "WHEEL"), headersonly=True)
            if (wheel.get_all("Wheel-Version") != ["1.0"] or wheel.get_all("Root-Is-Purelib") != ["true"]
                    or wheel.get_all("Tag") != ["py3-none-any"]):
                raise ValueError("Нужен пакет Python py3-none-any.")
            metadata = BytesParser().parsebytes(archive.read(info + "METADATA"), headersonly=True)
            # Version 1 data packs contain only validated JSON. Older packs used
            # the Python tag of their builder, including packs shipped with 0.7.5.
            supported = [">=3.11,<3.16"]
            if key != "shell" or sys.version_info[:2] == (3, 15):
                supported.append(">=3.15,<3.16")
            if metadata.get_all("Requires-Python") not in ([item] for item in supported):
                raise ValueError("Компонент несовместим с версией Python.")
            expected = {"Name": name.replace("_", "-"), "Version": version, "X-Ablate-API": "1"}
            if key == "shell":
                expected["X-Ablate-Qt"] = APP["qt"]
                expected["X-Scientific-Core-API"] = "1"
            else:
                expected["X-Ablate-Plugin-API"] = "1"
                expected["X-Ablate-Operation"] = ("shell" if "shell" in validated else
                                                  "layout" if "layout" in validated else
                                                  "guide" if "guide" in validated else
                                                  "periodic" if "periodic" in validated else
                                                  "language" if "language" in validated else ",".join(validated["methods"]))
                required_plugins = _dependencies(key, metadata)
            if (metadata.defects or wheel.defects or any(metadata.get_all(k) != [v] for k, v in expected.items())
                    or "Requires-Dist" in metadata):
                raise ValueError("Компонент несовместим с версией SDK, Python или Qt.")
    except (KeyError, BadZipFile, UnicodeError, csv.Error, EOFError, zlib.error, NotImplementedError) as exc:
        raise ValueError("Повреждён пакет компонента.") from exc
    return pin, validated, required_plugins


def inspect(key, path, digest):
    """Check all package members without importing any wheel content."""
    return _inspect(key, path, digest)[0]


def recipe(key, path, digest) -> dict:
    """Return a verified numeric recipe or passive data pack."""
    if key == "shell":
        raise ValueError("Выберите пакет плагина.")
    return dict(_inspect(key, path, digest)[1])


@dataclass(frozen=True)
class State:
    selected: Pin
    bundled: Pin
    previous: Pin | None = None
    warning: str = ""


def verified_path(key, pin):
    return verify(key, pin, folder(key) / filename(key, pin.version))


def state(key):
    base = folder(key)
    bundled, = read_pins(base / "bundled.txt")
    active = base / "active.txt"
    warning = ""
    if active.exists():
        try:
            current, *rest = read_pins(active, 2)
            if version_key(current.version) < version_key(bundled.version):
                raise ValueError("Обновление старее комплектной версии.")
            verified_path(key, current)
            previous = rest[0] if rest else bundled
            if previous == current or version_key(previous.version) < version_key(bundled.version):
                previous = None
            if previous:
                try:
                    verified_path(key, previous)
                except (ValueError, OSError):
                    previous = None
            return State(current, bundled, previous)
        except (ValueError, OSError) as exc:
            warning = f"{exc} Выбрана комплектная версия."
    verified_path(key, bundled)
    return State(bundled, bundled, warning=warning)


def mount(key, override=None):
    """Mount built-in logic without importing Qt or exposing plugins on sys.path."""
    if key != "shell":
        raise ValueError("Сторонние модули загружаются только через API плагинов Ablate.")
    if not INSTALLED:
        RUNNING[key] = APP["version"]
        return
    if key in RUNNING and override is None:
        return
    if override is None:
        selection = state(key)
        pin = selection.selected
        path = verified_path(key, pin)
        if selection.warning:
            WARNINGS[key] = selection.warning
    else:
        path, pin = override
        verify(key, pin, path)
    package = sys.modules[__package__]
    if key in RUNNING:
        # A preflight must not fill gaps in the new Shell from the old wheel.
        old = str(folder(key) / filename(key, RUNNING[key]))
        if old in sys.path:
            sys.path.remove(old)
        if str(Path(old) / "laicp") in package.__path__:
            package.__path__.remove(str(Path(old) / "laicp"))
    package.__path__.insert(0, str(path / "laicp"))
    sys.path.insert(0, str(path))
    RUNNING[key] = pin.version


def change(key, action, source=None, digest=None):
    """Only the native helper may change the installation in Program Files."""
    if not INSTALLED:
        raise ValueError("Для смены версии требуется установленная копия Ablate.")
    from .core_manager import _request, probe
    def snapshot():
        if key != "shell" and not (folder(key) / "bundled.txt").exists():
            return None
        return state(key)
    current = snapshot()
    if action == "remove" and current and key.startswith("plugin:"):
        _request("remove-component", key)
        if (folder(key) / "bundled.txt").exists():
            raise ValueError("Не удалось подтвердить удаление расширения.")
        return
    with tempfile.TemporaryDirectory(prefix="AblateLayer-") as tmp:
        if action == "install":
            target = inspect(key, source, digest)
            if current and version_key(target.version) <= version_key(current.selected.version):
                raise ValueError("Для обновления выберите более новую версию.")
            candidate = Path(tmp) / source.name
            candidate.write_bytes(source.read_bytes())
            verify(key, target, candidate)
            arguments = ("set-component", key, target.version, target.sha256, str(candidate))
        elif current and action in ("rollback", "reset"):
            target = current.previous if action == "rollback" else current.bundled
            if not target:
                raise ValueError("Предыдущая версия отсутствует.")
            candidate = verified_path(key, target)
            inspect(key, candidate, target.sha256)
            arguments = ("revert-component" if action == "rollback" else "reset-component", key)
        else:
            raise ValueError("Неизвестная операция с компонентом.")
        core = select(VENDOR).selected
        if key == "shell":
            probe(core, core.verify(VENDOR), layer=(key, candidate, target.sha256))
        if current != snapshot() or core != select(VENDOR).selected:
            raise ValueError("Состав приложения изменился. Повторите проверку.")
        _request(*arguments)
    changed = state(key)
    if changed.selected != target or changed.warning:
        raise ValueError("Не удалось подтвердить смену версии компонента.")
