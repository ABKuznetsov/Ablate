"""Element profiles across measurements. Axes and styling are independent of calibration."""
from collections import Counter
from dataclasses import dataclass, replace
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


def matrix(a, ids, mode, denominator="", pair=None, statistics=False):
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
            results = a.results(i)
            if pair is not None:
                key = tuple(pair)
                if key not in pair_keys(a, i):
                    output.append({})
                    continue
                cells = _pair_cells(a, i, results, [key], "value")[key]
                values = {c: value for c, (value, _) in cells.items()}
            else:
                values = {c: row["ppm"] for c, row in results.items()}
            output.append(_concentration_statistics(a, i, results, values, pair) if statistics else values)
            continue
        stats, values = a.stats(i), {}
        output.append(values)
        if mode in RATIOS and not calibration.valid_channel(stats, denominator):
            continue
        if mode == "ratio" or statistics and mode == "means":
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
            if statistics:
                values[c] = _signal_statistics(a, i, c, mode, signal if mode in RATIOS else None, v, row)
    return output


def _metric(value, error=None, rsd=None):
    return {k: v if v is not None and isfinite(v) else None
            for k, v in (("value", value), ("error", error), ("rsd", rsd))}


def _signal_statistics(a, i, c, mode, denominator, value, row):
    from math import sqrt
    from statistics import fmean, stdev

    if mode == "net":
        return _metric(value, 2*row["sd"]/row["n"]**.5, row["rsd"])
    if value is None or not isfinite(value):
        return _metric(value)
    signal = a.signal(i, c)
    if mode == "ratio":
        deviations = [x/y for x, y in reduction.valid_pairs(signal, denominator)]
        scale = 1
    else:
        common = [(x, y) for x, y in zip(signal, denominator, strict=True) if x is not None and y is not None]
        deviations = [x - value*y for x, y in common]
        scale = fmean(y for _, y in common)
    if len(deviations) < 2 or not scale or not all(map(isfinite, deviations)):
        return _metric(value)
    sd = stdev(deviations) / scale
    return _metric(value, 2*sd/sqrt(len(deviations)), 100*sd/value if value > 0 else None)


def _concentration_statistics(a, i, results, values, pair):
    from statistics import fmean, stdev
    from . import downhole
    from .uncertainty import Budget

    budget = Budget(a, i)
    profile = a.profile(i, 0)["ppm"] if pair is None else {}
    output = {}
    for c, value in values.items():
        error, scans = None, []
        if value is not None and i not in a.references and c not in calibration.selected_internals(a, i):
            pairs = results[c].get("pairs")
            if pairs is None:
                pairs = [dict(p, ppm=value) for p in calibration.factors(a, i, c)]
            used = [p for p in pairs if p["ppm"] is not None and (pair is None or tuple(pair) ==
                    (p["reference"], p["internal"]))]
            if len(used) == 1:
                p = used[0]
                j, ic = p["reference"], p["internal"]
                error = budget.pair(j, c, ic, value)["two_u"]
                if pair is not None:
                    x, y = a.signal(i, c), a.signal(i, ic)
                    if downhole.applies(a, i):
                        model, _ = downhole.select(a, i, j, c, ic)
                        x, y = downhole.corrected(a, i, c, ic, model, analyte=x, internal=y)
                    scans = [calibration.pair_value(p, v, d) for v, d in zip(x, y, strict=True)]
            if pair is None:
                scans = profile.get(c, [])
        scans = [v for v in scans if v is not None]
        output[c] = _metric(value, error, 100*stdev(scans)/fmean(scans) if len(scans) >= 2 else None)
    return output


@dataclass(frozen=True)
class Line:
    index: int
    name: str
    color: str
    shape: int

    def caption(self):
        return f"{SHAPES[self.shape]}  №{self.index+1}   {self.name}"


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

    def stem(self):
        return "elements-" + (self.denominator or self.mode) + ("-log" if self.log else "")



def symbol(key):
    return re.sub(r"\d+$", "", key) if notation.isotope(key) != key else key


def labels(keys, isotopes, form="element"):
    if form == "mass":
        return [m[0] if (m := re.search(r"\d+$", c)) else c for c in keys]
    repeated = Counter(map(symbol, keys))
    return [notation.isotope(c) if isotopes or form == "isotope" or repeated[symbol(c)] > 1 else symbol(c) for c in keys]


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
        self.current = None
        self.cache = {}

    def t(self, ru, en):
        return ru if self.lang == "ru" else en

    def change(self, index, **fields):
        line = replace(self.styles[index], **fields)
        self.styles[index] = line if line.name.strip() else replace(line, name=self.names[index])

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
        with_statistics = spec.style.error_bars or spec.style.show_rsd
        key = spec.mode, spec.denominator, spec.pair, with_statistics
        if key not in self.cache:
            if len(self.cache) >= 6:
                self.cache.pop(next(iter(self.cache)))
            self.cache[key] = {}
        cache = self.cache[key]
        missing = [line.index for line in spec.lines if line.index not in cache]
        if missing:
            if hasattr(self.a, "batch"):
                payload, _ = self.a.batch("element_patterns", 0, None, 0, ids=missing, mode=spec.mode,
                                          denominator=spec.denominator, pair=list(spec.pair) if spec.pair else None,
                                          statistics=with_statistics)
                rows = json.loads(payload)
            else:
                rows = matrix(self.a, missing, *key)
            cache.update(zip(missing, rows, strict=True))
        def convert(value):
            return units.convert(value, spec.unit) if spec.mode == "ppm" else value

        values, errors, rsd = [], [], []
        for line in spec.lines:
            cells = [cache[line.index].get(c) for c in keys]
            if with_statistics:
                values.append([convert(cell["value"]) if cell else None for cell in cells])
                errors.append([convert(cell["error"]) if cell else None for cell in cells])
                rsd.append([cell["rsd"] if cell else None for cell in cells])
            else:
                values.append([convert(v) for v in cells])
        source = self.pairs[spec.pair] if spec.mode == "ppm" else spec.denominator
        mode = self.t(*MODES[spec.mode])
        header = ["#", self.t("Измерение", "Measurement"), self.t("Легенда", "Legend"), self.t("Нормирование / пара", "Denominator / pair"),
                  self.t("Величина", "Quantity"), *keys]
        bar = "2u" if spec.mode == "ppm" else "2SE"
        if spec.style.error_bars:
            header.extend(f"{c}, {bar}" for c in keys)
        if spec.style.show_rsd:
            header.extend(f"{c}, RSD %" for c in keys)
        rows = [header]
        for j, (line, vals) in enumerate(zip(spec.lines, values, strict=True)):
            rows.append([line.index+1, self.names[line.index], line.name, source, mode+" · "+y_title(spec),
                         *vals, *(errors[j] if spec.style.error_bars else ()), *(rsd[j] if spec.style.show_rsd else ())])
        from .origin_data import element_plot
        figure = draw(spec, keys, values, csv_bytes(rows), bool(self.a.raw.get("demo")), errors=errors, rsd=rsd)
        figure.worksheet = element_plot(spec, keys, values, errors, rsd)
        return figure
