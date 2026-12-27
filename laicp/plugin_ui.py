"""Operations and labels shared by the plugin centers."""
from decimal import Decimal

from . import plugin_repositories, plugin_storage, qt_plugin
from .workload import Worker


worker = Worker()


ACTIONS = {
    "export": ("Экспорт пакета…", "Export package…"),
    "rollback": ("Откат…", "Roll back…"),
    "reset": ("Вернуть исходную…", "Restore original…"),
    "remove": ("Удалить…", "Remove…"),
    "diagnostics": ("Журнал…", "Log…"),
}


def methods(manager, *, desktop=False):
    """Describe installed commands without loading code or granting new permissions."""
    catalog = {**manager.schema["methods"], **manager.schema["scientific"]}
    allowed = manager.center.allowed
    for name, info in manager.center.inventory().items():
        details = manager.host.details[name]
        obj = manager.host.scientific.get(name)
        if desktop:
            pack = next((k for k in ("guide", "periodic", "language")
                         if k in details and allowed(name, "ui." + k)), None)
            if pack:
                yield dict(plugin=name, method=pack, enabled=True)
                continue
        elif obj and obj.url:
            continue
        for code in details.get("methods", {}):
            if code not in catalog:
                continue
            spec = catalog[code]
            if desktop and obj:
                from .sci_runtime import rights
                required = ["ui.menu", *rights(obj)]
            else:
                required = (["ui.menu", *spec["requires"]] if desktop
                            else [*spec["requires"], "export.csv"])
            yield dict(plugin=name, version=info["version"], method=code, title=spec["label"],
                       requires=required, enabled=all(allowed(name, key) for key in required))


def menu(manager):
    for entry in methods(manager, desktop=True):
        if entry["enabled"]:
            name = entry["plugin"]
            yield name, entry["method"], manager.host.details[name], entry.get("title"), name in manager.host.scientific


def authorize(manager, name, method, *extra):
    """Revalidate a menu command at invocation, including the installed package."""
    from .series import require
    if method in ("guide", "periodic"):
        manager.require(name, "ui." + method)
    elif name in manager.host.scientific:
        from .sci_runtime import authorize as authorize_method
        require(manager.host.scientific[name].manifest["method"] == method)
        return authorize_method(manager, name, "ui.menu", *extra)
    else:
        require(method in manager.host.details[name]["methods"])
        manager.require(name, "ui.menu", *manager.schema["methods"][method]["requires"], *extra)
    manager.host.verify(name)


def preview(manager, analysis, index, name, method, channels, *, consent=None, defaults=None, desktop=True):
    """Run on a data snapshot. Only the interactive adapters may request network consent."""
    from . import pipeline, sci_analysis, sci_contracts
    if desktop and name:
        authorize(manager, name, method)
    if method in sci_contracts.CONTRACTS:
        return sci_analysis.preview(manager, analysis, index, name, method, channels, menu=desktop)
    if len(channels) != 1 or channels[0] not in analysis.trace(index)["channels"]:
        raise ValueError("Выберите один канал текущего измерения.")
    stages = dict(defaults or {})
    if name:
        stages[method] = name
    return pipeline.preview(manager, analysis, index, channels[0], stages, consent=consent if desktop else None)


def position(z):
    if 57 <= z <= 71:
        return 8, z-54
    if 89 <= z <= 103:
        return 9, z-86
    last = 0
    for row, end in enumerate((2, 10, 18, 36, 54, 86, 118), 1):
        if z <= end:
            column = z-last
            return row, column if column <= (1 if row == 1 else 2) else 18-(end-z)
        last = end
    raise ValueError(z)


def percent(value):
    if value.startswith("["):
        return " – ".join(format(Decimal(v).scaleb(2), "f") for v in value[1:-1].split(","))
    number, _, spread = value.partition("(")
    result = format(Decimal(number).scaleb(2), "f")
    if spread:
        error = Decimal(spread[:-1]).scaleb(2 - len(number.partition(".")[2]))
        result += " ± " + format(error, "f")
    return result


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

