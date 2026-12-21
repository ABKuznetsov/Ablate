"""Ablate UI vocabulary, independent of Python UI toolkits. Export with jsonui --layout."""
from copy import deepcopy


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
    _action("regions", "Области", "Regions", "timeline", "Ctrl+R"),
    _action("calibration", "Стандарты…", "Standards…", "cal", short=("Стандарты", "Standards")),
    _action("results", "Результаты измерения…", "Measurement results…", "table", "Ctrl+T",
            short=("Результаты", "Results")),
    _action("element_patterns", "Анализ по элементам…", "Element plots…", "profile",
            short=("Анализ", "Analysis")),
    _action("shortcuts", "Горячие клавиши…", "Keyboard shortcuts…", "keyboard",
            short=("Горячие клавиши", "Shortcuts"), when="always"),
    _action("search", "Поиск команд…", "Find command…", "search", "Ctrl+Shift+F", when="always", compact=True),
    _action("periodic", "Таблица Менделеева с изотопами", "Periodic table with isotopes", "periodic",
            short=("Элементы", "Elements"), when="always", feature="ui.periodic"),
    _action("plugins", "Центр плагинов…", "Plugin Center…", "plugins", short=("Плагины", "Plugins"), when="always"),
    _action("settings", "Настройки…", "Settings…", "settings", "Ctrl+,", short=("Настройки", "Settings"), when="always"),
    _action("panels", "Размеры панелей…", "Panel sizes…", "panels", short=("Размеры панелей", "Panel sizes")),
    _action("help", "Методы расчёта", "Calculation methods", "help", "F1", short=("Справка", "Help"), when="always"),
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
    dict(id="analysis", side="left", items=["undo", "redo", "regions", "calibration", "results", "element_patterns"]),
    dict(id="tools", side="right", items=["shortcuts", "periodic", "plugins", "settings", "panels", "help"]),
)
REVIEW = ["overview", "protocol", "quality"]
MENUS = (
    ("file", "Файл", "File", ["new", "open", "save", "save_as", "optimize_project", "import", "import_iolite", "settings", "exit"]),
    ("process", "Обработка", "Processing",
     ["undo", "redo", "measurement", "processing", "protocol", "quality", "overview", "history",
      "comparison", "profile", "fft", "drift", "integrate_series", "standards_read", "calibration",
      "longerich", "detection", "stability", "bind_standards"]),
    ("view", "Вид", "View", ["search", "shortcuts", "toggle_sidebar", "regions", "results", "element_patterns", "series_results", "panels"]),
    ("export", "Экспорт", "Export", ["xlsx", "origin", "iolite_xlsx", "csv", "profile_csv",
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
    return deepcopy(dict(version=1, actions=commands, groups=list(TOOLBAR), review=REVIEW, menus=menus))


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


def availability(session, features=()):
    """A portable state snapshot. Enabling a widget never grants a plugin permission."""
    state = dict(always=True, data=bool(session.analysis.items), undo=session.history.can_undo,
                 redo=session.history.can_redo)
    return {item["id"]: dict(enabled=state[item["when"]],
                              visible="feature" not in item or item["feature"] in features)
            for item in _ACTIONS}


def render_groups(spec, create_group, create_button):
    """Minimal adapter protocol used by both desktop shells. No imports or eval from the document."""
    rendered = {}
    for group in spec["groups"]:
        container = create_group(group)
        for key in group["items"]:
            rendered[key] = create_button(container, spec["actions"][key])
    return rendered
