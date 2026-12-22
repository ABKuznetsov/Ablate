"""Shared publication settings and controls for the two element plot adapters."""
from dataclasses import asdict, dataclass
import json
from math import isfinite
from tempfile import NamedTemporaryFile
from pathlib import Path


@dataclass(frozen=True)
class Style:
    height: int = 125
    font: str = "Arial"
    size: int = 10
    heading: int = 13
    axis_size: int = 11
    axis_width: float = .8
    frame: bool = True
    grid_x: bool = False
    grid_y: bool = False
    minor_y: bool = False
    grid_style: str = "dash"
    rotation: str = "auto"
    x_format: str = "element"
    x_stride: int = 1
    y_notation: str = "power"
    y_min: str = ""
    y_max: str = ""
    x_label: str = ""
    y_label: str = ""
    stroke: float = 1.2
    connect: str = "solid"
    marker: float = 5.5
    error_bars: bool = False
    show_rsd: bool = False
    legend_frame: bool = True
    dpi: int = 600
    language: str = "auto"


DEFAULTS = dict(asdict(Style()), width=180, title="", log=False, iso=False, legend="outside", legend_size=100)


def defaults():
    from .graph_options import load
    return dict(DEFAULTS, y_notation=load()["y_notation"])


RANGES = dict(width=(70, 350, 1), height=(50, 300, 1), size=(5, 24, 1), heading=(6, 32, 1),
              axis_size=(5, 26, 1), axis_width=(.2, 4., .1), stroke=(.2, 6., .1), marker=(0., 18., .5),
              x_stride=(1, 50, 1))
PRESETS = {
    "paper": ("Статья · 2 колонки", "Paper · 2 columns", {}),
    "single": ("Статья · 1 колонка", "Paper · 1 column",
               dict(width=85, height=70, size=7, heading=9, axis_size=8, axis_width=.6, stroke=.8, marker=3.5)),
    "report": ("Отчёт", "Report", dict(width=150, height=110, font="Calibri", grid_y=True)),
    "slides": ("Презентация · 16:9", "Slides · 16:9",
               dict(width=240, height=135, size=14, heading=20, axis_size=16, stroke=2., marker=8.,
                    axis_width=1., frame=False, grid_y=True, legend_frame=False, dpi=300)),
    "square": ("Квадрат", "Square", dict(width=140, height=140, grid_y=True)),
}
# Omit titles, ranges, scale, legend position and all data choices from reusable formats.
REUSABLE = tuple(k for k in DEFAULTS if k not in
                 ("language", "x_label", "y_label", "title", "y_min", "y_max", "log", "iso", "legend"))


def options(t):
    from .graph_options import FORMATS
    from .element_patterns import PLACEMENTS, SIZES
    fonts = ("Arial", "Times New Roman", "Segoe UI", "Calibri", "Verdana", "Georgia", "Courier New")
    strokes = {"solid": t("Сплошная", "Solid"), "dash": t("Штриховая", "Dashed"),
               "dot": t("Точечная", "Dotted")}
    return dict(language={"auto": t("Как в программе", "Same as app"), "ru": "Русский", "en": "English"},
                font={k:k for k in fonts}, legend={k:t(*v) for k,v in PLACEMENTS.items()}, legend_size=SIZES,
                rotation={"auto": t("Авто", "Auto"), "flat": "0°", "vertical": "90°"},
                x_format={"element": t("Элементы", "Elements"), "isotope": t("Изотопы", "Isotopes"),
                          "mass": t("Массовые числа", "Mass numbers")},
                y_notation=FORMATS,
                connect={**strokes, "none":t("Только маркеры", "Markers only")}, grid_style=strokes,
                dpi={n:str(n) for n in (150,300,600)})


def pages(t):
    return [
        (t("Формат", "Format"), [
            (t("Размер рисунка", "Figure size"), [
                ("width", t("Ширина, мм", "Width, mm")), ("height", t("Высота, мм", "Height, mm")),
                ("dpi", "PNG, dpi")]),
            (t("Текст", "Text"), [
                ("language", t("Язык рисунка", "Figure language")),
                ("title", t("Заголовок рисунка", "Figure title")),
                ("font", t("Шрифт", "Font")), ("size", t("Деления, пт", "Tick labels, pt")),
                ("axis_size", t("Подписи осей, пт", "Axis titles, pt")),
                ("heading", t("Заголовок, пт", "Title, pt"))])]),
        (t("Оси", "Axes"), [
            (t("Ось X", "X axis"), [
                ("x_label", t("Подпись оси X", "X axis title")), ("rotation", t("Наклон", "Rotation")),
                ("x_format", t("Подписи X", "X labels")), ("x_stride", t("Шаг подписей X", "X label interval"))]),
            (t("Ось Y", "Y axis"), [
                ("y_label", t("Подпись Y · по данным", "Y axis title · automatic")), ("log", t("Логарифмическая шкала", "Log scale")),
                ("y_notation", t("Формат чисел", "Number format")),
                ("y_min", t("Минимум", "Minimum")), ("y_max", t("Максимум", "Maximum"))]),
            (t("Рамка и сетка", "Frame and grid"), [
                ("frame", t("Рамка со всех сторон", "Full frame")),
                ("axis_width", t("Толщина осей, пт", "Axis width, pt")),
                ("grid_x", t("Вертикальная сетка", "Vertical grid")),
                ("grid_y", t("Горизонтальная сетка", "Horizontal grid")),
                ("minor_y", t("Промежуточная сетка Y", "Minor Y grid")),
                ("grid_style", t("Линии сетки", "Grid lines"))])]),
        (t("Линии", "Lines"), [
            (t("Ряды данных", "Data series"), [
                ("connect", t("Линия", "Line")), ("stroke", t("Толщина, пт", "Width, pt")),
                ("marker", t("Маркер, пт", "Marker, pt"))]),
            (t("Статистика", "Statistics"), [
                ("error_bars", t("Интервалы ошибок · 2SE или 2u", "Error bars · 2SE or 2u")),
                ("show_rsd", t("Подписать RSD, %", "Label RSD, %"))]),
            (t("Легенда", "Legend"), [
                ("legend", t("Положение", "Position")), ("legend_size", t("Масштаб", "Scale")),
                ("legend_frame", t("Рамка легенды", "Legend border"))])])
    ]


def style(values):
    return Style(**{k: values[k] for k in Style.__dataclass_fields__})


def preset(name, custom):
    if name == "saved":
        return custom
    values = {**defaults(), **PRESETS[name][2]}
    return {k: values[k] for k in REUSABLE}


def preset_names(t, custom):
    labels = {k: t(ru,en) for k,(ru,en,_) in PRESETS.items()}
    if custom:
        labels["saved"] = t("Мой формат", "My format")
    labels["custom"] = t("Свой формат", "Custom")
    return labels


def matching(values, custom):
    for name in (["saved"] if custom else []) + list(PRESETS):
        if all(values[k] == v for k,v in preset(name, custom).items()):
            return name
    return "custom"


def _file():
    from .shell_plugins import _profile
    return _profile() / "element-format.json"


def load():
    try:
        values = json.loads(_file().read_text(encoding="utf-8"))
        choices = options(lambda ru,en:en)
        for k in REUSABLE:
            if k not in values:
                values[k] = DEFAULTS[k]
            v = values[k]
            if type(v) is not type(DEFAULTS[k]) or k in choices and v not in choices[k]:
                return None
            if k in RANGES and not RANGES[k][0] <= v <= RANGES[k][1]:
                return None
        return {k:values[k] for k in REUSABLE}
    except (OSError, KeyError, ValueError, TypeError):
        return None


def save(values):
    dest = _file()
    dest.parent.mkdir(parents=True, exist_ok=True)
    data = {k:values[k] for k in REUSABLE}
    tmp = NamedTemporaryFile("w", dir=dest.parent, delete=False, encoding="utf-8")
    try:
        with tmp:
            json.dump(data, tmp, allow_nan=False)
        Path(tmp.name).replace(dest)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return data


def bounds(style, log, t):
    def parse(text):
        if not text.strip():
            return None
        try:
            v = float(text.strip().replace(",", "."))
        except ValueError:
            v = float("nan")
        if not isfinite(v) or abs(v) > 1e100 or 0 < abs(v) < 1e-100:
            raise ValueError(t("Проверьте границы оси Y.", "Check Y axis limits."))
        if log and v <= 0:
            raise ValueError(t("Для логарифмической шкалы границы должны быть больше нуля.",
                               "Logarithmic limits must be positive."))
        return v
    lo, hi = map(parse, (style.y_min, style.y_max))
    if lo is not None and hi is not None and lo >= hi:
        raise ValueError(t("Минимум Y должен быть меньше максимума.", "Y minimum must be below the maximum."))
    return lo, hi
