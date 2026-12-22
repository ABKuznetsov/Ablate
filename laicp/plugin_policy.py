"""Migrate revision-bound preferences only after a verified Ablate install."""
from .plugin_host import _serialized
from .plugin_host.controller import Controller as PackageController

from . import components, plugin_storage, qt_plugin, sci_package


_PREVIOUS_QT_PINS = {
    "1.0.0": "7a3a00a76d4591fc3fa5fb82b68f00881ecff86538857da9a24d14c9d262044a",
    "1.2.3": "ceb9f53e69ff5cbef3b4068756ba0896057759af407130a54be7ac4cde350462",
}


def _same_method(old, new):
    return (old.fingerprint == new.fingerprint
            and all(old.manifest[key] == new.manifest[key]
                    for key in ("id", "method", "scope", "execution")))


def is_trusted_update(manager, obj):
    """The candidate must already have passed sci_package.parse()."""
    name = obj.manifest["id"]
    if name not in manager.host.scientific or name in manager.errors:
        return False
    try:
        current = manager.host.verify(name)
        state = manager.center._load()
        if name in state["policies"] and not manager.center._current(name, state):
            return False
        return (_same_method(current, obj) and current.url == obj.url
                and components.version_key(obj.version) > components.version_key(current.version))
    except (ValueError, OSError):
        return False


def _copy_parameters(store, old, new):
    """Move explicit choices only. Never turn a previous default into a user override."""
    path = store.folder(old.manifest["id"]) / (old.sha256 + ".parameters.json")
    if not path.is_file():
        return
    source, target = store.parameters(old), store.parameters(new)
    for key in source.keys() & target.keys():
        spec = new.parameters[key]
        if old.parameters[key].get("type") == spec.get("type"):
            try:
                target.update(sci_package.parameters({key: spec}, {key: source[key]}))
            except ValueError:
                # A changed range or choice list invalidates only this field.
                continue
    store.parameters(new, target)


@_serialized
def _transfer(center, previous, initial, name, old, new, store, backend_changed=False):
    """Read the latest decisions under PCC's write lock, outside the installer."""
    state = center._load()
    written = state["policies"].get(name)
    if written and written != initial and center._current(name, state):
        # Another window already configured the newly installed revision.
        return
    before = previous._current(name, state)
    info = center.inventory()[name]
    allowed = set(info["features"]) & center.schema["features"].keys()
    if not before:
        allowed.clear()
    else:
        allowed.intersection_update(previous.inventory()[name]["features"])
        if backend_changed:
            allowed.discard("ui.shell")
        if isinstance(old, sci_package.Package):
            if not _same_method(old, new):
                allowed.clear()
            elif old.url != new.url:
                allowed.discard("network.send")
            else:
                _copy_parameters(store, old, new)
    grants = [f for f in before.get("grants", ()) if f in allowed]
    policy = center._policy(before.get("active", False), grants, before.get("settings", {}))
    state["policies"][name] = dict(version=info["version"], fingerprint=info["fingerprint"], **policy)
    if not before:
        state["selection"] = {m: p for m, p in state["selection"].items() if p != name}
    center._save(state)


@_serialized
def _carry_builtin(center, name, prior, pin, feature):
    state = center._load()
    old = state["policies"].get(name)
    if old and old == prior and set(old["grants"]) <= {feature}:
        old.update(version=pin.version, fingerprint=pin.sha256)
        center._save(state)


class Controller(PackageController):
    """Package changes migrate decisions. A plain reload still requires an exact pin."""

    def __init__(self, schema, path, host):
        super().__init__(schema, path, host)
        # An installer can replace Qt before the normal update flow sees its old archive.
        pin = host.pins.get(qt_plugin.ID)
        if pin and pin == qt_plugin.bundled_pin():
            prior = self.center._load()["policies"].get(qt_plugin.ID)
            if prior and prior["version"] != pin.version:
                try:
                    digest = _PREVIOUS_QT_PINS.get(prior["version"])
                    if digest == prior["fingerprint"]:
                        qt_plugin.verified_path(pin)
                    else:
                        digest = qt_plugin.bundled_approval_history(pin).get(prior["version"])
                    if digest is not None and digest == prior["fingerprint"]:
                        _carry_builtin(self.center, qt_plugin.ID, prior, pin, "ui.shell")
                except (OSError, ValueError):
                    pass
        # Windows Setup can replace the bundled Russian pack without using PCC.
        # Only bridge two verified, data-only revisions of the built-in translation.
        name = "lang-ru"
        if not components.INSTALLED or self.center._defaults.get(name) != ["ui.language"]:
            return
        prior = self.center._load()["policies"].get(name)
        pin = host.pins[name]
        if not prior or prior["version"] == pin.version:
            return
        try:
            if components.version_key(prior["version"]) >= components.version_key(pin.version):
                return
            # A clean reinstall can leave only the profile from Ablate 0.7.5.
            known = (prior["version"] == "1.5.5" and prior.get("fingerprint") ==
                     "1943bb81d382b5311c9f9fee4a17bf9f80dd4e179df265cc0392bb433ef8b518")
            if not known:
                key = "plugin:" + name
                old = components.folder(key) / components.filename(key, prior["version"])
                if components.recipe(key, old, prior["fingerprint"]).get("language") != "ru":
                    return
            if host.verify(name) == pin:
                _carry_builtin(self.center, name, prior, pin, "ui.language")
        except (KeyError, ValueError, OSError):
            # A missing or unverified previous wheel cannot establish continuity.
            return

    def _replace(self, name, digest, apply):
        previous = self.center
        old = self.host.verify(name) if name in previous.inventory() else None
        previous_backend = self.host.details.get(name, {}).get("shell", {}).get("backend")
        initial = previous._load()["policies"].get(name)
        apply()
        self.reload()
        if name in self.errors:
            raise ValueError(self.errors[name])
        if name not in self.center.inventory():
            raise ValueError("Не удалось подтвердить смену версии компонента.")
        new = self.host.verify(name)
        if new.sha256 != digest or (old is not None and type(new) is not type(old)):
            raise ValueError("Установленный пакет не совпадает с выбранным.")
        if old is not None and old.sha256 == new.sha256:
            return  # Resetting a broken active pin can restore the same bundled fallback.
        backend = self.host.details.get(name, {}).get("shell", {}).get("backend")
        _transfer(self.center, previous, initial, name, old, new, self.host.store, previous_backend != backend)
        self.center.record(name, "Пакет установлен. Проверьте разрешения.")

    def change(self, identifier, action, path=None, digest=None):
        if action == "remove":
            from . import shell_plugins
            selected = shell_plugins.preference() == identifier
            super().change(identifier, action, path, digest)
            if selected:
                shell_plugins.select("tk")
            return
        if action == "restore_bundled":
            if not plugin_storage.removed_bundle(identifier):
                raise ValueError("Выберите удалённый комплектный плагин.")
            plugin_storage.restore_bundle(identifier)
            self.reload()
            if identifier not in self.center.inventory():
                error = self.errors.get(identifier) or "Комплектный пакет недоступен."
                plugin_storage.hide_bundle(identifier)
                self.reload()
                raise ValueError(error)
            self.center.record(identifier, "Комплектный плагин восстановлен.")
            return
        target = digest
        if action in ("rollback", "reset"):
            if identifier in self.host.external_ids:
                target = self.host.store._index(identifier).get("previous")
            else:
                state = plugin_storage.state("plugin:" + identifier)
                pin = state.previous if action == "rollback" else state.bundled
                target = pin.sha256 if pin else None
        self._replace(identifier, target, lambda: self.host.change(identifier, action, path, digest))
