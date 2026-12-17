"""Read-only, one-channel comparisons on the union of native acquisition times."""
from heapq import merge
from itertools import pairwise
import json
from math import isfinite

from . import calibration, masks, public, units
from .adapter import CoreAnalysis
from .analysis import Analysis, _display_width, _moving_mean
from .execution import execute
from .notation import isotope
from .series import require
from .session import Session
from .shell import SIGNAL_STAGES, Shell, View, _SIGNAL_AXES


_MAX_CELLS = 3_000_000
_BATCH_MIN = 5
_TOO_LARGE = "Слишком много разных шкал времени. Сократите выбор."
_BAD_GRID = "Проверьте шкалу времени и длину сигнала."
_NO_DATA = "Нет данных для выбранных каналов."


def _display_grid(x, t, values):
    """Keep every native ordinate. Missing neighbours and out-of-range times stay empty."""
    if x == t:
        return list(values)
    result = []
    j = 0
    for time in x:
        while j < len(t) and t[j] < time:
            j += 1
        if j < len(t) and t[j] == time:
            value = values[j]
        elif 0 < j < len(t) and values[j-1] is not None and values[j] is not None:
            f = (time-t[j-1]) / (t[j]-t[j-1])
            value = (1-f)*values[j-1] + f*values[j]
        else:
            value = None
        result.append(value)
    return result


def _union(traces):
    if not traces:
        return []
    first = next(iter(traces.values()))[0]
    if all(t == first for t, _ in traces.values()):
        return list(first)
    # Bound even the temporary grid before allocating the display matrix.
    limit = _MAX_CELLS // len(traces)
    grid = []
    for value in merge(*(t for t, _ in traces.values())):
        if not grid or value != grid[-1]:
            require(len(grid) < limit, _TOO_LARGE)
            grid.append(value)
    return grid


def _relative(item, channel, t, values, smooth, periods):
    # Apply exclusions before averaging to keep a masked peak out of adjacent points.
    values = masks.with_gaps(item, channel, values)
    if smooth or periods:
        values = _moving_mean(values, _display_width(t, item.get("laser"), periods, smooth))
    lo, hi = item["signal"]
    peak = max((v for v in values[lo:hi+1] if v is not None), default=0)
    require(peak > 0, "Нет положительного максимума.")
    return [None if v is None else v / peak * 100 for v in values]


def _records(a, chart, indices, channel, mode, align, unit, smooth, periods):
    require(isinstance(mode, str), "Неизвестный вид графика.")
    explicit = mode.startswith("ratio:")
    denominator = mode.partition(":")[2] if explicit else ""
    if explicit and denominator:
        mode = "ratio"
    require(mode in SIGNAL_STAGES or mode == "relative", "Неизвестный вид графика.")
    require(unit in units.UNITS, "Неизвестные единицы концентрации.")
    require(mode != "ppm" or not smooth, "Для концентраций выберите усреднение по периодам лазера.")
    relative = mode == "relative"
    label = "Относительная интенсивность, %" if relative else _SIGNAL_AXES[mode]
    traces, skipped = [], []
    longest = 0
    blanks = 0
    for i in indices:
        require(type(i) is int and 0 <= i < len(a.items), "Неверный номер измерения.")
        trace, item = a.trace(i), a.items[i]
        blank = item.get("role") == "blank"
        if item.get("unmarked") and (mode != "raw" or align):
            skipped.append((i, "Сначала задайте фон и сигнал."))
            continue
        if channel not in trace["channels"]:
            skipped.append((i, "Нет канала"))
            continue
        if blank and mode != "raw":
            skipped.append((i, "У холостой пробы нет окна сигнала."))
            continue
        if mode == "ratio":
            internal = calibration.primary(a, i)
            if not internal or (denominator and internal != denominator):
                skipped.append((i, "Другой ВС или нет привязки."))
                continue
        view = View(i, channel, (channel,), mode="raw" if relative else mode,
                    distance=False, full_record=True,
                    smooth=0 if relative else smooth, periods=0 if relative else periods)
        try:
            data = chart(view)
            t = data.get("x")
            values = data.get("series", {}).get(channel)
            if data.get("error") or not t or not values:
                skipped.append((i, data.get("error") or _NO_DATA))
                continue
            require(len(t) == len(values), _BAD_GRID)
            if not all(v is None or isfinite(v) for v in values):
                values = [v if v is not None and isfinite(v) else None for v in values]
            if not any(v is not None for v in values):
                skipped.append((i, {"ratio": "Нет допустимых отношений.",
                                   "ppm": "Нет данных. Проверьте калибровку."}.get(mode, _NO_DATA)))
                continue
            if relative:
                values = _relative(item, channel, t, values, smooth, periods)
            if mode == "ppm":
                # Profiles are already relative to the signal onset, even for binned data.
                if not align:
                    lo, hi = item["signal"]
                    if not periods and len(t) == hi - lo + 1:
                        t = trace["time"][lo:hi+1]
                    else:
                        t = [v + trace["time"][lo] for v in t]
                if unit != "ppm":
                    values = [units.convert(v, unit) for v in values]
            elif align:
                start = t[0] if blank else trace["time"][item["signal"][0]]
                t = [v - start for v in t]
            require(isfinite(t[0]) and all(isfinite(y) and x < y for x, y in pairwise(t)), _BAD_GRID)
        except ValueError as exc:
            skipped.append((i, str(exc) or _NO_DATA))
            continue
        longest = max(longest, len(t))
        require((len(traces)+1)*longest <= _MAX_CELLS, _TOO_LARGE)
        traces.append((i, (t, values)))
        blanks += int(blank)
        if mode == "ratio":
            denominator = internal
    xlabel = "Время, с"
    if align:
        xlabel = "Время от начала сигнала, с"
        if blanks:
            xlabel = ("Время от начала записи, с" if blanks == len(traces)
                      else "Время от начала сигнала, с (холостые — от начала записи)")
    if mode == "ppm":
        label = label.replace("ppm", units.title(unit))
    if mode == "ratio" and denominator:
        label += " · " + isotope(denominator)
    return dict(traces=traces, xlabel=xlabel, ylabel=label, skipped=skipped)


def _plot(records):
    traces = dict(records["traces"])
    x = _union(traces)
    return dict(x=x, series={i: _display_grid(x, t, y) for i, (t, y) in traces.items()},
                xlabel=records["xlabel"], ylabel=records["ylabel"], skipped=dict(records["skipped"]))


class _Stage(Analysis):
    """Same stage kernel as a series view, evaluating only the requested integrations."""
    def __init__(self, raw, settings, mode):
        super().__init__(raw, settings)
        self.stage = mode.partition(":")[0]

    def full_signal(self, i, periods=0, smooth=0):
        return self._display_signal(i, periods, smooth, self.stage)


class _Snapshot:
    check_index = Session.check_index

    def __init__(self, analysis):
        self.analysis = analysis


def _batch(payload, params):
    # Keep all reference/background inputs for drift. Only serialize the native
    # selected curves, never a dense matrix or the unused stages and channels.
    options = params["options"]
    a = _Stage(json.loads(payload), params["settings"], options["mode"])
    return public.encode(_records(a, Shell(_Snapshot(a)).chart, **options))


def compare(shell, indices, channel, mode, *, align=False, unit="ppm", smooth=0, periods=0):
    """Request only the selected measurements. A ratio panel always uses one denominator."""
    a = shell.session.analysis
    selected = list(dict.fromkeys(indices))
    options = dict(indices=selected, channel=channel, mode=mode, align=align, unit=unit,
                   smooth=smooth, periods=periods)
    local = mode == "relative" or (mode == "raw" and not smooth and not periods)
    if len(selected) >= _BATCH_MIN and not local and isinstance(a, CoreAnalysis):
        payload = a._payload or public.encode(a.raw)
        result, _ = execute("laicp.comparison", payload, dict(settings=a.settings, options=options), _batch)
        records = json.loads(result)
    else:
        records = _records(a, shell.chart, **options)
    require(shell.session.analysis is a, "Проект изменился. Откройте окно заново.")
    return _plot(records)


def overlay(a, indices, channel, mode, aligned, ratios=None):
    """Adapter for callers with precomputed ratio traces instead of a Shell."""
    def chart(view):
        trace = a.trace(view.index)
        if view.mode == "raw" and not (aligned and a.items[view.index].get("role") == "blank"):
            values = trace["channels"][channel]
        elif view.mode == "ratio":
            values = ratios and ratios["traces"][view.index].get(channel)
            require(values, "Нет допустимых отношений.")
        else:
            raise ValueError("У холостой пробы нет окна сигнала.")
        return dict(x=trace["time"], series={channel: values})
    report = _plot(_records(a, chart, dict.fromkeys(indices), channel, mode, aligned, "ppm", 0, 0))
    return report["x"], report["series"], report["skipped"]
