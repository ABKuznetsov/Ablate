"""Read the application release catalogue without activating plugins or touching policy."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
import hashlib
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.error import HTTPError

from . import component_updates as updates, components, plugin_repositories as repos, plugin_storage, qt_plugin, sci_package, sci_store
from .core_loader import version_key


@dataclass(frozen=True)
class _PluginAsset(updates.Asset):
    min_shell: str = ""
    signer_sha256: str = ""


@dataclass(frozen=True)
class Offer:
    asset: updates.Asset
    current: str
    title: str
    scientific: bool

    @property
    def repository(self):
        return repos.repository(getattr(self.asset, "source", ""))


def _check_scientific(asset):
    """Apply the host release policy to the separate signed-package namespace."""
    digest = r"[0-9a-f]{64}"
    if not (isinstance(asset, _PluginAsset) and sci_package.valid_id(asset.id)
            and asset.component == "scientific:" + asset.id
            and isinstance(asset.version, str) and sci_package.VERSION.fullmatch(asset.version)
            and asset.name == f"{asset.id}-{asset.version}.sciplugin"
            and isinstance(asset.url, str) and asset.url.startswith(updates._DOWNLOAD)
            and re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.+-]*/" + re.escape(asset.name),
                             asset.url[len(updates._DOWNLOAD):])
            and type(asset.size_bytes) is int and 0 < asset.size_bytes <= sci_package.MAX_PACKAGE
            and all(isinstance(s, str) and re.fullmatch(digest, s)
                    for s in (asset.sha256, asset.signer_sha256))):
        raise ValueError("Проверьте имя, адрес GitHub Releases, размер, SHA-256 и ключ автора плагина.")
    if asset.id == sci_store._OVERLAP:
        if asset.signer_sha256 != sci_store._OVERLAP_SIGNER:
            raise ValueError("Обновление подписано другим ключом.")
        if version_key(asset.version) < version_key("1.0.0"):
            raise ValueError("Обновление старее комплектной версии.")
        if asset.version == "1.0.0" and asset.sha256 != sci_store._OVERLAP_SHA256:
            raise ValueError("SHA-256 пакета изменился.")


def _offer(key, entry):
    if not isinstance(entry, dict):
        raise ValueError
    minimum = entry.get("min_shell", "")
    if "min_shell" in entry and not (isinstance(minimum, str) and sci_package.VERSION.fullmatch(minimum)):
        raise ValueError
    scientific = key.startswith("scientific:")
    if scientific:
        if any(type(entry.get(k)) is not int or entry[k] != 1 for k in ("host_api", "plugin_api")):
            raise ValueError
        summary = entry.get("summary", "")
        if isinstance(summary, list):
            summary = "\n".join(s for s in summary if isinstance(s, str))
        asset = _PluginAsset(key, key.removeprefix("scientific:"), entry.get("version"),
                             entry.get("name"), entry.get("url"), entry.get("sha256"),
                             entry.get("size_bytes"), summary if isinstance(summary, str) else "",
                             minimum, entry.get("signer_sha256"))
        _check_scientific(asset)
    else:
        asset = updates._layer_asset(key, entry)
        if minimum:
            asset = _PluginAsset(**vars(asset), min_shell=minimum)
    title = entry.get("title")
    if not sci_package.text(title, 120):
        title = asset.id
    return Offer(asset, "", title.strip(), scientific)


def _legacy(catalog):
    if not isinstance(catalog, dict) or catalog.get("app_id") != "ablate":
        raise ValueError("Манифест обновлений не относится к Ablate.")
    layers = updates._layers(catalog)
    offers = []
    for key in sorted(layers):
        if not key.startswith(("plugin:", "scientific:")):
            continue
        try:
            offers.append(_offer(key, layers[key]))
        except (ValueError, TypeError):
            continue
    # The plugin manager has one shared identifier space for both formats.
    counts = Counter(offer.asset.id for offer in offers)
    return tuple(offer for offer in offers if counts[offer.asset.id] == 1)


@dataclass(frozen=True)
class Scan:
    offers: tuple[Offer, ...]
    errors: tuple[str, ...]


def _fetch(source):
    try:
        rows = repos.fetch(source)
    except HTTPError as exc:
        exc.close()
        # Keep older official releases usable until the first desktop catalog is published.
        if source == repos.OFFICIAL and exc.code == 404:
            return _legacy(updates._manifest("layers.json"))
        raise
    return tuple(Offer(a, "", name, a.component.startswith("scientific:")) for a, name in rows)


def scan():
    """Fetch metadata only. Independent catalogs can fail without blocking the others."""
    sources = repos.sources()
    offers, errors = [], []
    with ThreadPoolExecutor(max_workers=len(sources), thread_name_prefix="AblateCatalog") as pool:
        jobs = {source: pool.submit(_fetch, source) for source in sources}
        for source, job in jobs.items():
            try:
                offers.extend(job.result())
            except Exception as exc:
                errors.append(f"{repos.repository(source)} · {str(exc)[:160]}")
    eligible = pending(offers)
    counts = Counter(o.asset.id for o in eligible)
    conflicts = sorted(key for key, count in counts.items() if count > 1)
    if conflicts:
        errors.append("Повторяющиеся идентификаторы · " + ", ".join(conflicts))
    return Scan(tuple(o for o in eligible if counts[o.asset.id] == 1), tuple(errors))


def discover(*, catalog=None) -> tuple[Offer, ...]:
    return scan().offers if catalog is None else pending(_legacy(catalog))


def _shell_version():
    running = components.RUNNING.get("shell")
    if running:
        return running
    if components.INSTALLED:
        return components.state("shell").selected.version
    return components.APP["version"]


def pending(offers) -> tuple[Offer, ...]:
    """Recheck disk pins, even for disabled plugins, without using the GUI's loaded versions."""
    store = plugin_storage.scientific_store()
    configured = {s.lower() for s in repos.sources()}
    wheels = {key.removeprefix("plugin:") for key in plugin_storage.plugins()}
    signed = set(store.ids())
    result = []
    shell = None
    for offer in offers:
        asset = offer.asset
        try:
            if plugin_storage.removed_bundle(asset.id):
                continue
            if not repos.allowed(asset, asset.id in wheels or asset.id in signed, configured):
                continue
            if asset.id == qt_plugin.ID and not qt_plugin.compatible(asset):
                continue
            minimum = getattr(asset, "min_shell", "")
            if minimum:
                if shell is None:
                    shell = version_key(_shell_version())
                if version_key(minimum) > shell:
                    continue
            current = ""
            if offer.scientific:
                if asset.id in wheels:
                    continue
                if asset.id in signed:
                    installed = store.current(asset.id)
                    if installed.fingerprint != asset.signer_sha256:
                        continue
                    current = installed.version
            else:
                if asset.id in signed or asset.id == sci_store._OVERLAP:
                    continue
                if asset.id in wheels:
                    current = plugin_storage.state(asset.component).selected.version
            if current and version_key(current) >= version_key(asset.version):
                continue
        except (ValueError, OSError):
            # A damaged local pin must never turn an installed plugin into a first install.
            continue
        result.append(replace(offer, current=current))
    return tuple(result)


def _signed_bytes(asset):
    with updates._open(asset.url, 30) as response:
        if response.status != 200 or not (response.geturl() == asset.url or updates._cdn(response.geturl())):
            raise ValueError("Сервер не вернул файл обновления с GitHub Releases.")
        blob = response.read(asset.size_bytes + 1)
    if len(blob) != asset.size_bytes or sci_package.digest(blob) != asset.sha256:
        raise ValueError("Размер или SHA-256 обновления не совпадает с манифестом.")
    return _check_bytes(asset, blob)


def _check_bytes(asset, blob):
    obj = sci_package.parse(blob)  # Bounded contract validation and Ed25519 verification, no execution.
    if (obj.manifest["id"], obj.version, obj.fingerprint) != (asset.id, asset.version, asset.signer_sha256):
        raise ValueError("Идентификатор, версия или ключ автора плагина не совпадает с каталогом.")
    return blob


def _publish(source, target, asset):
    # Rename on Windows, link on POSIX. Neither overwrites an unrelated file.
    try:
        if os.name == "nt":
            source.rename(target)
        else:
            os.link(source, target)
    except FileExistsError:
        if not target.is_symlink() and target.is_file() and target.stat().st_size == asset.size_bytes:
            with target.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() == asset.sha256:
                    return target
        raise ValueError("В папке уже есть другой файл с таким именем.") from None
    return target


def download(asset: updates.Asset, folder: Path) -> Path:
    """Stage a verified wheel or signed package. This neither installs it nor grants trust."""
    if not isinstance(asset, updates.Asset) or not isinstance(asset.component, str):
        raise ValueError("Неизвестный компонент обновления.")
    scientific = asset.component.startswith("scientific:")
    if isinstance(asset, repos.Release):
        repos.validate(asset)
    elif scientific:
        _check_scientific(asset)
    elif asset.component.startswith("plugin:"):
        updates._validate(asset)
    else:
        raise ValueError("Выберите пакет плагина.")
    offer = Offer(asset, "", asset.id, scientific)
    stale = "Версия плагина на диске изменилась или обновление несовместимо. Проверьте каталог ещё раз."
    if not pending((offer,)):
        raise ValueError(stale)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder) as temp:
        if isinstance(asset, repos.Release):
            path = Path(temp) / asset.name
            blob = repos.download(asset)
            if scientific:
                _check_bytes(asset, blob)
            path.write_bytes(blob)
            if asset.id == qt_plugin.ID:
                qt_plugin.validate(blob, asset.version, qt_plugin.host_version())
            elif not scientific:
                components.inspect(asset.component, path, asset.sha256)
        elif scientific:
            path = Path(temp) / asset.name
            path.write_bytes(_signed_bytes(asset))
        else:
            path = updates.download(asset, Path(temp))
            components.inspect(asset.component, path, asset.sha256)
        if not pending((offer,)):
            raise ValueError(stale)
        return _publish(path, folder / asset.name, asset)
