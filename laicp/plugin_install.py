"""Install a verified catalogue revision. Shared by the Tk and Qt adapters."""
from . import extensions, plugin_catalogue, sci_package


def _install(offer, *, path=None, blob=None, signer=None):
    """Recheck pins after user interaction, including changes while the card was open."""
    manager = extensions.controller()
    if plugin_catalogue.pending((offer,)) != (offer,):
        raise ValueError("Состав плагинов изменился. Проверьте обновления ещё раз.")
    asset = offer.asset
    if offer.scientific:
        extensions.install_scientific(manager, blob, signer)
    else:
        manager.change(asset.id, "install", path, asset.sha256)
    if asset.id in manager.errors:
        raise ValueError(manager.errors[asset.id])
    pin = manager.host.verify(asset.id)
    if (pin.version, pin.sha256) != (asset.version, asset.sha256):
        raise ValueError("Установленный пакет не совпадает с выбранным.")
    return "installed", None


def _fetch(offer, installed, cache):
    asset = offer.asset
    path = plugin_catalogue.download(asset, cache / asset.sha256)
    if not offer.scientific:
        return _install(offer, path=path) if installed else ("saved", str(path))
    # Bind the card to the bytes actually displayed and install those same bytes.
    blob = sci_package.read(path)
    obj = sci_package.parse(blob)
    if (obj.sha256, obj.manifest["id"], obj.version, obj.fingerprint) != (
            asset.sha256, asset.id, asset.version, asset.signer_sha256):
        raise ValueError("Пакет изменился после проверки.")
    if offer.current and extensions.is_trusted_update(extensions.controller(), obj):
        return _install(offer, blob=blob, signer=obj.fingerprint)
    return "trust", (obj, blob)
