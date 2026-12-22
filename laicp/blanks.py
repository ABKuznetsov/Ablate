"""An instrument blank is an observation of background, without a sample signal."""
from bisect import bisect_left, bisect_right
from statistics import fmean, stdev
from math import sqrt, isfinite
from .series import require
from . import masks


def bounds(item, trace):
    return item.get("blank_range", [0, len(trace["time"]) - 1])


def cut(item, trace):
    first, last = bounds(item, trace)
    return slice(first, last + 1)


def selection(item, trace, pair=None):
    """Reuse range checks without turning a blank into a sample signal."""
    return dict(signal=pair or bounds(item, trace), masks=item.get("blank_masks", []))


def readings(item, trace, channel, pair=None):
    """Time and CPS kept together for statistics, export, trends and models."""
    t, y = trace["time"], trace["channels"][channel]
    region = selection(item, trace, pair)
    if not region["masks"]:
        lo, hi = region["signal"]
        return t[lo:hi+1], y[lo:hi+1]
    ids = masks.valid_indices(region, channel)
    require(len(ids) >= 2, "Оставьте минимум два отсчёта фона.")
    return [t[j] for j in ids], [y[j] for j in ids]


def caption(a, i, tr):
    item, trace = a.items[i], a.trace(i)
    lo, hi = bounds(item, trace)
    t = trace["time"]
    return (tr("Холостая проба") + f"  ·  {t[lo]:.6g}–{t[hi]:.6g} " + tr("с") +
            f"  ·  N₀ = {hi-lo+1}" + ("  ·  " + tr("Тренд фона") if item.get("blank_anchor") else ""))


def seconds(start, end):
    try:
        return [float(str(value).strip().replace(",", ".")) for value in (start, end)]
    except (ValueError, TypeError):
        raise ValueError("Введите границы в секундах.") from None


def inspect(a, i, start=None, end=None, *, clear_masks=False):
    item, trace = a.items[i], a.trace(i)
    require(item.get("role") == "blank", "Выберите холостую пробу.")
    t = trace["time"]
    if start is None and end is None:
        lo, hi = bounds(item, trace)
    else:
        start, end = seconds(start, end)
        require(isfinite(start) and isfinite(end) and t[0] <= start < end <= t[-1],
                "Выберите границы внутри записи.")
        lo, hi = bisect_left(t, start), bisect_right(t, end) - 1
        require(hi > lo, "Для холостой пробы нужно не меньше двух отсчётов.")
    if clear_masks:
        item = dict(item, blank_masks=[])
    rows = []
    for c in trace["channels"]:
        _, values = readings(item, trace, c, [lo, hi])
        n = len(values)
        mean, sd = fmean(values), stdev(values)
        rows.append((c, n, mean, sd, 2 * sd / sqrt(n), 100 * sd / mean if mean > 0 else None))
    return [lo, hi], rows


def apply(session, i, start, end, anchor, *, clear_masks=False):
    a = session.analysis
    pair, _ = inspect(a, i, start, end, clear_masks=clear_masks)
    settings = session.history.settings
    item = settings["items"][i]
    if clear_masks:
        item.pop("blank_masks", None)
    if pair == [0, len(a.trace(i)["time"]) - 1]:
        item.pop("blank_range", None)
    else:
        item["blank_range"] = pair
    if anchor:
        require(item.get("included", True), "Сначала включите холостую пробу в сводку.")
        item["blank_anchor"] = True
    else:
        item.pop("blank_anchor", None)
    if settings != a.settings:
        session.edit(settings)


def table(a):
    yield ["№", "Измерение", "Канал", "Начало, с", "Конец, с", "N", "Среднее, CPS",
           "SD, CPS", "2SE, CPS", "RSD, %", "Для тренда фона"]
    for i, item in enumerate(a.items):
        if item.get("role") == "blank" and item.get("included", True):
            t = a.trace(i)["time"]
            (lo, hi), rows = inspect(a, i)
            for c, *values in rows:
                yield [i+1, item["name"], c, t[lo], t[hi], *values, "Да" if item.get("blank_anchor") else "Нет"]
