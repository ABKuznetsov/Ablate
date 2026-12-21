"""Join raw trace views for display, keeping one explicit gap between files."""

import math
from datetime import datetime, timedelta


def _acquired(value, pattern):
    # Parse Qtegra's English AM/PM independently of the OS language.
    stamp, period = value.strip().upper().rsplit(" ", 1)
    if period not in ("AM", "PM"):
        raise ValueError
    clock = datetime.strptime(stamp, pattern + " %I:%M:%S")
    return clock + timedelta(hours=12 if period == "PM" else 0)


def _offsets(traces):
    if len(traces) < 2:
        return [0.] * len(traces)
    metadata = [tr.get("metadata", {}) for tr in traces]
    starts = [m.get("start_seconds") for m in metadata]
    if all(type(t) in (float, int) and math.isfinite(t) for t in starts):
        offsets = [t - starts[0] for t in starts]
    else:
        # Dates such as 09/03 are ambiguous. Accept them only when all valid
        # interpretations give exactly the same elapsed time for every run.
        options = set()
        for pattern in ("%m/%d/%Y", "%d/%m/%Y"):
            try:
                times = [_acquired(m.get("acquired", ""), pattern) for m in metadata]
                options.add(tuple((t - times[0]).total_seconds() for t in times))
            except (ValueError, OverflowError):
                continue
        if len(options) != 1:
            return None
        offsets = options.pop()
    # The first instrument reading may follow the acquisition trigger.
    first = traces[0]["time"][0]
    offsets = [delta + (tr["time"][0] - first) for tr, delta in zip(traces, offsets)]
    for tr, start, following in zip(traces, offsets, offsets[1:]):
        end = start + (tr["time"][-1] - tr["time"][0])
        if not end < (end + following) / 2 < following:
            return None
    return offsets


def timeline(analysis, keys, *, freeze=False) -> dict:
    """Keep the first item for each trace. Without reliable clocks use 1 s gaps."""
    first = {}
    for index, item in enumerate(analysis.items):
        first.setdefault(item["trace"], index)
    indices = [first[trace] for trace in sorted(first)]
    traces = [analysis.trace(i) for i in indices]
    offsets = _offsets(traces)
    xlabel = "Условное время серии, с" if offsets is None else "Время от первого отсчёта серии, с"
    x, segments = [], []
    series = {key: [] for key in keys}
    for j, (index, trace) in enumerate(zip(indices, traces)):
        t = trace["time"]
        start = offsets[j] if offsets is not None else (x[-1] + 1 if x else 0.)
        if x:
            x.append((x[-1] + start) / 2)
            for values in series.values():
                values.append(None)
        origin = t[0]
        x.extend(start + (v - origin) for v in t)
        for key, values in series.items():
            channel = trace["channels"].get(key)
            values.extend(channel if channel is not None else [None] * len(t))
        segments.append(dict(index=index, start=start, end=x[-1], name=analysis.items[index]["name"]))
    if freeze:
        # A new analysis owns new columns. Share the exact immutable sequences
        # with both renderers and the Core extrema worker, including real gaps.
        x = tuple(x)
        for key in series:
            series[key] = tuple(series[key])
    return dict(x=x, series=series, segments=segments, xlabel=xlabel)
