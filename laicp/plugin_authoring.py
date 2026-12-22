"""Build project-specific plugin instructions and SDKs without a desktop toolkit."""
from dataclasses import dataclass
from copy import deepcopy
from datetime import datetime, timezone
from importlib import import_module, metadata, util
from io import BytesIO
import json
from pathlib import Path
import platform
import sys
from zipfile import ZIP_DEFLATED, ZipFile

from . import components, plugin_repositories, recipe_wheel, recipes, sci_contracts, sci_package


TITLE = ("Создать свой плагин", "Create your own plugin")
FORM_LABELS = {
    "name": ("Название", "Name"),
    "id": ("Идентификатор", "Package ID"),
    "brief": ("Задача или ожидаемый результат", "Goal or expected result"),
    "optional": ("необязательно", "optional"),
    "features": ("Что добавить", "What to add"),
    "tutorial": ("Как собрать и проверить", "How to build and test"),
    "sdk": ("Сохранить SDK для ИИ…", "Save SDK for AI…"),
    "guide": ("Сохранить инструкцию…", "Save instructions…"),
}


@dataclass(frozen=True)
class Feature:
    key: str
    package: str
    title: tuple[str, str]
    advice: tuple[str, str]


FEATURES = (
    Feature("background", "processing", ("Расчёт фона", "Background calculation"),
            ("Укажите способ оценки фона по отсчётам окна. Пример использует медиану.",
             "Choose how to estimate background from window readings. The example uses the median.")),
    Feature("despike", "processing", ("Фильтр выбросов", "Spike filter"),
            ("Укажите радиус окна и порог. Пример использует фильтр Хампеля.",
             "Set the window radius and threshold. The example uses a Hampel filter.")),
    Feature("intervals", "intervals", ("Поиск интервалов", "Interval detection"),
            ("Метод предлагает интервалы фона и сигнала по исходным каналам. Проверьте границы на контрольной записи.",
             "Propose background and signal windows using raw channels. Check boundaries on a reference recording.")),
    Feature("multichannel", "multichannel", ("Многоканальный анализ", "Multichannel analysis"),
            ("Метод получает совместно выбранные каналы и возвращает ряд оценок по отсчётам.",
             "The method receives the selected channels together and returns one score per reading.")),
    Feature("calibration", "calibration", ("Модель калибровки", "Calibration model"),
            ("Опишите расчёт по откликам эталонов, привязкам и внутреннему стандарту. Результат метода доступен в предварительном просмотре.",
             "Describe how to use reference responses, assignments and internal standards. The result is available in preview.")),
    Feature("quality", "quality", ("Контроль качества", "Quality control"),
            ("Опишите критерии проверки концентраций серии. Проверьте результат на записи с известным отклонением.",
             "Define checks on the series concentrations. Test a recording with a known deviation.")),
    Feature("layout", "layout", ("Меню и панели", "Menus and panels"),
            ("Выберите порядок существующих команд, расположение списка измерений и начальный вид.",
             "Set the order of existing commands, the measurement sidebar and the initial view.")),
    Feature("report", "layout", ("Таблица серии", "Series report"),
            ("Укажите столбцы, заголовок и место команды. Tk и Qt построят таблицу по одному описанию.",
             "Choose columns, title and command placement. Tk and Qt build the table from the same description.")),
    Feature("guide", "guide", ("Гид по обработке", "Processing guide"),
            ("Составьте сценарий из известных действий и поясните, что проверять на каждом шаге.",
             "Arrange existing actions in a workflow and explain what to check at each step.")),
    Feature("shell", "shell", ("Отдельная оболочка", "Custom frontend"),
            ("Опишите отображение и обработку событий. Пример использует контракт Ablate и регистрируется как отдельный Python-пакет.",
             "Implement rendering and input handling. The example uses the Ablate contract and registers a separate Python package.")),
)


def local(pair, lang):
    return pair[lang != "ru"]


def tutorial(selected, lang):
    chosen = [feature for feature in FEATURES if feature.key in selected]
    sections = [local((
        "1. Выберите функции и задайте имя и ID. Начните ID со строчной латинской буквы. "
        "Дальше можно использовать буквы, цифры и дефисы.\n\n"
        "2. Сохраните SDK для ИИ или инструкцию. SDK содержит исходники выбранных типов, примеры и запрос для ИИ.\n\n"
        "3. Соберите нужные пакеты, установите их из файла и выдайте разрешения. Сначала проверьте работу на демоданных.",
        "1. Select features and enter a name and ID. Begin the ID with a lowercase Latin letter. "
        "Use lowercase Latin letters, digits and hyphens.\n\n"
        "2. Save an AI SDK or instructions. The SDK includes the selected templates, examples and an AI prompt.\n\n"
        "3. Build and install the packages from files, then grant permissions. Start with the demo data."), lang)]
    for feature in chosen:
        sections.append(local(feature.title, lang) + "\n" + local(feature.advice, lang))
    if chosen and len({feature.package for feature in chosen}) > 1:
        sections.append(local(("Выбранные функции требуют нескольких пакетов. В SDK они разложены по типам.",
                               "The selected features need multiple packages. The SDK groups them by type."), lang))
    return "\n\n".join(sections)


@dataclass(frozen=True)
class Package:
    identifier: str
    kind: str
    features: tuple[Feature, ...]
    permissions: tuple[str, ...]

    @property
    def scientific(self):
        return self.kind in sci_contracts.CONTRACTS

    @property
    def folder(self):
        return ("Scientific/" if self.scientific else "desktop_plugins/") + self.identifier

@dataclass(frozen=True)
class PluginDraft:
    title: str
    identifier: str
    brief: str
    language: str
    packages: tuple[Package, ...]


@dataclass(frozen=True)
class AuthoringContext:
    environment: dict
    interface: dict


def _distribution(name):
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def capture(interface=None, *, frontend=None):
    """Capture the active desktop and a local inventory for compatibility checks."""
    from . import CORE_VERSION, extensions, shell_plugins, ui_schema
    from .application import API_VERSION
    from .composition import layout_plan
    manager = extensions.controller()
    installed = manager.center.inventory()
    if interface is None:
        with ui_schema.use_layouts(ui_schema.enabled_layouts(manager)):
            interface = layout_plan()
    else:
        interface = deepcopy(interface)
    packages = []
    for key in manager.packages():
        if key in installed:
            policy = manager.center.policy(key)
            packages.append(dict(id=key, version=installed[key]["version"], enabled=policy["active"],
                                 permissions=policy["grants"], features=installed[key]["features"]))
        else:
            packages.append(dict(id=key, version=None, enabled=False, permissions=[], status="unavailable"))
    environment = {
        "format": "ablate.authoring-environment/1",
        "collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ablate": components.RUNNING.get("shell") or components.APP["version"],
        "application_api": API_VERSION,
        "plugin_api": extensions.SCHEMA["api"],
        "scientific_core": CORE_VERSION or None,
        "frontend": dict(frontend or {"id": shell_plugins.preference()}),
        "frontend_on_restart": shell_plugins.preference(),
        "python": {"implementation": platform.python_implementation(), "version": platform.python_version(),
                   "architecture_bits": 64 if sys.maxsize > 2**32 else 32, "virtualenv": sys.prefix != sys.base_prefix},
        "os": {"system": platform.system(), "release": platform.release(), "machine": platform.machine()},
        "libraries": {"PySide6": _distribution("PySide6"), "shiboken6": _distribution("shiboken6"),
                      "tkinter": bool(util.find_spec("tkinter") and util.find_spec("_tkinter"))},
        "layout_plugins": interface["children"][0]["ui"]["layouts"],
        "plugins": packages,
    }
    return AuthoringContext(environment, interface)


def _validate_id(identifier):
    if (not sci_package.valid_id(identifier) or identifier in plugin_repositories.BUILTINS
            or identifier == "tk"):
        raise ValueError("Choose a unique ID of 1–48 characters using a–z, digits and hyphens.")


def draft(title, identifier, selected, brief="", lang="ru"):
    title, identifier, brief = title.strip(), identifier.strip(), brief.strip()
    if not 1 <= len(title) <= 80 or not title.isprintable() or "<" in title:
        raise ValueError(local(("Введите название от 1 до 80 символов в одну строку.",
                                "Enter a one-line name of 1 to 80 characters."), lang))
    try:
        _validate_id(identifier)
    except ValueError as exc:
        raise ValueError(local(("Укажите свободный ID из 1–48 символов a–z, цифр и дефисов.",
                                str(exc)), lang)) from exc
    if len(brief) > 2000 or any(not char.isprintable() and char not in "\t\n" for char in brief):
        raise ValueError(local(("Опишите задачу обычным текстом длиной до 2000 символов.",
                                "Enter the goal as plain text of up to 2000 characters."), lang))
    selected = set(selected)
    known = {feature.key for feature in FEATURES}
    if not selected or selected - known:
        raise ValueError(local(("Выберите хотя бы одну функцию.", "Select at least one feature."), lang))
    groups = {}
    for feature in FEATURES:
        if feature.key in selected:
            groups.setdefault(feature.package, []).append(feature)
    from .extensions import SCHEMA
    packages = []
    for kind, features in groups.items():
        ident = identifier
        if len(groups) > 1:
            ident = f"{identifier[:47-len(kind)].rstrip('-')}-{kind}"
        _validate_id(ident)
        if kind in sci_contracts.CONTRACTS:
            rights = sci_contracts.permissions(kind)
        elif kind == "processing":
            rights = [grant for feature in features for grant in SCHEMA["methods"][feature.key]["requires"]]
            rights += ["ui.menu", "project.apply", "export.csv"]
        else:
            rights = ["ui." + kind]
        packages.append(Package(ident, kind, tuple(features), tuple(dict.fromkeys(rights))))
    return PluginDraft(title, identifier, brief, lang, tuple(packages))


def _json(data):
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def _title(draft, package):
    if len(draft.packages) == 1:
        return draft.title
    suffix = " · " + local(package.features[0].title, draft.language)
    return draft.title[:80-len(suffix)].rstrip() + suffix


def _recipe(draft, package):
    description = " ".join(draft.brief.split())[:400].strip()
    if not description or "<" in description:
        description = local(package.features[0].advice, draft.language)
    document = dict(title=_title(draft, package), description=description)
    keys = {item.key for item in package.features}
    if package.kind == "processing":
        defaults = dict(background={"op": "median"}, despike={"op": "hampel", "radius": 2, "sigma": 3})
        document["methods"] = {item.key: defaults[item.key] for item in package.features}
    elif package.kind == "layout":
        layout = document["layout"] = {"version": 1}
        if "layout" in keys:
            layout.update(start="series", scale="auto", group="state", sidebar="left",
                          toolbar={"analysis": ["results", "calibration", "regions"]})
        if "report" in keys:
            layout["reports"] = {"summary": dict(title={"ru": "Отчёт по измерениям…", "en": "Measurement report…"},
                                                menu="view", columns=["name", "kind", "state", "points"])}
    elif package.kind == "guide":
        document["guide"] = {
            "steps": {"intervals": {
                "title": "Разметка", "title_en": "Mark intervals",
                "why": "Интервалы задают фон и сигнал.", "why_en": "Windows define background and signal.",
                "how": "Выберите измерение и проверьте границы на графике.",
                "how_en": "Select a measurement and review the bounds on its plot.",
                "button": "Интервалы", "button_en": "Intervals"}},
            "scenarios": [dict(id="review", kind="all", title="Проверка разметки",
                               title_en="Review intervals", steps=["intervals"])],
        }
    elif package.kind == "shell":
        document["shell"] = {"backend": "plugin"}
    return document


def _permissions(draft, package):
    from .extensions import SCHEMA
    if draft.language != "ru":
        return ", ".join(package.permissions)
    return ", ".join(f"{SCHEMA['features'][key]['label']} ({key})" for key in package.permissions)


def instructions(draft, context=None):
    ru = draft.language == "ru"
    t = lambda a, b: a if ru else b
    lines = [t("# Разработка плагина для Ablate", "# Developing an Ablate plugin"), "",
             f"**{t('Название', 'Name')}** {draft.title}",
             f"**ID** {draft.identifier}", ""]
    if draft.brief:
        lines += [t("## Задача", "## Goal"), "", draft.brief, ""]
    lines += [t("## Состав", "## Packages"), ""]
    for package in draft.packages:
        kind = ".sciplugin" if package.scientific else ".whl"
        lines += [f"### {package.identifier} · {kind}", "",
                  *(f"- **{local(feature.title, draft.language)}.** {local(feature.advice, draft.language)}"
                    for feature in package.features),
                  "", f"**{t('Разрешения', 'Permissions')}** {_permissions(draft, package)}.", ""]
        if package.scientific:
            lines += _scientific_instructions(package, t)
        else:
            lines += _recipe_instructions(package, t)
            recipe = _recipe(draft, package)
            lines += [t("Пример plugin.json", "Sample plugin.json"), "",
                      *_fence("json", _json(recipe)),
                      t("Пример update.json", "Sample update.json"), "",
                      *_fence("json", _json(_release_metadata(package, recipe)))]
    lines += [t("## Автономная проверка SDK", "## Standalone SDK verification"), "",
              t("Из распакованного SDK запустите команду ниже. Подойдёт обычный Python 3.11 или новее.",
                "Run the command below from the extracted SDK. A standard Python 3.11 or newer is sufficient."), "",
              *_fence("sh", "python -IBS -X utf8 verify_sdk.py --json"),
              t("Проверка сверяет контракт приложения, схему состояния, версии и состав пакетов. "
                "Она проверяет охват команд примерами. Примеры рецептов пересчитываются. "
                "У научных примеров проверяются входы и ожидаемые ответы.",
                "The checker compares the application contract, state schema, versions and package contents. "
                "It checks example coverage, evaluates recipe fixtures and checks inputs and outputs of scientific fixtures."), "",
              t("## Запуск примеров команд", "## Run the command examples"), "",
              t("`application-examples.json` содержит начальный снимок демосерии и последовательность команд. "
                "У каждой команды есть запрос, ответ, условия доступности, режим доступа и события. "
                "Запустите проверку из папки Ablate, указав путь к распакованному SDK.",
                "`application-examples.json` includes the initial demo state and an ordered workflow. "
                "Each command includes a request, a response, an availability condition, a permission and state events. "
                "Run the checker from the Ablate folder and pass the extracted SDK path."), "",
              *_fence("sh", 'python -IB launcher/sci.py --cli --check-examples "path/to/sdk"'),
              t("Добавьте `--example result_readings`, чтобы получить один ответ после воспроизведения предыдущих шагов.",
                "Add `--example result_readings` to return one response after replaying the preceding steps."), "",
              t("## Проверка в Ablate", "## Test in Ablate"), "",
              t("1. Откройте **Плагины → Центр плагинов → Установить из файла…** и укажите собранный пакет.",
                "1. Open **Plugins → Plugin Center → Install from file…** and select the built package."),
              t("2. Включите только нужные разрешения. Откройте демосерию из меню **Справка**.",
                "2. Grant the permissions you need. Open the demo series from the **Help** menu."),
              t("3. Сверьте численный результат с контрольным примером или проверьте нужную команду в Tk и Qt.",
                "3. Compare numerical results with the test case or check the new command in Tk and Qt."),
              t("4. Для следующей версии увеличьте её номер. При публикации в своём репозитории соберите каталог по руководству Ablate.",
                "4. Increase the version for the next release. For your own repository, follow the Ablate plugin catalog guide."), ""]
    lines += _environment_text(context or capture(), t)
    return "\n".join(lines)


def _environment_text(context, t):
    env = context.environment
    frontend = env["frontend"]
    lines = [t("## Среда Ablate на момент выгрузки", "## Ablate environment at export"), "",
             f"- Ablate {env['ablate']} · Scientific Core {env['scientific_core'] or '—'}",
             f"- {env['python']['implementation']} {env['python']['version']} · {env['os']['system']} {env['os']['machine']}",
             f"- {t('Оболочка', 'Frontend')} {frontend['id']}"
             + (f" · {frontend['toolkit']} {frontend.get('toolkit_version', '')}" if frontend.get("toolkit") else ""),
             f"- PySide6 {env['libraries']['PySide6'] or '—'}",
             f"- {t('Загруженные описания', 'Loaded layouts')} {', '.join(env['layout_plugins']) or '—'}",
             "", t("| Плагин | Версия | Включён | Разрешения |", "| Plugin | Version | Enabled | Permissions |"),
             "| --- | --- | --- | --- |"]
    for plugin in env["plugins"]:
        status = t("да", "yes") if plugin["enabled"] else t("нет", "no")
        lines.append(f"| {plugin['id']} | {plugin['version'] or '—'} | {status} | {', '.join(plugin['permissions']) or '—'} |")
    return lines + [""]


def _fence(kind, text):
    mark = chr(96) * 3
    return [mark + kind, *text.strip().splitlines(), mark, ""]


def _scientific_instructions(package, t):
    method = package.kind
    _, scope, shape = sci_contracts.CONTRACTS[method]
    return [t(f"В папке {package.folder} укажите автора, единицы и ограничения в manifest.json. "
               "Замените демонстрационный расчёт в runtime/main.py и обновите контрольные примеры в validation/examples.json.",
               f"In {package.folder}, set the author, units and limitations in manifest.json. "
               "Replace the example in runtime/main.py and update validation/examples.json."),
            "", t(f"Контракт {method} получает данные области {scope}. Форма ответа {shape}.",
                  f"The {method} contract takes {scope} data and returns {shape}."),
            "", t("Синтетический пример входа и ожидаемого результата", "Synthetic input and expected output"), "",
            *_fence("json", _json({key: value for key, value in sci_contracts.example(method).items() if key != "code"})),
            "", t("Команды выполняются из распакованного SDK. Создайте ключ один раз и храните его отдельно от публикуемых файлов.",
                  "Run these commands from the unpacked SDK. Create a key once and keep it apart from published files."), "",
            *_fence("sh", f"""python -IBS Scientific/sci_builder.py keygen author.key
python -IBS Scientific/sci_builder.py pack {package.folder} --key author.key --out {package.identifier}-1.0.0.sciplugin
python -IBS Scientific/sci_builder.py inspect {package.identifier}-1.0.0.sciplugin""")]


def _recipe_instructions(package, t):
    detail = {
        "processing": t("Настройте операции в methods. Для фона доступны mean, median и quantile. "
                        "Для фильтра доступны median и hampel. Контрольные значения находятся в examples.json.",
                        "Edit the operations under methods. Background supports mean, median and quantile. "
                        "Spike filters support median and hampel. See examples.json for test values."),
        "layout": t("Измените объект layout. Допустимые идентификаторы меню, команд и столбцов приведены в layout-contract.json. "
                    "После включения пакета перезапустите Ablate.",
                    "Edit the layout object. See layout-contract.json for accepted menu, command and column IDs. "
                    "Restart Ablate after enabling the package."),
        "guide": t("Измените объект guide. Используйте идентификаторы из guide-steps.json. Для каждого этапа "
                   "укажите подписи и пояснения на русском и английском.",
                   "Edit guide. Use step IDs from guide-steps.json. Provide labels and instructions in Russian and English."),
        "shell": t("Развивайте пример из папки renderer. Установите Python-пакет оболочки в окружение Sci, "
                   "которое запускает Ablate. После установки пакета данных включите ui.shell и выберите оболочку "
                   "в настройках. Пример использует Tk для вывода текстовых данных.",
                   "Extend the example in renderer. Install the Python package in the Sci environment that runs Ablate. "
                   "Install the data package, grant ui.shell and choose the frontend in Settings. "
                   "The sample uses Tk to display text."),
    }[package.kind]
    return [detail, "", t(f"Исходник в SDK — {package.folder}/plugin.json. Версия находится в соседнем update.json.",
                          f"The SDK source is {package.folder}/plugin.json. Set its version in the adjacent update.json."),
            "", t("В комплект входит собранный образец в dist. Для пересборки после правок выполните из папки Ablate команду, "
                  "указав путь к распакованному SDK.",
                  "A sample wheel is in dist. After editing, run this command from the Ablate directory with the path to the unpacked SDK."),
            "", *_fence("sh", f'python -IB launcher/sci.py --plugins --build-recipe "/path/to/sdk/{package.folder}/plugin.json" --out "/path/to/sdk/build"'),
            *(["**SDK → renderer**", "", *_fence("sh", 'python -m pip install "/path/to/sdk/renderer"')]
              if package.kind == "shell" else [])]


def _scientific_parts(draft, package, templates):
    prefix = "contracts/" + package.kind + "/"
    files = {name.removeprefix(prefix): body for name, body in templates.items() if name.startswith(prefix)}
    manifest = json.loads(files["manifest.json"])
    manifest.update(id=package.identifier, title=_title(draft, package))
    manifest["passport"]["purpose"] = " ".join(draft.brief.split())[:240] or manifest["passport"]["purpose"]
    files["manifest.json"] = _json(manifest)
    files["README.md"] = "# " + manifest["title"] + "\n\n" + local((
        "Шаблон научного метода и контрольный пример. Перед применением задайте алгоритм, "
        "проверьте ожидаемые значения и уточните паспорт метода. Шаги сборки есть в общем README комплекта.\n",
        "Scientific method scaffold and test case. Define the algorithm, verify the expected values and "
        "complete the method passport before using it. See the kit README for build instructions.\n"), draft.language)
    return {package.folder + "/" + name: body for name, body in files.items()}


def _sdk_source(name):
    module = import_module("." + name, __package__)
    source = module.__spec__.loader.get_source(module.__name__)
    if source is None:
        raise ValueError(f"Исходник инструмента SDK {name} недоступен.")
    return source


def _scientific_tools():
    files = {f"Scientific/{name}.py": _sdk_source(name)
             for name in ("sci_builder", "sci_trust", "sci_package", "sci_contracts")}
    files["Scientific/__init__.py"] = '"""Portable scientific package tools."""\n'
    return files


def _layout_contract():
    from . import ui_schema
    return {"version": 1, "start": ["series", "signal", "trend"], "scale": ["auto", "linear", "log"],
            "group": ["kind", "sample", "time", "state", "tag"], "sidebar": ["left", "right"],
            "sizes": {"order": ["project", "analysis", "parameters"], "min": [150, 475, 245], "max": [520, 4096, 590]},
            "toolbar": {g["id"]: g["items"] for g in ui_schema.TOOLBAR},
            "menus": {key: commands for key, _, _, commands in ui_schema.MENUS},
            "review": ui_schema.REVIEW,
            "reports": {"limit": 8, "title": {"ru": "Сводка", "en": "Summary"},
                        "menus": ["process", "view"], "toolbar": ["files", "analysis", "tools"],
                        "columns": ui_schema.REPORT_FIELDS}}


def _data_parts(draft, package, *, wheels=True):
    body = _json(_recipe(draft, package))
    doc = recipes.parse(body.encode())
    metadata = _release_metadata(package, doc)
    files = {"plugin.json": body, "update.json": _json(metadata)}
    if package.kind == "processing":
        examples = []
        for method in doc["methods"]:
            values = [2, 8, 3] if method == "background" else [8, 9, 10, 9, 7, 300, 9, 10, 8, 7, 9]
            examples.append(dict(method=method, values=values, expected=recipes.calculate(doc, method, values)))
        files["examples.json"] = _json(examples)
    elif package.kind == "layout":
        files["layout-contract.json"] = _json(_layout_contract())
    elif package.kind == "guide":
        files["guide-steps.json"] = _json(sorted(recipes.GUIDE_STEPS))
    result = {f"{package.folder}/{name}": value for name, value in files.items()}
    if wheels:
        filename, blob, _ = recipe_wheel.build("plugin:" + package.identifier, metadata["version"], body.encode())
        result["dist/" + filename] = blob
    if package.kind == "shell":
        result.update(_renderer(package.identifier))
    return result


def _release_metadata(package, doc):
    return dict(id=package.identifier, version="1.0.0", name=doc["title"], summary=doc["description"],
                host=components.RUNNING.get("shell") or components.APP["version"])


def _renderer(identifier):
    # The data pack and distribution have the same entry point ID.
    module = identifier.replace("-", "_") + "_renderer"
    spec = f"""[build-system]
requires = ["setuptools>=61"]
build-backend = "setuptools.build_meta"

[project]
name = "{identifier}-renderer"
version = "1.0.0"
requires-python = ">=3.11"

[project.entry-points."ablate.desktop.v1"]
{identifier} = "{module}:launch"

[tool.setuptools]
py-modules = ["{module}"]
"""
    return {"renderer/pyproject.toml": spec, "renderer/" + module + ".py": _RENDERER}


_RENDERER = '''"""A text frontend that calls the Ablate application contract."""
import tkinter as tk
from tkinter import filedialog, messagebox
from tkinter.scrolledtext import ScrolledText

from laicp.desktop_api import FrontendCapabilities
from laicp.project_io import project_input
from laicp.session import Session


def launch(app):
    app.negotiate(FrontendCapabilities(plots=False, tables=False))
    if app.paths:
        app.shell.session = project_input(app.paths).load()
    root = tk.Tk()
    root.title("Ablate")
    viewer = ScrolledText(root, width=86, height=28, wrap="none")
    viewer.pack(fill="both", expand=True)
    bar = tk.Frame(root)
    bar.pack(fill="x")

    def show(state):
        viewer.configure(state="normal")
        viewer.delete("1.0", "end")
        viewer.insert("end", state.get("name", "Ablate") + "\\n")
        if state["count"]:
            result = app.dispatch("signal_data")
            viewer.insert("end", result["text"])
        viewer.configure(state="disabled")

    def step(delta):
        state = app.snapshot().changes
        if state["count"]:
            index = (state["index"] + delta) % state["count"]
            app.dispatch("select_measurement", index=index)
            show(app.snapshot().changes)

    def open_project():
        path = filedialog.askopenfilename(parent=root, filetypes=[("Ablate project", "*.acf *.ablate")])
        if path:
            try:
                app.shell.session = project_input([path]).load()
            except (OSError, ValueError) as exc:
                messagebox.showerror("Ablate", str(exc), parent=root)
                return
            app.index = 0
            show(app.snapshot().changes)

    def demo():
        app.shell.session = Session.demo()
        app.index = 0
        show(app.snapshot().changes)

    tk.Button(bar, text="Open…", command=open_project).pack(side="left")
    tk.Button(bar, text="Demo", command=demo).pack(side="left")
    tk.Button(bar, text="Previous", command=lambda: step(-1)).pack(side="left")
    tk.Button(bar, text="Next", command=lambda: step(1)).pack(side="left")
    tk.Button(bar, text="Close", command=root.destroy).pack(side="right")
    show(app.snapshot().changes)
    root.mainloop()
    return 0
'''


def _sdk_files(draft, context, *, wheels):
    from .application_contract import documents
    from .application_examples import MEMBER, create
    from .sdk_check import INVENTORY

    env = context.environment
    ui = context.interface["children"][0]["ui"]
    contract, state = documents(ui, env["application_api"], env["ablate"])
    files = {"README.md": instructions(draft, context), "AI_PROMPT.md": _prompt(draft.language),
             "environment.json": _json(env), "interface.json": _json(context.interface),
             "application-contract.json": _json(contract), "state-schema.json": _json(state),
             MEMBER: _json(create(ui, contract, draft.language)),
             "verify_sdk.py": _sdk_source("sdk_check"),
             "_ablate_sdk/__init__.py": '"""Portable Ablate SDK validators."""\n'}
    files.update({f"_ablate_sdk/{name}.py": _sdk_source(name) for name in
                  ("application_contract", "application_examples", "frontend", "recipes", "ui_schema", "wheel_record")})
    scientific = any(package.scientific for package in draft.packages)
    if scientific:
        files.update(_scientific_tools())
    templates = sci_contracts.starter_files() if scientific else {}
    for package in draft.packages:
        files.update(_scientific_parts(draft, package, templates)
                     if package.scientific else _data_parts(draft, package, wheels=wheels))
    files["project.json"] = _json(dict(format="ablate.plugin-authoring/1", ablate=env["ablate"],
                                      application_api=env["application_api"], plugin_api=env["plugin_api"],
                                      title=draft.title, id=draft.identifier, goal=draft.brief,
                                      packages=[dict(id=p.identifier, kind=p.kind, folder=p.folder,
                                                     features=[feature.key for feature in p.features],
                                                     permissions=p.permissions) for p in draft.packages]))
    files[INVENTORY] = _json(dict(format="ablate.sdk-files/1", edition="zip" if wheels else "txt", files=sorted(files)))
    return files


SDK_FORMATS = {"zip": "ZIP", "txt": "TXT"}
SDK_FORMAT_LABEL = ("Формат SDK", "SDK format")


def sdk(draft, context=None, *, format="zip"):
    """Use one SDK snapshot for the archive and the text edition."""
    if format not in SDK_FORMATS:
        raise ValueError("Выберите формат SDK · ZIP или TXT.")
    files = _sdk_files(draft, context or capture(), wheels=format == "zip")
    if format == "txt":
        sections = [local((
            "Комплект SDK Ablate\nКаждый раздел начинается именем файла. Текст под именем — содержимое файла. "
            "Готовые WHL доступны в формате ZIP.\n",
            "Ablate SDK\nEach section starts with a file path followed by its content. "
            "Prebuilt wheels are available in the ZIP edition.\n"), draft.language)]
        for name in ("AI_PROMPT.md", "project.json", "README.md", "environment.json", "application-contract.json",
                     "state-schema.json", "application-examples.json", "interface.json"):
            sections.append(f"===== {name} =====\n{files.pop(name).rstrip()}")
        sections.extend(f"===== {name} =====\n{content.rstrip()}" for name, content in sorted(files.items()))
        return ("\n\n".join(sections) + "\n").encode("utf-8")
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for name, content in sorted(files.items()):
            archive.writestr(name, content.encode("utf-8") if isinstance(content, str) else content)
    return output.getvalue()


def _prompt(lang):
    return local((
        "# Запрос для ИИ\n\n"
        "Прочитай project.json и README.md из этого SDK. Сверь среду с environment.json. "
        "Проверь команды и события по application-contract.json и state-schema.json, а разметку по interface.json. "
        "В application-examples.json есть запускаемые запросы, ответы и события для всех команд. "
        "Предложи реализацию выбранных функций в перечисленных папках. "
        "Используй приложенные контракты и примеры. Если назначение метода или нужные единицы не ясны, уточни их у автора.\n\n"
        "- Сохрани ID пакетов, форматы JSON и имена параметров. Для пакетов данных редактируй plugin.json. "
        "Для научных методов добавь расчёт с объявленным входом и выходом.\n"
        "- Добавь контрольные примеры с ожидаемыми значениями и опиши, как повторить проверку.\n"
        "- Для плагина разметки используй существующие команды и столбцы. Для новой оболочки работай через контракт приложения.\n"
        "- Верни исходники по путям, указания по сборке и список необходимых разрешений. "
        "Подпись и установка пакетов выполняются автором локально.\n",
        "# AI prompt\n\n"
        "Read project.json and README.md in this SDK. Check the environment against environment.json. "
        "Use application-contract.json and state-schema.json for commands and events, and interface.json for layout. "
        "Use application-examples.json for runnable requests, responses and events for every command. "
        "Implement the selected features in the listed folders. "
        "Use the included contracts and fixtures. Ask the author about any missing scientific goal or units.\n\n"
        "- Keep package IDs, JSON formats and parameter names. Edit plugin.json for data packs. "
        "Implement the declared inputs and outputs for scientific methods.\n"
        "- Add test cases with expected values and describe how to reproduce the check.\n"
        "- Use existing actions and columns for layout plugins. Use the application contract for a new frontend.\n"
        "- Return source files by path, build steps and required permissions. The author signs and installs packages locally.\n"), lang)


def build_recipe(source, destination):
    """Build an updated wheel from the same documents used in a plugin catalog."""
    source = Path(source)
    if source.name != "plugin.json":
        raise ValueError("Выберите файл plugin.json из комплекта.")
    with source.with_name("update.json").open("rb") as stream:
        metadata = recipes._decode(stream.read(8193), 8192)
    if type(metadata) is not dict or not {"id", "version"} <= metadata.keys():
        raise ValueError("В update.json нужны id и version.")
    _validate_id(metadata["id"])
    if type(metadata["version"]) is not str:
        raise ValueError("Укажите строку версии в формате 1.0.0.")
    with source.open("rb") as stream:
        data = stream.read(recipes.MAX_LANGUAGE_BYTES + 1)
    name, blob, _ = recipe_wheel.build("plugin:" + metadata["id"], metadata["version"], data)
    folder = Path(destination)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    with path.open("xb") as stream:
        stream.write(blob)
    return path

