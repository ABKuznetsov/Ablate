"""The scientific extension policy belongs to Ablate, not to the PCC or to Core."""
from launcher.fast_start import sci_root
from .plugin_policy import Controller, is_trusted_update
from . import components, plugin_api, plugin_repositories, plugin_storage, qt_plugin, recipes, sci_contracts

# Only the exact workflow-guide 1.0.0 shipped with Ablate gets this default UI grant.
_GUIDE_SHA256 = "8e610e13f57bf22d472dcf2064543d7060c805d12af257cef5521565681a427f"

SCHEMA = {
    "id": "ablate", "api": plugin_api.API_VERSION,
    "features": {
        **{"data." + scope: {"group": "Данные", "label": title}
           for scope, title in sci_contracts.SCOPES.items()},
        **{"method." + key: {"group": "Научный анализ", "label": title}
           for key, (title, _, _) in sci_contracts.CONTRACTS.items()},
        "data.background": {"group": "Данные", "label": "Читать только отсчёты окна фона"},
        "data.trace": {"group": "Данные", "label": "Читать весь выбранный канал"},
        "network.send": {"group": "Интернет", "label": "Предложить отправку данных на сервер метода"},
        "method.despike": {"group": "Обработка", "label": "Фильтровать выбросы"},
        "method.background": {"group": "Обработка", "label": "Оценивать уровень фона"},
        "ui.button": {"group": "Интерфейс", "label": "Показывать кнопку в панели обработки"},
        "ui.menu": {"group": "Интерфейс", "label": "Показывать команду в меню «Плагины»"},
        "ui.periodic": {"group": "Интерфейс", "label": "Показать таблицу Менделеева с изотопами"},
        "ui.guide": {"group": "Интерфейс", "label": "Показывать гид по обработке"},
        "ui.shell": {"group": "Интерфейс", "label": "Использовать как основную оболочку"},
        "ui.layout": {"group": "Интерфейс", "label": "Изменять расположение команд и панелей"},
        "ui.language": {"group": "Интерфейс", "label": "Переводить интерфейс"},
        "project.apply": {"group": "Проект", "label": "Применять результат по кнопке"},
        "export.csv": {"group": "Экспорт", "label": "Сохранять сравнение в CSV"},
    },
    "scientific": {key: {"label": title, "scope": scope, "shape": shape,
                         "requires": ["data." + scope, "method." + key]}
                   for key, (title, scope, shape) in sci_contracts.CONTRACTS.items()},
    "methods": {
        "despike": {"label": "Фильтрация выбросов", "requires": ["data.trace", "method.despike"]},
        "background": {"label": "Вычитание фона", "requires": ["data.background", "method.background"]},
    },
    "resources": {"timeout_s": {"label": "Время расчёта, с", "min": 1, "max": 120, "default": 30}},
    "restrictions": "У рецепта нет прямого доступа к интернету, файлам и другим каналам. "
                    "Версии плагинов проверяет оболочка по вашей команде.",
    "native": "Интегрирование, коррекция чувствительности и калибровка остаются в Ablate.",
}


class Host:
    def __init__(self):
        self.store = plugin_storage.scientific_store()
        self.scientific = {}
        self.external_ids = set()
        self.pins = {}
        self.details = {}

    def ids(self):
        self.pins.clear()
        self.details.clear()
        self.scientific.clear()
        ordinary = [key[7:] for key in plugin_storage.plugins()]
        self.external_ids = {name for name in self.store.ids() if not plugin_storage.removed_bundle(name)} - set(ordinary)
        return ordinary + sorted(self.external_ids)

    def describe(self, identifier):
        if identifier in self.external_ids:
            obj = self.store.current(identifier)
            m = obj.manifest
            self.scientific[identifier] = self.pins[identifier] = obj
            self.details[identifier] = dict(title=m["title"], description=m["passport"]["purpose"],
                                            methods={m["method"]: {}}, manifest=m)
            return dict(version=obj.version, api=plugin_api.API_VERSION, default_grants=[],
                        features=m["permissions"], dependencies={}, fingerprint=obj.sha256)
        key = "plugin:" + identifier
        state = plugin_storage.state(key)
        pin = state.selected
        if identifier == qt_plugin.ID:
            self.pins[identifier] = pin
            self.details[identifier] = dict(title="Ablate · Qt", description=qt_plugin.DESCRIPTION,
                                            shell={"backend": "qt"})
            return dict(version=pin.version, api=plugin_api.API_VERSION, default_grants=[],
                        features=["ui.shell"], dependencies={}, fingerprint=pin.sha256)
        wheel = plugin_storage.verified_path(key, pin)
        recipe = components.recipe(key, wheel, pin.sha256)
        # Older installations may still have the original wheel inspector.
        recipes.validate_shell_id(identifier, recipe)
        self.pins[identifier] = pin
        self.details[identifier] = recipe
        defaults = []
        if "shell" in recipe:
            grants = {"ui.shell"}
        elif "layout" in recipe:
            grants = {"ui.layout"}
        elif "guide" in recipe:
            grants = {"ui.guide"}
            if (identifier == "workflow-guide" and pin == state.bundled and pin.version == "1.0.0"
                    and pin.sha256 == _GUIDE_SHA256):
                defaults = ["ui.guide"]
        elif "periodic" in recipe:
            grants = {"ui.periodic"}
            if identifier == "periodic-table" and pin == state.bundled:
                defaults = ["ui.periodic"]
        elif "language" in recipe:
            grants = {"ui.language"}
            if identifier == "lang-ru" and recipe["language"] == "ru" and pin == state.bundled:
                from .language import russian_catalog
                # An independently upgraded shell can add new labels. A trusted
                # older pack may omit them but must never override a known label.
                originals = russian_catalog()
                if all(originals.get(k) == v for k, v in recipe["translations"].items()):
                    defaults = ["ui.language"]
        else:
            grants = {f for m in recipe["methods"] for f in SCHEMA["methods"][m]["requires"]}
            grants.update(("ui.menu", "project.apply", "export.csv"))
        return dict(version=pin.version, api=plugin_api.API_VERSION,
                    default_grants=defaults,
                    features=[f for f in SCHEMA["features"] if f in grants],
                    dependencies=components.dependencies(key, wheel, pin.sha256), fingerprint=pin.sha256)

    def change(self, identifier, action, path, digest):
        if action == "remove":
            if identifier in plugin_repositories.BUILTINS - plugin_repositories.RETIRED:
                plugin_storage.hide_bundle(identifier)
            elif identifier in self.external_ids:
                self.store.remove(identifier)
            else:
                plugin_storage.change("plugin:" + identifier, action)
            plugin_repositories.origin_path(identifier).unlink(missing_ok=True)
            return
        if identifier in self.external_ids:
            if action == "rollback":
                return self.store.rollback(identifier)
            raise ValueError("Установите подписанное обновление из файла .sciplugin.")
        plugin_storage.change("plugin:" + identifier, action, path, digest)

    def verify(self, identifier):
        pin = self.pins[identifier]
        if identifier in self.scientific:
            if self.store.current(identifier).sha256 != pin.sha256:
                raise ValueError("Сменилась версия плагина. Проверьте разрешения.")
            return pin
        key = "plugin:" + identifier
        if plugin_storage.state(key).selected != pin:
            raise ValueError("Сменилась версия плагина. Проверьте разрешения.")
        if identifier != qt_plugin.ID:
            plugin_storage.verified_path(key, pin)
        return pin

    def invoke(self, identifier, method, settings, values):
        pin = self.verify(identifier)
        result, checkpoint = plugin_api.stage("plugin:" + identifier, method, values,
                                              settings["timeout_s"], pin)
        self.verify(identifier)
        field = "values" if method == "despike" else "value"
        return dict(id=identifier, version=pin.version, sha256=pin.sha256, **{field: result}), checkpoint


def controller():
    return Controller(SCHEMA, sci_root() / "apps/ablate/plugin-policy.json", Host())


def install_scientific(manager, blob, trusted):
    """Install verified bytes against a confirmed or previously pinned signer."""
    from .sci_package import parse
    obj = parse(blob)
    name = obj.manifest["id"]
    from .sci_store import _OVERLAP
    if "plugin:" + name in plugin_storage.plugins() or name in plugin_repositories.BUILTINS - {_OVERLAP}:
        raise ValueError("Этот идентификатор уже занят компонентом Ablate.")
    manager._replace(name, obj.sha256, lambda: manager.host.store.install(blob, trusted))
    return name


def main(argv=None):
    """Run an authorized extension from a batch job, without Qt or project mutation."""
    import argparse
    import json
    import sys
    from pathlib import Path
    parser = argparse.ArgumentParser(description="Список плагинов или расчёт этапа для канала проекта ACF.")
    parser.add_argument("--run", metavar="ID")
    parser.add_argument("--method", choices=list(SCHEMA["methods"]) + list(SCHEMA["scientific"]), default="background")
    parser.add_argument("--project", type=Path)
    parser.add_argument("--index", type=int, default=1, help="Номер измерения, начиная с 1")
    parser.add_argument("--channel")
    parser.add_argument("--out", type=Path, help="Новая папка для CSV и записи Scientific Core")
    parser.add_argument("--build-recipe", type=Path, metavar="plugin.json",
                        help="Собрать пакет данных из plugin.json и соседнего update.json")
    args = parser.parse_args(argv)
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if args.build_recipe:
            if args.run or args.project or args.out is None:
                parser.error("Для сборки укажите --build-recipe и --out.")
            from .plugin_authoring import build_recipe
            print(build_recipe(args.build_recipe, args.out))
            return 0
        manager = controller()
        if not args.run:
            print(json.dumps({"installed": manager.center.inventory(), "issues": manager.errors}, ensure_ascii=False))
            return 0
        if not args.project or not args.channel or not args.out:
            parser.error("Укажите --project, --channel и --out.")
        group = "scientific" if args.method in SCHEMA["scientific"] else "methods"
        manager.require(args.run, *SCHEMA[group][args.method]["requires"], "export.csv")
        from .session import Session
        from .export import csv_bytes
        session = Session()
        session.load_path(args.project)
        index = args.index - 1
        analysis = session.analysis
        if group == "scientific":
            from . import sci_analysis
            keys = [k.strip() for k in args.channel.split(",")]
            proposal = sci_analysis.preview(manager, analysis, index, args.run, args.method, keys)
            data = sci_analysis.archive(manager, proposal, analysis, "Предварительные результаты")
            args.out.mkdir(parents=True, exist_ok=False)
            (args.out / "analysis.zip").write_bytes(data)
            return 0
        if not 0 <= index < len(analysis.items) or args.channel not in analysis.trace(index)["channels"]:
            parser.error("Проверьте номер измерения и название канала.")
        if analysis.items[index].get("role") == "blank":
            parser.error("Для сравнения выберите образец или эталон.")
        from .pipeline import preview, authorize
        result = preview(manager, analysis, index, args.channel, {args.method: args.run})
        authorize(manager, result, "export.csv")
        args.out.mkdir(parents=True, exist_ok=False)
        header = ["time_s", "raw_cps", "ablate_net_cps", "plugin_net_cps", "plugin_background_cps"]
        (args.out / "comparison.csv").write_bytes(csv_bytes([header, *result["rows"]]))
        (args.out / "checkpoint.json").write_bytes(result["checkpoints"][args.method])
        return 0
    except (OSError, KeyError, ValueError) as exc:
        parser.error(str(exc))
