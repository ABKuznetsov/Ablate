"""Operations and labels shared by the plugin centers."""
from . import plugin_repositories, plugin_storage, qt_plugin


ACTIONS = {
    "export": ("Экспорт пакета…", "Export package…"),
    "rollback": ("Откат…", "Roll back…"),
    "reset": ("Вернуть исходную…", "Restore original…"),
    "remove": ("Удалить…", "Remove…"),
    "diagnostics": ("Журнал…", "Log…"),
}


def package_actions(manager, key):
    """Describe only operations that apply to the selected installed package."""
    info = manager.center.inventory()
    if key not in info and key not in manager.errors:
        return {}
    actions = {"export": key in info, "rollback": False, "reset": False, "diagnostics": True,
               "remove": key not in plugin_repositories.RETIRED}
    try:
        if key in manager.host.external_ids:
            actions["rollback"] = bool(manager.host.store._index(key).get("previous"))
        else:
            state = plugin_storage.state("plugin:" + key)
            actions["rollback"] = state.previous is not None
            if key == qt_plugin.ID:
                actions["reset"] = state.warning or state.selected != state.bundled
    except (OSError, ValueError):
        pass
    return actions


def export_package(manager, key):
    pin = manager.host.verify(key)
    if key in manager.host.scientific:
        return key + ".sciplugin", manager.host.store.export(key)
    path = plugin_storage.verified_path("plugin:" + key, pin)
    name = f"Ablate-Qt-{pin.version}.zip" if key == qt_plugin.ID else path.name
    return name, path.read_bytes()


def diagnostics(manager, key):
    return manager.errors.get(key) or "\n".join(manager.center.issues(key) + manager.center.diagnostics(key)[-15:])


def removal_prompt(key):
    if key in plugin_repositories.BUILTINS:
        return ("Убрать плагин из профиля? Его можно восстановить из комплекта.",
                "Remove this plugin from the profile? You can restore it from the included packages.")
    return "Удалить установленные версии плагина?", "Remove the installed plugin versions?"

