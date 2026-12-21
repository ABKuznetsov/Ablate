"""Read-only comparison on a signal's own time grid. Never used for integration."""
from bisect import bisect_left
from math import isfinite
from statistics import median


def _sample(times, values, t):
    """Interpolate only between valid adjacent points, never over gaps or outside a trace."""
    i = bisect_left(times, t)
    for k in (i, i-1):
        if 0 <= k < len(times) and abs(times[k] - t) < 1e-10:
            return values[k]
    if i == 0 or i == len(times) or values[i-1] is None or values[i] is None:
        return None
    weight = (t-times[i-1]) / (times[i]-times[i-1])
    return values[i-1] * (1-weight) + values[i] * weight


def _percentile(ordered, fraction):
    position = (len(ordered) - 1) * fraction
    left = int(position)
    right = min(len(ordered)-1, left+1)
    return ordered[left] + (ordered[right]-ordered[left]) * (position-left)


def reference(a, index, sources, channel, mode="raw", periods=0, smooth=0):
    """Align signal starts, or acquisition starts for blanks. No tacit unit changes."""
    source_ids = list(dict.fromkeys(sources))
    target = a.items[index]
    if target.get("unmarked"):
        return None
    blank = target.get("role") == "blank"
    times = a.trace(index)["time"]
    anchor = times[0 if blank else target["signal"][0]]
    records = []
    internal = None
    if mode == "ratio":
        internal = a.full_signal(index, periods, smooth)["internal"]
        if not internal:
            return None
    batch = None
    if len(source_ids) > 1 and (mode != "raw" or smooth or periods):
        batch = (a.layers.signal_rows(a, source_ids, channel, mode, smooth, periods)
                 if getattr(a, "layers", None) is not None else a.series_signals(mode, smooth, periods)["traces"])
    from .calibration import primary
    for j in source_ids:
        item, trace = a.items[j], a.trace(j)
        if item.get("unmarked"):
            continue
        if channel not in trace["channels"] or (item.get("role") == "blank") != blank:
            continue
        if mode == "ratio" and primary(a, j) != internal:
            continue
        if batch is not None:
            data = batch[j].get(channel)
        elif mode == "raw" and not smooth and not periods:
            data = trace["channels"][channel]
        else:
            data = a.full_signal(j, periods, smooth)[mode].get(channel)
        if data and any(v is not None for v in data):
            grid = trace["time"]
            start = grid[0 if blank else item["signal"][0]]
            records.append(([v-start+anchor for v in grid], data))
    if not records or len(source_ids) > 1 and len(records) < 2:
        return None
    if len(records) == 1:
        # Keep the measured grid and extrema of one reference even when its
        # integration time differs from the current acquisition.
        x, y = records[0]
        return dict(channel=channel, x=x, values=y, band=None, count=1)
    values, lower, upper = [], [], []
    for t in times:
        sample = sorted(v for grid, data in records if
                        (v := _sample(grid, data, t)) is not None and isfinite(v))
        # A lone replicate cannot describe between-measurement spread.
        if len(sample) < 2:
            values.append(None)
            lower.append(None)
            upper.append(None)
        else:
            values.append(median(sample))
            lower.append(_percentile(sample, .25))
            upper.append(_percentile(sample, .75))
    if not any(v is not None for v in values):
        return None
    return dict(channel=channel, x=times, values=values, band=(lower, upper), count=len(records))
