"""Linear diagnostics for the displayed CPS windows. No baseline correction."""

from math import fsum, isfinite
from statistics import fmean

from .analysis import processed_window, window


def line(times, values) -> dict:
    """Fit y = y0 + slope * (t - t0) by ordinary least squares."""
    if len(times) != len(values) or len(times) < 2:
        raise ValueError("Для линейного тренда нужны как минимум две пары времени и сигнала.")
    if not all(type(v) in (float, int) and isfinite(v) for seq in (times, values) for v in seq):
        raise ValueError("Время и сигнал должны быть конечными числами.")
    # Compute offsets first so large absolute timestamps retain subsecond detail.
    t_mean = fmean(t - times[0] for t in times)
    y_mean = fmean(y - values[0] for y in values)
    dt = [(t - times[0]) - t_mean for t in times]
    dy = [(y - values[0]) - y_mean for y in values]
    xx = fsum(x * x for x in dt)
    if not xx:
        raise ValueError("Для линейного тренда нужны разные метки времени.")
    slope = fsum(x * y for x, y in zip(dt, dy)) / xx
    yy = fsum(y * y for y in dy)
    r2 = None
    if yy:
        residual = fsum((y - slope * x) ** 2 for x, y in zip(dt, dy))
        r2 = max(0.0, 1.0 - residual / yy)
    y0 = values[0] + y_mean
    return dict(t0=times[0] + t_mean, y0=y0, slope=slope, r2=r2,
                time=[times[0], times[-1]], fit=[y0 + slope * dt[0], y0 + slope * dt[-1]])


def local_trends(analysis, i, channel) -> dict:
    """Use the same replacements as the reduction, in the trace's time coordinates."""
    item = analysis.items[i]
    if item.get("unmarked"):
        return {}
    trace = analysis.trace(i)
    times = trace["time"]
    values = trace["channels"][channel]
    if item.get("role") == "blank":
        from .blanks import cut
        part = cut(item, trace)
        return {"bg": line(times[part], values[part]), "signal": None}
    indices = analysis.stats(i)[channel]["replaced_indices"]
    fits = {}
    for key in ("bg", "signal"):
        t = times[window(item[key])]
        y = processed_window(values, item, channel, key, indices)
        fits[key] = line([x for x, v in zip(t, y) if v is not None], [v for v in y if v is not None])
    return fits


def background_overlay(fits, times, constant=None):
    """Draw the applied baseline. A diagnostic slope is not a local mean or median."""
    if not fits:
        return {}
    bg = fits["bg"]
    if constant is not None:
        bg = dict(bg, y0=constant, slope=0., fit=[constant, constant], r2=None)
    out = {"bg": bg}
    for key, x0, x1 in (("before", times[0], bg["time"][0]), ("after", bg["time"][1], times[-1])):
        if x1 > x0:
            out[key] = dict(time=[x0, x1], extrapolated=True,
                            fit=[bg["y0"] + bg["slope"]*(t-bg["t0"]) for t in (x0, x1)])
    return out
