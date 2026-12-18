"""Element profiles across measurements. Axes and styling are independent of calibration."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
from math import isfinite
import re

from . import calibration, groups, notation, reduction, units
from .export import csv_bytes
from .series import require
from .pattern_style import Style
from .series_results import _pair_cells, pair_keys, reference_name

MODES = {"net": ("Чистый сигнал, CPS", "Net signal, CPS"),
         "ratio": ("CPS / CPS · среднее отношений", "CPS / CPS · mean of ratios"),
         "means": ("CPS / CPS · отношение средних", "CPS / CPS · ratio of means"),
         "ppm": ("Концентрации", "Concentrations")}
PLACEMENTS = {"outside": ("Справа", "Outside right"), "top": ("Справа вверху", "Top right"),
              "bottom": ("Слева внизу", "Bottom left"), "manual": ("Вручную", "Custom"),
              "none": ("Без легенды", "No legend")}
SIZES = {n: f"{n}%" for n in (40, 50, 60, 70, 80, 90, 100, 110, 125, 150)}
SHAPES = ("■", "●", "▲", "◆", "▼", "✚")
COLORS = ("#d9252a", "#1748df", "#08856f", "#ac48bd", "#d56c00", "#0094bc", "#242a34", "#927126")
RATIOS = ("ratio", "means")


def usable(item):
    return item.get("included", True) and item.get("role") != "blank" and not item.get("unmarked")


def matrix(a, ids, mode, denominator="", pair=None):
    """One SDK computation for any set of measurements, returning unrounded native units."""
    require(mode in MODES and type(ids) is list and all(type(i) is int and 0 <= i < len(a.items)
            and usable(a.items[i]) for i in ids) and len(ids) == len(set(ids)), "Проверьте выбор измерений.")
    require(type(denominator) is str and (mode not in RATIOS or denominator), "Выберите канал нормирования.")
    require(pair is None or (mode == "ppm" and isinstance(pair, (list, tuple)) and len(pair) == 2
            and type(pair[0]) is int and pair[0] in a.references and pair[1] in a.internals),
            "Проверьте выбор стандартов.")
    output = []
    for i in ids:
        if mode == "ppm":
            if pair is not None:
                key = tuple(pair)
                if key not in pair_keys(a, i):
                    output.append({})
                    continue
                cells = _pair_cells(a, i, a.results(i), [key], "value")[key]
                output.append({c: value for c, (value, _) in cells.items()})
            else:
                output.append({c: row["ppm"] for c, row in a.results(i).items()})
            continue
        stats, values = a.stats(i), {}
        output.append(values)
        if mode in RATIOS and not calibration.valid_channel(stats, denominator):
            continue
        if mode == "ratio":
            signal = a.signal(i, denominator)
        for c, row in stats.items():
            if not calibration.valid_channel(stats, c):
                continue
            if mode == "ratio":
                v, n = reduction.pointwise("mean_ratios", a.signal(i, c), signal)
            elif mode == "means":
                x, y = a.paired_rates(i, c, denominator)
                v = x / y if x is not None and y is not None and y > 0 else None
            else:
                v = row["net"]
            values[c] = v if v is not None and isfinite(v) else None
    return output


@dataclass(frozen=True)
class Line:
    index: int
    name: str
    color: str
    shape: int


@dataclass(frozen=True)
class Spec:
    lines: tuple
    channels: tuple
    mode: str
    denominator: str
    pair: tuple | None
    unit: str
    log: bool
    isotopes: bool
    placement: str
    title: str
    lang: str
    width: int = 180
    legend_size: int = 100
    legend_position: tuple = (.97, .04)
    style: Style = Style()


def symbol(key):
    return re.sub(r"\d+$", "", key) if notation.isotope(key) != key else key


def labels(keys, isotopes):
    repeated = Counter(map(symbol, keys))
    return [notation.isotope(c) if isotopes or repeated[symbol(c)] > 1 else symbol(c) for c in keys]


def y_title(spec, lang=None):
    if spec.mode == "net":
        return "CPS"
    if spec.mode == "ppm":
        return units.title(spec.unit) if (lang or spec.lang) == "ru" else {"wt": "wt. %", "gt": "g/t"}.get(spec.unit, spec.unit)
    norm = spec.denominator
    duplicate = any(k != norm and symbol(k) == symbol(norm) for k in spec.channels)
    return "CPS/CPS(" + (notation.isotope(norm) if spec.isotopes or duplicate else symbol(norm)) + ")"


class Book:
    """One immutable analysis revision. No UI callback runs on a worker thread."""
    def __init__(self, a, lang, current, picked, unit):
        self.a, self.lang, self.unit = a, lang, unit
        self.names = {i: item["name"] for i, item in enumerate(a.items) if usable(item)}
        self.channels = list(dict.fromkeys(c for i in self.names for c in a.trace(i)["channels"]))
        self.selected = {i for i in picked if i in self.names}
        if not self.selected and self.names:
            self.selected.add(current if current in self.names else next(iter(self.names)))
        self.mode = "ratio" if any(k in self.channels for k in a.internals) else "net"
        self.denominator = next((k for k in a.internals if k in self.channels), next(iter(self.channels), ""))
        self.pairs = {None: self.t("Медиана по привязкам", "Median of assignments")}
        for i in self.names:
            for j, ic in pair_keys(a, i):
                self.pairs[j, ic] = reference_name(a, j) + " / " + notation.isotope(ic)
        self.styles = {}
        counts, colors = Counter(), {}
        for i, name in self.names.items():
            group = groups.sample(name)
            n = counts[group]
            counts[group] += 1
            color = COLORS[(len(counts) - 1) % len(COLORS)] if not n else colors[group]
            colors[group] = color
            self.styles[i] = Line(i, name, color, n % len(SHAPES))
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ablate-pattern")
        self.cache = {}

    def t(self, ru, en):
        return ru if self.lang == "ru" else en

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)

    def spec(self, ids, channels, mode, denominator, pair, log, isotopes, placement, title, width,
             legend_size=100, legend_position=(.97, .04), style=Style()):
        return Spec(tuple(self.styles[i] for i in ids), tuple(channels), mode,
                    denominator if mode in RATIOS else "", pair if mode == "ppm" else None,
                    self.unit, log, isotopes, placement, title.strip(), self.lang, width, legend_size, legend_position, style)

    def compute(self, spec):
        from .pattern_figure import draw
        keys = [c for c in spec.channels if c != spec.denominator]
        if not spec.lines:
            raise ValueError(self.t("Отметьте измерения. Для расчёта нужны размеченные фон и сигнал.",
                                    "Select measurements with background and signal intervals."))
        if not keys:
            raise ValueError(self.t("Выберите каналы кроме нормирующего.", "Select channels other than the denominator."))
        key = spec.mode, spec.denominator, spec.pair
        if key not in self.cache:
            if len(self.cache) >= 6:
                self.cache.pop(next(iter(self.cache)))
            self.cache[key] = {}
        cache = self.cache[key]
        missing = [line.index for line in spec.lines if line.index not in cache]
        if missing:
            if hasattr(self.a, "batch"):
                payload, _ = self.a.batch("element_patterns", 0, None, 0, ids=missing, mode=spec.mode,
                                          denominator=spec.denominator, pair=list(spec.pair) if spec.pair else None)
                rows = json.loads(payload)
            else:
                rows = matrix(self.a, missing, *key)
            cache.update(zip(missing, rows, strict=True))
        values = [[units.convert(cache[line.index].get(c), spec.unit) if spec.mode == "ppm" else
                   cache[line.index].get(c) for c in keys] for line in spec.lines]
        source = self.pairs[spec.pair] if spec.mode == "ppm" else spec.denominator
        mode = self.t(*MODES[spec.mode])
        header = ["#", self.t("Измерение", "Measurement"), self.t("Легенда", "Legend"), self.t("Нормирование / пара", "Denominator / pair"),
                  self.t("Величина", "Quantity"), *keys]
        rows = [header, *([line.index + 1, self.names[line.index], line.name, source, mode + " · " + y_title(spec), *vals]
                           for line, vals in zip(spec.lines, values, strict=True))]
        return draw(spec, keys, values, csv_bytes(rows), bool(self.a.raw.get("demo")))
