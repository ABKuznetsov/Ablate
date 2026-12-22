"""Per-user data packs layered over a read-only checkout or an installed Ablate."""
from functools import lru_cache
import re

from . import components, plugin_repositories as repos, qt_plugin, sci_package, sci_store
from .core_loader import Pin, read_pins, version_key
from launcher.fast_start import sci_root


def scientific_store():
    return sci_store.Store(sci_root() / "apps/ablate/Plugins", bundled_root=components.ROOT)


@lru_cache(maxsize=1)
def _source_index(root):
    path = root / "desktop_plugins/catalog.json"
    if not path.is_file():
        return {}
    return {asset.component: asset
            for asset, _ in repos.parse_catalog(path.read_bytes(), repos.OFFICIAL)
            if asset.component.startswith("plugin:") and asset.id in repos.BUILTINS and asset.id != qt_plugin.ID}


def _source():
    return {} if components.INSTALLED else _source_index(components.ROOT)


def _folder(key):
    components.module_name(key)
    if not key.startswith("plugin:"):
        raise ValueError("Выберите пакет данных Ablate.")
    root = repos.profile() / "desktop"
    folder = root / key[7:]
    if folder.resolve() != root.resolve() / key[7:]:
        raise ValueError("Проверьте папку плагина.")
    return folder


def _removal(identifier):
    root = repos.profile() / "removed-bundles"
    if identifier not in repos.BUILTINS - repos.RETIRED or root.is_symlink():
        raise ValueError("Выберите комплектный плагин.")
    return root / identifier


def removed_bundle(identifier):
    try:
        return identifier in repos.BUILTINS - repos.RETIRED and _removal(identifier).is_file()
    except (OSError, ValueError):
        return False


def removed_bundles():
    return sorted(identifier for identifier in repos.BUILTINS - repos.RETIRED if removed_bundle(identifier))


def hide_bundle(identifier):
    sci_store._write(_removal(identifier), b"removed\n")


def restore_bundle(identifier):
    _removal(identifier).unlink(missing_ok=True)


def plugins():
    keys = set(components.plugins()) if components.INSTALLED else set(_source())
    for path in (repos.profile() / "desktop").glob("*/active.txt"):
        if not path.parent.is_symlink() and sci_package.valid_id(path.parent.name):
            keys.add("plugin:" + path.parent.name)
    keys.difference_update("plugin:" + name for name in repos.RETIRED)
    keys.discard(qt_plugin.KEY)  # Earlier versions had a passive shell-qt wheel.
    if qt_plugin.present():
        keys.add(qt_plugin.KEY)
    return sorted(key for key in keys if not removed_bundle(key[7:]))


def verified_path(key, pin):
    if key == qt_plugin.KEY:
        return qt_plugin.verified_path(pin)
    filename = components.filename(key, pin.version)
    path = _folder(key) / pin.sha256 / filename
    asset = _source().get(key)
    if asset and pin == Pin(asset.version, asset.sha256):
        base = components.ROOT / "desktop_plugins" / key[7:]
        if not asset.recipe_size:
            path = base / filename
        else:
            try:
                return components.verify(key, pin, path)
            except (ValueError, OSError):
                pass  # The checkout can reconstruct a damaged cache from the pinned JSON.
            with (base / "plugin.json").open("rb") as stream:
                blob = repos.package_bytes(asset, stream.read(asset.recipe_size + 1))
            sci_store._write(path, blob)
    elif not path.exists() and components.INSTALLED:
        return components.verified_path(key, pin)
    return components.verify(key, pin, path)


def _base(key):
    if components.INSTALLED and (components.folder(key) / "bundled.txt").is_file():
        return components.state(key)
    asset = _source().get(key)
    if asset:
        pin = Pin(asset.version, asset.sha256)
        verified_path(key, pin)
        return components.State(pin, pin)
    return None


def state(key):
    if key == qt_plugin.KEY:
        return qt_plugin.state()
    active = _folder(key) / "active.txt"
    base = _base(key)
    if not active.exists():
        if base:
            return base
        raise ValueError("Плагин не установлен.")
    try:
        # Store a first-install pin as well as the current and last good revisions.
        current, first, *prior = read_pins(active, 3)
        floor = base.selected if base else first
        if base and version_key(current.version) <= version_key(floor.version):
            return base
        if version_key(current.version) < version_key(floor.version):
            raise ValueError("Обновление старее исходной версии.")
        verified_path(key, current)
        previous = prior[0] if prior else floor
        if previous == current or version_key(previous.version) < version_key(floor.version):
            previous = None
        if previous:
            try:
                verified_path(key, previous)
            except (OSError, ValueError):
                previous = None
        return components.State(current, floor, previous)
    except (OSError, ValueError) as exc:
        if base is None:
            raise
        return components.State(base.selected, base.selected, warning=str(exc))


def change(key, action, source=None, digest=None):
    """Publish one atomic user pin. The native helper still owns old machine-wide revisions."""
    if key == qt_plugin.KEY:
        return qt_plugin.revert(action)
    folder = _folder(key)
    if action == "install" and key[7:] in repos.RETIRED:
        raise ValueError("Сводка серии доступна в меню «Вид» Ablate.")
    active = folder / "active.txt"
    if action == "remove":
        if key[7:] in repos.BUILTINS:
            raise ValueError("Комплектный плагин можно отключить в Центре плагинов.")
        if components.INSTALLED and (components.folder(key) / "bundled.txt").is_file():
            components.change(key, "remove")
        active.unlink(missing_ok=True)
        # Only the verified package layout belongs to us. Leave unrelated files intact.
        for path in folder.glob("*/*.whl"):
            if (not re.fullmatch("[a-f0-9]{64}", path.parent.name)
                    or path.parent.resolve() != folder.resolve() / path.parent.name):
                continue
            try:
                if components.plugin_key(path) == key:
                    path.unlink(missing_ok=True)
                    path.parent.rmdir()
            except (OSError, ValueError):
                continue
        return
    base = _base(key)
    current = state(key) if base or active.is_file() else None
    if action == "install":
        target = components.inspect(key, source, digest)
        if current and version_key(target.version) <= version_key(current.selected.version):
            raise ValueError("Для обновления выберите более новую версию.")
        if key[7:] in scientific_store().ids() or key[7:] == sci_store._OVERLAP:
            raise ValueError("Этот идентификатор уже занят научным методом.")
        blob = components._verified_bytes(key, target, source)
        path = folder / target.sha256 / source.name
        sci_store._write(path, blob)
    elif current and action in ("rollback", "reset"):
        target = current.previous if action == "rollback" else current.bundled
        if not target:
            raise ValueError("Предыдущая версия отсутствует.")
        if base and not active.is_file() and components.INSTALLED:
            # Existing machine-wide revisions are still managed by the original helper.
            return components.change(key, action)
    else:
        raise ValueError("Неизвестная операция с пакетом данных.")
    path = verified_path(key, target)
    components.inspect(key, path, target.sha256)
    if current != (state(key) if base or active.is_file() else None):
        raise ValueError("Состав плагинов изменился. Повторите проверку.")
    if base and target == base.selected:
        active.unlink(missing_ok=True)
    else:
        first = base.selected if base else current.bundled if current else target
        pins = [target, first]
        if current and action != "reset":
            pins.append(current.selected)
        sci_store._write(active, "".join(f"{p.version} {p.sha256}\n" for p in pins).encode("ascii"))
    if state(key).selected != target:
        raise ValueError("Не удалось подтвердить смену версии плагина.")
