"""Shared synchronized signal gallery. Timestamps and signal rows stay read-only."""
import math
from .. import units


SCALES = {"shared": "Общая шкала", "local": "Своя шкала", "relative": "Нормирование"}
TILE = 155


def _bounds(lo, hi):
    if lo is None:
        return 0., 1.
    pad = (hi-lo)*.05 or abs(lo)*.05 or 1.
    return lo-pad, hi+pad


class Gallery:
    def __init__(self, a, indices, c, mode, scale, display_unit, color):
        traces = None
        if mode != "raw":
            traces = (a.layers.signal_rows(a, indices, c, mode) if a.layers is not None
                      else a.series_signals(mode, 0, 0)["traces"])
        unit = "CPS"
        if mode == "ppm":
            unit = units.title(display_unit)
            if display_unit != "ppm":
                traces = [{c: [units.convert(v, display_unit) for v in trace.get(c, [])]} for trace in traces]
        elif mode == "ratio":
            unit = ""
        channel = c
        self.rows = []
        self.unit, self.scale, self.color = unit, scale, color
        self.max_time, low, high = 0., None, None
        for i in indices:
            item, source = a.items[i], a.trace(i)
            times = source["time"]
            values = (source["channels"] if traces is None else traces[i]).get(channel, ())
            valid = [v for v in values if v is not None and math.isfinite(v)]
            lo, hi = (min(valid), max(valid)) if valid else (None, None)
            if valid:
                low = lo if low is None else min(low, lo)
                high = hi if high is None else max(high, hi)
            length = times[-1] - times[0]
            self.max_time = max(self.max_time, length)
            self.rows.append((i, item, times, values, lo, hi))
        self.shared = _bounds(low, high)
        self.negative = low is not None and low < 0

    def axes(self, times, lo, hi):
        span = self.max_time if self.scale == "shared" else times[-1]-times[0]
        if span <= 0:
            return
        low, high = self.shared if self.scale == "shared" else _bounds(lo, hi)
        factor = 1.
        if self.scale == "relative":
            factor = max(abs(lo), abs(hi)) or 1.
            low, high = (-1.05 if self.negative else -.05), 1.05
        return span, low, high, factor

