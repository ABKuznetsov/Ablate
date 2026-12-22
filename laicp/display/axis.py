"""Shared axis labels and timeline geometry for desktop and SVG views."""
from math import ceil, floor, isfinite, log10


_SUPER = str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")


def number(value, notation="power", precision=7, *, scientific=False):
    if not value:
        return "0"
    if not scientific and 0.001 <= abs(value) < 10000:
        return f"{value:.{precision}g}".replace("-", "−")
    mantissa, exponent = f"{value:.{precision-1}e}".split("e")
    mantissa = mantissa.rstrip("0").rstrip(".")
    exponent = int(exponent)
    if notation == "exponent":
        return f"{mantissa}E{exponent}"
    prefix = "" if mantissa == "1" else mantissa.replace("-", "−") + "×"
    return prefix + "10" + str(exponent).translate(_SUPER)


def positions(limits, target, log=False, step=None):
    lo, hi = limits
    raw = (hi - lo) / max(1, target)
    if raw <= 0 or not isfinite(raw):
        return
    if step:
        # When zoomed out, thin labels while keeping every tick a multiple of the chosen interval.
        step *= max(1, ceil(raw / step))
    else:
        unit = max(5e-324, 10 ** floor(log10(raw)))
        step = next(s * unit for s in (1, 2, 2.5, 5, 10) if s * unit >= raw)
    if log and hi - lo >= 2:
        step = max(1, ceil(step))
    for k in range(ceil(lo / step-1e-8), floor(hi / step+1e-8) + 1):
        yield step * k


def ticks(limits, target, log=False, *, notation="power", step=None, ordinary=False):
    for x in positions(limits, target, log, step):
        if log and x == round(x):
            label = f"1E{int(x)}" if notation == "exponent" else "10" + str(int(x)).translate(_SUPER)
        else:
            label = (f"{x:.7g}" if ordinary else number(10 ** x if log else x, notation)
                     if not log or abs(x) <= 308 else f"10^({x:.6g})")
        yield x, label


def timeline_labels(segments, selected, px, left, right, pitch):
    """Keep short acquisitions selectable even when long pauses shift their labels."""
    visible = []
    for seg in segments:
        start = max(left, px(seg["start"]))
        end = min(right, px(seg["end"]))
        if end > start:
            visible.append((seg, start, end))
    pitch = min(pitch, (right-left)/max(1, len(visible)))
    edge = left + pitch/2
    for j, (seg, start, end) in enumerate(visible):
        center = (start+end)/2
        last = right - pitch/2 - (len(visible)-j-1)*pitch
        x = max(edge, min(last, center))
        edge = x + pitch
        active = seg["index"] == selected
        yield seg, start, end, center, x, active, "#7941ab" if active else "#556980"
