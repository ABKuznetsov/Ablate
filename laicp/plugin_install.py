"""Install a verified catalogue revision. Shared by the Tk and Qt adapters."""
from . import components, extensions, plugin_catalogue, plugin_repositories as repos, qt_plugin, sci_package


def scientific(path, expected=None):
    blob = sci_package.read(path)
    obj = sci_package.parse(blob)
    if expected and obj.sha256 != expected:
        raise ValueError("Контрольная сумма встроенного пакета «Наложения изотопов» не совпадает.")
    return obj, blob


def wheel(path, key=None, digest=None, *, shell_only=False):
    from hashlib import sha256
    if path.stat().st_size > components.MAX_BYTES:
        raise ValueError("Размер пакета превышает 8 МиБ.")
    key = key or components.plugin_key(path)
    if digest is None:
        digest = sha256(path.read_bytes()).hexdigest()
    pin = components.inspect(key, path, digest)
    if shell_only and "shell" not in components.recipe(key, path, digest):
        raise ValueError("Выберите пакет оболочки Ablate.")
    return key, digest, pin


def _install(offer, *, path=None, blob=None, signer=None):
    """Recheck pins after user interaction, including changes while the card was open."""
    manager = extensions.controller()
    if plugin_catalogue.pending((offer,)) != (offer,):
        raise ValueError("Состав плагинов изменился. Проверьте обновления ещё раз.")
    asset = offer.asset
    if isinstance(asset, repos.Release):
        repos.validate(asset)
    if asset.id == qt_plugin.ID:
        manager._replace(asset.id, asset.sha256, lambda: qt_plugin.activate(asset, path))
    elif offer.scientific:
        if len(blob) != asset.size_bytes or sci_package.digest(blob) != asset.sha256 or signer != asset.signer_sha256:
            raise ValueError("Пакет изменился после проверки.")
        plugin_catalogue._check_bytes(asset, blob)
        extensions.install_scientific(manager, blob, signer)
    else:
        if path.name != asset.name or path.stat().st_size != asset.size_bytes:
            raise ValueError("Пакет изменился после проверки.")
        components.inspect(asset.component, path, asset.sha256)
        manager.change(asset.id, "install", path, asset.sha256)
    if asset.id in manager.errors:
        raise ValueError(manager.errors[asset.id])
    pin = manager.host.verify(asset.id)
    if (pin.version, pin.sha256) != (asset.version, asset.sha256):
        raise ValueError("Установленный пакет не совпадает с выбранным.")
    repos.remember(asset)
    return "installed", None


def _fetch(offer):
    from .update_sources import cache_dir
    asset = offer.asset
    path = plugin_catalogue.download(asset, cache_dir() / asset.sha256)
    if not offer.scientific:
        return _install(offer, path=path)
    # Bind the card to the bytes actually displayed and install those same bytes.
    obj, blob = scientific(path)
    if (obj.sha256, obj.manifest["id"], obj.version, obj.fingerprint) != (
            asset.sha256, asset.id, asset.version, asset.signer_sha256):
        raise ValueError("Пакет изменился после проверки.")
    if offer.current and extensions.is_trusted_update(extensions.controller(), obj):
        return _install(offer, blob=blob, signer=obj.fingerprint)
    return "trust", (obj, blob)
