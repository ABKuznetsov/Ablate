"""Host side of the official Qt desktop. Reading its inventory never imports Qt."""
import ast
from functools import lru_cache
from hashlib import sha256
from importlib import import_module
from importlib.machinery import ModuleSpec
from io import BytesIO
import re
import sys
from types import ModuleType
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED
import zlib

from . import components, plugin_repositories as repos, sci_package, sci_store
from .core_loader import Pin, version_key

ID = "shell-qt"
KEY = "plugin:" + ID
MAX_ARCHIVE = 16 * 1024**2
_REQUIRED = {"plugin.json", "update.json", "apps/__init__.py", "apps/desktop.py",
             "ui/__init__.py", "ui/window.py", "ui/plugin_dialog.py", "ui/rendering/renderer.py"}
_MODULE = re.compile(r"(?:apps|ui|ui/rendering)/(?:__init__|[a-z][a-z0-9_]*)\.py")
DESCRIPTION = "Полный интерфейс Ablate на Qt для обработки и сравнения измерений."


def host_version():
    # A compatible Shell update keeps the desktop contract of its installed launcher.
    return components.APP.get("qt_plugin_host", components.APP["version"])


def compatible(asset):
    return (isinstance(asset, repos.Release) and asset.component == KEY and asset.id == ID
            and asset.source == repos.OFFICIAL and asset.name == "plugin.zip"
            and asset.min_shell == host_version())


def approval_history(info, version):
    pins = info.get("approval_history", {})
    if (type(pins) is not dict or any(type(old) is not str or not sci_package.VERSION.fullmatch(old)
                                     or version_key(old) >= version_key(version)
                                     or type(digest) is not str or re.fullmatch(r"[0-9a-f]{64}", digest) is None
                                     for old, digest in pins.items())):
        raise ValueError("Повреждена история выпусков Qt.")
    return pins


def _metadata(manifest, info, version, host):
    if (manifest != {"id": ID, "slot": "ui.shell", "api": 1, "entry": "apps.desktop", "host": host}
            or type(manifest.get("api")) is not int or not isinstance(info, dict)
            or info.get("id") != ID or info.get("version") != version
            or info.get("catalog") != repos.OFFICIAL or info.get("host") != host
            or not isinstance(version, str) or not sci_package.VERSION.fullmatch(version)):
        raise ValueError("Проверьте версию, источник и совместимость интерфейса Qt с Ablate.")
    approval_history(info, version)


def validate(blob, version, host):
    """Validate a bounded archive, including Python syntax, without running its modules."""
    if not 0 < len(blob) <= MAX_ARCHIVE:
        raise ValueError("Недопустимый размер пакета Qt.")
    try:
        with ZipFile(BytesIO(blob)) as archive:
            entries = archive.infolist()
            names = {item.filename for item in entries}
            if (not _REQUIRED <= names or len(names) != len(entries) or len(entries) > 512
                    or sum(item.file_size for item in entries) > 32 * 1024**2):
                raise ValueError("Неполный или слишком большой пакет Qt.")
            for item in entries:
                name = item.filename
                if (item.orig_filename != name or item.flag_bits & 1 or item.file_size > 2 * 1024**2
                        or item.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                        or (item.external_attr >> 16) & 0o170000 not in (0, 0o100000)
                        or not (_MODULE.fullmatch(name) or name in ("plugin.json", "update.json"))):
                    raise ValueError("Недопустимый файл в пакете Qt.")
            _metadata(sci_package.decode(archive.read("plugin.json")),
                      sci_package.decode(archive.read("update.json")), version, host)
            for name in names:
                if name.endswith(".py"):
                    source = archive.read(name)
                    compile(source, name, "exec", dont_inherit=True)
                    if name == "apps/desktop.py" and not any(
                            isinstance(node, ast.FunctionDef) and node.name == "launch"
                            for node in ast.parse(source, name).body):
                        raise ValueError("В пакете Qt отсутствует функция запуска.")
    except (BadZipFile, SyntaxError, UnicodeError, EOFError, zlib.error, NotImplementedError) as exc:
        raise ValueError("Повреждён архив интерфейса Qt.") from exc


def _folder():
    return repos.profile() / "desktop" / host_version() / "qt"


def _bundle():
    return components.ROOT / "desktop_plugins/qt"


@lru_cache(maxsize=4)
def _bundled(root, host):
    catalog = root / "desktop_plugins/catalog.json"
    if not catalog.is_file():
        return None
    for asset, _ in repos.parse_catalog(catalog.read_bytes(), repos.OFFICIAL, include_bundled_qt=True):
        if asset.id == ID and asset.name == "plugin.zip" and asset.min_shell == host:
            return Pin(asset.version, asset.sha256)
    return None


def bundled_pin():
    folder = _bundle()
    if not (folder / "plugin.zip").is_file():
        return None
    return _bundled(components.ROOT, host_version())


def bundled_approval_history(pin):
    """Trust history only from the verified archive supplied with Ablate."""
    if pin != bundled_pin():
        return {}
    try:
        with ZipFile(BytesIO(_read(_bundle() / "plugin.zip", pin))) as archive:
            info = sci_package.decode(archive.read("update.json"))
    except (BadZipFile, KeyError) as exc:
        raise ValueError("Повреждена история выпусков Qt.") from exc
    return approval_history(info, pin.version)


def verified_path(pin):
    return _verified_archive(pin)[0]


def _verified_archive(pin):
    if pin is None:
        raise ValueError("Интерфейс Qt не установлен.")
    base = pin == bundled_pin()
    directory = _bundle() if base else _folder() / pin.sha256
    path = directory / "plugin.zip"
    if directory.resolve() != directory.parent.resolve() / directory.name or path.is_symlink():
        raise ValueError("Проверьте папку интерфейса Qt.")
    return path, _read(path, pin)


def _read(path, pin):
    with path.open("rb") as stream:
        data = stream.read(MAX_ARCHIVE + 1)
    if len(data) > MAX_ARCHIVE or sha256(data).hexdigest() != pin.sha256:
        raise ValueError("Контрольная сумма интерфейса Qt не совпадает с каталогом.")
    return data


def present():
    return bundled_pin() is not None or (_folder() / "active.json").is_file()


def _pin(data):
    if not isinstance(data, dict) or not all(isinstance(data.get(k), str) for k in ("version", "sha256")):
        raise ValueError("Повреждена запись версии Qt.")
    return Pin(data["version"], data["sha256"])


def state():
    base = bundled_pin()
    index = _folder() / "active.json"
    warning = ""
    if index.is_file():
        try:
            if index.is_symlink() or index.stat().st_size > 2048:
                raise ValueError("Проверьте файл версии Qt.")
            data = sci_package.decode(index.read_bytes())
            if not isinstance(data, dict) or data.get("host") != host_version():
                raise ValueError("Плагин Qt предназначен для другой версии Ablate.")
            current = _pin(data.get("current"))
            first = base or _pin(data.get("first"))
            if (version_key(current.version) < version_key(first.version)
                    or (current.version == first.version and current != first)):
                raise ValueError("Обновление Qt старее комплектной версии.")
            verified_path(current)
            previous = _pin(data["previous"]) if data.get("previous") else first
            if previous == current or version_key(previous.version) < version_key(first.version):
                previous = None
            if previous:
                try:
                    verified_path(previous)
                except (OSError, ValueError):
                    previous = None
            return components.State(current, first, previous)
        except (OSError, ValueError) as exc:
            if base is None:
                raise
            warning = str(exc)
    verified_path(base)
    return components.State(base, base, warning=warning)


def _select(target, first, previous):
    verified_path(target)
    index = _folder() / "active.json"
    if target == bundled_pin():
        index.unlink(missing_ok=True)
        return
    doc = dict(host=host_version(), current=vars(target), first=vars(first),
               previous=vars(previous) if previous else None)
    sci_store._write(index, sci_package.encode(doc))


def activate(asset, path):
    """Only the official release flow may select new executable desktop code."""
    repos.validate(asset)
    if not compatible(asset):
        raise ValueError("Выберите официальный пакет Qt для текущей версии Ablate.")
    current = state() if present() else None
    if current and version_key(asset.version) <= version_key(current.selected.version):
        raise ValueError("Эта версия Qt уже установлена или устарела.")
    target = Pin(asset.version, asset.sha256)
    data = _read(path, target)
    if len(data) != asset.size_bytes:
        raise ValueError("Неверный размер пакета Qt.")
    validate(data, target.version, host_version())
    destination = _folder() / target.sha256 / "plugin.zip"
    if destination.parent.resolve() != _folder().resolve() / target.sha256:
        raise ValueError("Проверьте папку обновления Qt.")
    sci_store._write(destination, data)
    if current != (state() if present() else None):
        raise ValueError("Состав плагинов изменился. Повторите проверку.")
    _select(target, current.bundled if current else target, current.selected if current else None)


def revert(action):
    if action not in ("rollback", "reset"):
        raise ValueError("Обновляйте интерфейс Qt через официальный каталог. Для отключения выберите Tk.")
    current = state()
    target = current.previous if action == "rollback" else current.bundled
    if not target:
        raise ValueError("Предыдущая версия Qt отсутствует.")
    _select(target, current.bundled, current.selected if action == "rollback" else None)


def entry_point(pin):
    """Mount a single immutable revision under its own package, never on sys.path."""
    path, data = _verified_archive(pin)
    namespace = "_ablate_qt_" + pin.sha256
    if namespace not in sys.modules:
        # Developers run the editable sources. Installations and updates use zipimport.
        location = path
        if not components.INSTALLED and pin == bundled_pin() and (_bundle() / "apps/desktop.py").is_file():
            location = _bundle()
            _metadata(sci_package.decode((location / "plugin.json").read_bytes()),
                      sci_package.decode((location / "update.json").read_bytes()), pin.version, host_version())
        else:
            validate(data, pin.version, host_version())
        package = ModuleType(namespace)
        package.__package__ = namespace
        package.__path__ = [str(location)]
        package.__spec__ = ModuleSpec(namespace, loader=None, is_package=True)
        package.__spec__.submodule_search_locations = package.__path__
        sys.modules[namespace] = package
    return import_module(namespace + ".apps.desktop")


def launch(paths, pin, check_qt=None):
    if check_qt:
        check_qt()
    return entry_point(pin).launch(paths)
