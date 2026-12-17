"""Screen-independent viewport math. Bounds on Y are already log-scaled when needed."""

from math import isfinite


def bound_x(left, span, extent):
    """Keep the viewport width, snapping to exact acquisition endpoints."""
    first, last = extent
    if span >= last - first:
        return extent
    if left <= first:
        bounds = first, min(last, first + span)
    elif left >= last - span:
        bounds = max(first, last - span), last
    else:
        bounds = left, min(left + span, last)
    # A very narrow span can round to zero when translated far from zero.
    return bounds if bounds[0] < bounds[1] else extent


def bound_y(view, visible):
    """Leave a real point inside the frame. Empty gaps revert to auto Y."""
    lo, hi = view
    margin = (hi - lo) * .05
    shift = None
    for y in visible:
        if lo + margin <= y <= hi - margin:
            return view
        delta = y - (lo + margin if y < lo + margin else hi - margin)
        if shift is None or abs(delta) < abs(shift):
            shift = delta
    if shift is not None:
        low, high = lo + shift, hi + shift
        if low < high and isfinite(low) and isfinite(high):
            return low, high
    return None


def pan(start, limits, extent, dx, dy, width, height):
    """Translate by dx/dy pixels. Y is constrained once the new X slice is known."""
    x0, x1 = start
    y0, y1 = limits
    span = x1 - x0
    horizontal = bound_x(x0 - dx * span / width, span, extent)
    offset = dy * (y1 - y0) / height
    return horizontal, (y0 + offset, y1 + offset)
