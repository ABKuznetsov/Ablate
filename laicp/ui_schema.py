"""Ablate UI vocabulary, independent of Python UI toolkits. Export with jsonui --layout."""
from copy import deepcopy
from contextlib import contextmanager
from contextvars import ContextVar


_layouts = ContextVar("ablate_layouts", default=())
# Preserve the command used by workflows written for the former bundled layout.
SERIES_SUMMARY = "report.layout-series.summary"
REPORT_FIELDS = {
    "number": ("№", "#"), "name": ("Измерение", "Measurement"), "source": ("Файл", "Source"),
    "kind": ("Тип", "Type"), "channels": ("Каналы", "Channels"), "state": ("Состояние", "State"),
    "bg": ("Фон, с", "Background, s"), "signal": ("Сигнал, с", "Signal, s"),
    "points": ("Отсчёты сигнала", "Signal readings"), "masks": ("Исключения", "Excluded ranges"),
}


@contextmanager
def use_layouts(layouts):
    """Keep the selected layout local to this launch, including safe-mode recovery."""
    token = _layouts.set(tuple(layouts))
    try:
        yield
    finally:
        _layouts.reset(token)


def _label(ru, en):
    return {"ru": ru, "en": en}


def _action(key, ru, en, icon="", hotkey="", *, short=None, when="data", kind="button",
            primary=False, feature="", compact=False):
    item = dict(id=key, kind=kind, label=_label(ru, en), icon=icon, shortcut=hotkey,
                when=when, compact=compact)
    if short:
        item["short"] = _label(*short)
    if primary:
        item["primary"] = True
    if feature:
        item["feature"] = feature
    return item


# An action can appear in any number of slots. Bind to its id, never to translated text.
_ACTIONS = (
    _action("new", "Новый проект", "New project", hotkey="Ctrl+N", when="always"),
    _action("toggle_sidebar", "Список измерений", "Measurements", "hide_left", "Ctrl+B", compact=True),
    _action("open", "Открыть проект…", "Open project…", "folder", "Ctrl+O", short=("Открыть", "Open"), when="always"),
    _action("save", "Сохранить", "Save", "save", "Ctrl+S", when="always"),
    _action("save_as", "Сохранить как…", "Save as…", "save", "Ctrl+Shift+S", when="always"),
    _action("optimize_project", "Оптимизировать проект…", "Optimize project…"),
    _action("import", "Импортировать измерения…", "Import measurements…", "upload", "Ctrl+I",
            short=("Импорт", "Import"), primary=True, when="always"),
    _action("import_iolite", "Импорт Iolite · RAR, ZIP, PXP…", "Import Iolite · RAR, ZIP, PXP…", when="always"),
    _action("export", "Экспорт", "Export", "download", kind="menu"),
    _action("exit", "Выход", "Quit", hotkey="Ctrl+Q", when="always"),
    _action("undo", "Отменить", "Undo", "undo", "Ctrl+Z", when="undo", compact=True),
    _action("redo", "Повторить", "Redo", "redo", "Ctrl+Y", when="redo", compact=True),
    _action("copy_intervals", "Скопировать интервалы", "Copy intervals"),
    _action("paste_intervals", "Вставить интервалы", "Paste intervals"),
    _action("view_series", "Серия", "Series"),
    _action("view_signal", "Сигнал", "Signal"),
    _action("view_trend", "Тренд", "Trend"),
    _action("view_gallery", "Галерея измерений", "Measurement gallery"),
    _action("heatmap", "Тепловая карта", "Heatmap"),
    _action("split_channels", "Разделить или наложить каналы", "Separate or overlay channels", hotkey="Ctrl+L"),
    _action("fit_plot", "Сбросить масштаб и сдвиг", "Reset zoom and pan", hotkey="Ctrl+0"),
    _action("regions", "Области", "Regions", "timeline", "Ctrl+R"),
    _action("calibration", "Стандарты…", "Standards…", "cal", short=("Стандарты", "Standards")),
    _action("results", "Результаты измерения…", "Measurement results…", "table", "Ctrl+T",
            short=("Результаты", "Results")),
    _action("element_patterns", "Анализ по элементам…", "Element plots…", "profile",
            short=("Анализ", "Analysis")),
    dict(_action(SERIES_SUMMARY, "Сводка серии…", "Series summary…", "table"),
         report=dict(columns=["number", "name", "kind", "channels", "bg", "signal", "points", "masks", "state"])),
    _action("shortcuts", "Горячие клавиши…", "Keyboard shortcuts…", "keyboard",
            short=("Горячие клавиши", "Shortcuts"), when="always"),
    _action("search", "Поиск команд…", "Find command…", "search", "Ctrl+Shift+F", when="always", compact=True),
    _action("periodic", "Таблица Менделеева с изотопами", "Periodic table with isotopes", "periodic",
            short=("Элементы", "Elements"), when="always", feature="ui.periodic"),
    _action("plugins", "Центр плагинов…", "Plugin Center…", "plugins", short=("Плагины", "Plugins"), when="always"),
    _action("settings", "Настройки…", "Settings…", "settings", "Ctrl+,", short=("Настройки", "Settings"), when="always"),
    _action("panels", "Размеры панелей…", "Panel sizes…", "panels", short=("Размеры панелей", "Panel sizes")),
    _action("help", "Справочник Ablate", "Ablate handbook", "help", "F1", short=("Справка", "Help"), when="always"),
    _action("demo", "Демонстрационный режим", "Demo mode", when="always"),
    _action("updates", "Проверить обновления…", "Check for updates…", when="always"),
    _action("about", "О программе…", "About…", when="always"),
    _action("measurement", "Параметры измерения…", "Measurement properties…", hotkey="Ctrl+M"),
    _action("processing", "Обработка сигнала", "Signal processing", "sliders", "Ctrl+Shift+O"),
    _action("protocol", "Методика…", "Method…", "cal"),
    _action("quality", "Контрольные карты · QA/QC…", "Control charts · QA/QC…", "profile", short=("QA/QC…", "QA/QC…")),
    _action("overview", "Матрица качества…", "Quality matrix…", "search", short=("Проверка…", "Check…")),
    _action("history", "История обработки…", "Processing history…"),
    _action("comparison", "Сравнить измерения…", "Compare measurements…"),
    _action("profile", "Профиль…", "Profile…", "profile", "Ctrl+J"),
    _action("fft", "Спектр Фурье…", "Fourier spectrum…", hotkey="Ctrl+F"),
    _action("drift", "Коррекция дрейфа…", "Drift correction…", hotkey="Ctrl+D"),
    _action("integrate_series", "Интегрирование серии…", "Series integration…", hotkey="Ctrl+G"),
    _action("standards_read", "Библиотека эталонов…", "Reference materials…", hotkey="Ctrl+Shift+K", when="always"),
    _action("longerich", "Концентрации · Longerich (1996)…", "Concentrations · Longerich (1996)…"),
    _action("detection", "Пределы обнаружения…", "Detection limits…"),
    _action("stability", "Стабильность каналов…", "Channel stability…"),
    _action("bind_standards", "Привязка эталонов…", "Assign standards…", hotkey="Ctrl+K"),
    _action("series_results", "Итоговая таблица", "Series results", "table"),
    _action("xlsx", "Вся серия · Excel", "Series · Excel", hotkey="Ctrl+E"),
    _action("csv", "Результаты серии · CSV", "Series results · CSV"),
    _action("plotbook", "Отчёт PlotBook (.pbf)…", "PlotBook report (.pbf)…"),
    _action("origin", "OriginPro · данные и графики…", "OriginPro · data and plots…"),
    _action("iolite_xlsx", "Исходные таблицы Iolite · Excel", "Original Iolite tables · Excel"),
    _action("profile_csv", "Выбранный профиль · CSV", "Selected profile · CSV"),
    _action("drift_csv", "Тренды до и после · CSV", "Trends before and after · CSV"),
    _action("pairs_csv", "Оценки по парам стандартов · CSV", "Estimates by standard pair · CSV"),
    _action("fft_csv", "Спектр выбранного канала · CSV", "Selected channel spectrum · CSV"),
    _action("figure", "Рисунок для статьи…", "Publication figure…", hotkey="Ctrl+P"),
)

TOOLBAR = (
    dict(id="files", side="left", items=["toggle_sidebar", "open", "save", "import", "export"]),
    dict(id="analysis", side="left", items=["regions", "calibration", "undo", "redo", "results", "element_patterns",
                                          SERIES_SUMMARY]),
    dict(id="tools", side="right", items=["shortcuts", "periodic", "plugins", "settings", "panels", "help"]),
)
REVIEW = ["overview", "protocol", "quality"]
MENUS = (
    ("file", "Файл", "File", ["new", "open", "save", "save_as", "optimize_project", "import", "import_iolite", "settings", "exit"]),
    ("process", "Обработка", "Processing",
     ["undo", "redo", "measurement", "processing", "protocol", "quality", "overview", "history",
      "comparison", "profile", "fft", "drift", "integrate_series", "standards_read", "calibration",
      "longerich", "detection", "stability", "bind_standards", "copy_intervals", "paste_intervals"]),
    ("view", "Вид", "View", ["search", "shortcuts", "toggle_sidebar", "regions", "results", "element_patterns", "series_results",
                               SERIES_SUMMARY, "panels",
                               "view_series", "view_signal", "view_trend", "view_gallery", "heatmap", "split_channels", "fit_plot"]),
    ("export", "Экспорт", "Export", ["xlsx", "plotbook", "origin", "iolite_xlsx", "csv", "profile_csv",
                                  "drift_csv", "pairs_csv", "fft_csv", "figure"]),
    ("plugins", "Плагины", "Plugins", ["plugins"]),
    ("help", "Справка", "Help", ["help", "demo", "about", "updates"]),
)
INSPECTOR = [
    dict(id="intervals", label=_label("Интервалы", "Intervals")),
    dict(id="processing", label=_label("Обработка", "Processing")),
    dict(id="guide", label=_label("Гид", "Guide"), feature="ui.guide"),
]
COMMAND_IDS = tuple(x["id"] for x in _ACTIONS)


def validate_layout(layout):
    """A layout may reorder existing controls, never replace commands or callbacks."""
    valid = {"version", "sizes", "sidebar", "toolbar", "menus", "menu_order", "review",
             "start", "scale", "group", "reports"}
    if (type(layout) is not dict or set(layout) - valid or len(layout) < 2
            or type(layout.get("version")) is not int or layout["version"] != 1):
        raise ValueError("Ожидается описание интерфейса версии 1.")
    if (layout.get("start", "signal") not in ("series", "signal", "trend")
            or layout.get("sidebar", "left") not in ("left", "right")
            or layout.get("scale", "auto") not in ("auto", "linear", "log")
            or layout.get("group", "kind") not in ("kind", "sample", "time", "state", "tag")):
        raise ValueError("Неизвестный режим графика, шкалы или группировки.")
    if "sizes" in layout:
        sizes = layout["sizes"]
        if (type(sizes) is not list or len(sizes) != 3 or
                any(type(v) is not int or not lo <= v <= hi for v, lo, hi in
                    zip(sizes, (150, 475, 245), (520, 4096, 590)))):
            raise ValueError("Проверьте размеры трёх панелей.")

    def check_order(order, choices):
        if (type(order) is not list or not order or any(type(k) is not str or k not in choices for k in order)
                or len(set(order)) != len(order)):
            raise ValueError("Проверьте порядок команд и панелей. Повторения недопустимы.")

    menus = {key: items for key, _, _, items in MENUS}
    for name, options in (("toolbar", {g["id"]: g["items"] for g in TOOLBAR}), ("menus", menus)):
        groups = layout.get(name, {})
        if type(groups) is not dict or set(groups) - options.keys():
            raise ValueError("Неизвестная группа команд.")
        for key, order in groups.items():
            check_order(order, options[key])
    if "menu_order" in layout:
        check_order(layout["menu_order"], menus)
    if "review" in layout:
        check_order(layout["review"], REVIEW)
    reports = layout.get("reports", {})
    if type(reports) is not dict or len(reports) > 8:
        raise ValueError("Можно описать до восьми таблиц в одном пакете.")
    for key, spec in reports.items():
        if (not isinstance(key, str) or not key.isascii() or not key.isidentifier() or len(key) > 40 or type(spec) is not dict
                or set(spec) - {"toolbar"} != {"title", "menu", "columns"} or spec["menu"] not in ("process", "view")
                or spec.get("toolbar") not in (None, "files", "analysis", "tools")
                or type(spec["title"]) is not dict or set(spec["title"]) != {"ru", "en"}
                or any(type(t) is not str or not 1 <= len(t) <= 64 or t.strip() != t
                       or not t.isprintable() or "<" in t or "&" in t for t in spec["title"].values())):
            raise ValueError("Проверьте описание таблицы и её заголовки.")
        check_order(spec["columns"], REPORT_FIELDS)
    return layout


def enabled_layouts(manager):
    for key in sorted(manager.host.details):
        recipe = manager.host.details[key]
        if "layout" in recipe and manager.center.allowed(key, "ui.layout"):
            manager.host.verify(key)
            yield key, validate_layout(recipe["layout"])


def definition():
    """Return fresh JSON values, without plugin code, session data or callback names."""
    commands = {x["id"]: x for x in _ACTIONS}
    if len(commands) != len(_ACTIONS):
        raise ValueError("Duplicate command id")
    menus = [dict(id=k, label=_label(ru, en), items=ids) for k, ru, en, ids in MENUS]
    for group in [*TOOLBAR, *menus, dict(items=REVIEW)]:
        for key in group["items"]:
            if key not in commands:
                raise ValueError(f"Unknown command {key}")
    spec = deepcopy(dict(version=1, actions=commands, groups=list(TOOLBAR), review=REVIEW,
                         menus=menus, layouts=[], defaults={}))

    def reorder(items, order):
        # Older plugins keep new host commands in their original relative order.
        return order + [item for item in items if item not in order]

    for identifier, layout in _layouts.get():
        spec["layouts"].append(identifier)
        for key in ("sidebar", "sizes", "group", "start", "scale"):
            if key in layout:
                spec["defaults"][key] = deepcopy(layout[key])
        for field, groups in (("toolbar", spec["groups"]), ("menus", spec["menus"])):
            for group in groups:
                order = layout.get(field, {}).get(group["id"], [])
                group["items"] = reorder(group["items"], order)
        spec["review"] = reorder(spec["review"], layout.get("review", []))
        by_id = {m["id"]: m for m in spec["menus"]}
        spec["menus"] = [by_id[k] for k in reorder(by_id, layout.get("menu_order", []))]
        for key, table in layout.get("reports", {}).items():
            action_id = f"report.{identifier}.{key}"
            if action_id == SERIES_SUMMARY:
                continue
            action = _action(action_id, **table["title"], icon="table")
            action["report"] = dict(plugin=identifier, key=key, columns=list(table["columns"]))
            spec["actions"][action_id] = action
            by_id[table["menu"]]["items"].append(action_id)
            if table.get("toolbar"):
                group = next(g for g in spec["groups"] if g["id"] == table["toolbar"])
                group["items"].append(action_id)
    from .frontend import PARAMETER_TYPES, catalogue
    spec["types"] = deepcopy(PARAMETER_TYPES)
    spec["commands"] = catalogue(spec["actions"])
    from .help_model import interface
    spec["help"] = interface()
    return spec


def label(action, lang, *, short=False):
    key = "short" if short and "short" in action else "label"
    return action[key].get(lang, action[key]["en"])


def menu_shortcuts(spec, lang):
    """Bindings installed by the menu adapter, grouped in display order."""
    seen = set()
    for menu in spec["menus"]:
        for key in menu["items"]:
            action = spec["actions"][key]
            if key not in seen and action["shortcut"]:
                yield label(menu, lang), label(action, lang).rstrip("…"), action["shortcut"]
                seen.add(key)


def availability(session, features=(), *, spec=None, index=0, copied=False, read_only=False):
    """A portable state snapshot. Enabling a widget never grants a plugin permission."""
    spec = definition() if spec is None else spec
    items = session.analysis.items
    item = items[index] if items else None
    sample = bool(item and item.get("role") != "blank")
    marked = bool(item and not item.get("unmarked"))
    editable = sample and not session.intervals_locked(index)
    state = dict(always=True, data=bool(item), marked=marked, marked_sample=sample and marked,
                 undo=session.history.can_undo, redo=session.history.can_redo,
                 paste=editable and copied, editable=editable, multiple=len(items) > 1,
                 missing_interval=editable and not marked and (not item["bg"] or not item["signal"]))
    actions = {}
    for key, action in spec["actions"].items():
        actions[key] = dict(enabled=state[action["when"]],
                            visible="feature" not in action or action["feature"] in features)
    for key, command in spec["commands"].items():
        allowed = not read_only or command["permission"] != "edit"
        actions[key] = dict(visible=True, enabled=allowed and state[command["when"]])
    return actions


def render_groups(spec, create_group, create_button):
    """Minimal adapter protocol used by both desktop shells. No imports or eval from the document."""
    rendered = {}
    for group in spec["groups"]:
        container = create_group(group)
        for key in group["items"]:
            rendered[key] = create_button(container, spec["actions"][key])
    return rendered
