"""Ordered, JSON-compatible chart controls shared by desktop renderers."""
from dataclasses import dataclass


@dataclass(frozen=True)
class InitialView:
    index: int
    mode: str
    log: bool
    channels: tuple
    active: str


def initial_view(a, defaults, scale="auto", start="signal"):
    index = next((i for i, item in enumerate(a.items) if item.get("role", "sample") == "sample"), 0)
    channels = tuple(a.trace(index)["channels"]) if a.items else ()
    scale = defaults.get("scale", scale)
    log = scale == "log" or (scale == "auto" and len(channels) > 8)
    active = "Cr52" if "Cr52" in channels[:8] else next(iter(channels), "")
    return InitialView(index, defaults.get("start", start), log, channels[:8], active)


@dataclass(frozen=True)
class Tab:
    id: str
    ru: str
    en: str
    icon: str


CHART_TABS = (
    Tab("series", "Серия", "Series", "timeline"),
    Tab("signal", "Сигнал", "Signal", "signal"),
    Tab("trend", "Тренд", "Trend", "profile"),
)

SERIES_LAYERS = (
    ("curves", "Кривые каналов", "Channel curves"),
    ("measurements", "Названия измерений", "Measurement labels"),
    ("regions", "Интервалы и исключения", "Intervals and exclusions"),
    ("baseline", "Линии фона", "Baseline fits"),
)
SERIES_PRELOAD = "Полный прогрев серии (эксперимент)", "Full Series Preload (experimental)"


def _control(key, kind, ru, en, *, icon="", compact=None):
    item = {"id": key, "kind": kind, "label": {"ru": ru, "en": en}}
    if icon:
        item["icon"] = icon
    if compact:
        item["short"] = dict(zip(("ru", "en"), compact))
    return item


_ROWS = {
    "tabs": [_control(tab.id, "tab", tab.ru, tab.en, icon=tab.icon) for tab in CHART_TABS],
    "tools": [
        _control("series_layers", "menu", "Слои", "Layers"),
        _control("all_backgrounds", "check", "Все фоны", "All backgrounds", compact=("Фон", "Baseline")),
        _control("heatmap", "check", "Тепловая карта", "Heatmap", compact=("Теплокарта", "Heatmap")),
        _control("separate", "check", "По каналам", "By channel"),
        _control("log_y", "check", "Лог Y", "Log Y"),
        _control("zoom_out", "button", "Уменьшить", "Zoom out", icon="minus", compact=("−", "−")),
        _control("zoom_in", "button", "Увеличить", "Zoom in", icon="plus", compact=("+", "+")),
        _control("fit", "button", "Весь диапазон", "Full range", icon="fit", compact=("Вписать", "Fit")),
        _control("drift", "button", "Коррекция дрейфа", "Drift correction", icon="cal"),
    ],
    "channels": [
        _control("channels", "button", "Каналы…", "Channels…"),
        _control("channel_filter", "search", "Элемент, масса", "Element, mass"),
        _control("isotopes", "selection", "Изотопы", "Isotopes"),
        _control("all_channels", "button", "Все", "All"),
    ],
    "options": [
        _control("mode", "choice", "Величина", "Quantity"),
        _control("averaging", "label", "Усреднение", "Averaging"),
        _control("signal_average", "choice", "Скользящее среднее только на графике", "Plot moving average"),
        _control("periods", "choice", "Усреднение профиля и экспорта", "Profile and export averaging"),
        _control("axis", "choice", "Ось X", "X axis"),
        _control("compare", "button", "Сравнить…", "Compare…", icon="compare"),
        _control("heat_scale", "choice", "Шкала тепловой карты", "Heatmap scale"),
        _control("heat_key", "legend", "Цветовая шкала", "Color scale"),
    ],
    "trend": [
        _control("trend_channel", "choice", "Канал", "Channel"),
        _control("trend_role", "choice", "Роль", "Role"),
        _control("trend_kind", "choice", "Тип", "Type"),
        _control("trend_metric", "choice", "Нижний график тренда", "Lower trend plot"),
        _control("trend_group", "choice", "Материал эталона или внутренний стандарт",
                 "Reference material or internal standard"),
        _control("series_bg", "check", "Устойчивый фон", "Robust background"),
    ],
}
CHART = {"order": list(_ROWS), "rows": _ROWS, "tabs": [vars(tab).copy() for tab in CHART_TABS]}
_CONTROLS = {item["id"]: item for row in _ROWS.values() for item in row}


def caption(key, lang="ru", *, compact=False):
    item = _CONTROLS[key]
    return (item.get("short", item["label"]) if compact else item["label"])[lang]


def icon_name(key):
    return _CONTROLS[key]["icon"]


def ordered_ids(group, widgets):
    return [item["id"] for item in _ROWS[group] if item["id"] in widgets]


def ordered(group, widgets):
    """Keep the schema order for the controls supported by a renderer."""
    return [widgets[key] for key in ordered_ids(group, widgets)]
