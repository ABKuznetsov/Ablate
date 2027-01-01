"""Screen-independent viewport math. Bounds on Y are already log-scaled when needed."""

from math import isfinite
from functools import lru_cache

from scientific_core.ui_model import PlotViewport


ZOOM_STEP = 1.15


def wheel_factor(delta):
    """Scale per wheel notch while keeping fractional wheel motion."""
    return ZOOM_STEP ** max(-4., min(4., delta / 120.))


@lru_cache(maxsize=64)
def axis(start, end, size):
    """One Core coordinate axis in logical pixels, also used for inverted Y."""
    return PlotViewport(start, end, size if size > 0 else 1., 1.)


def zoom_x(limits, factor, fraction):
    view = axis(*limits, 1.)
    try:
        zoomed = view.zoom(factor, anchor=min(1., max(0., fraction)))
    except ValueError:
        # A further zoom can collapse adjacent floating-point timestamps.
        return limits
    return zoomed.start, zoomed.end


def trackpad_view(limits, extent, width, x, *, dx=0., dy=0., magnify=0., smart=False):
    """Translate precise scroll pixels or a relative pinch into a Core viewport."""
    if width <= 0 or limits[0] >= limits[1] or not all(map(isfinite, (width, x, dx, dy, magnify))):
        return limits
    if smart:
        if limits != extent:
            return extent
        factor = 2.
    elif magnify:
        factor = 1. + magnify
        if factor <= 0:
            return limits
    elif abs(dx) > abs(dy):
        view = axis(*limits, width).pan(-dx)
        return bound_x(view.start, limits[1]-limits[0], extent)
    elif dy:
        # A quarter of a typical plot height should give a modest zoom.
        factor = 2. ** (max(-120., min(120., dy)) / 480.)
    else:
        return limits
    left, right = zoom_x(limits, factor, x / width)
    return bound_x(left, right - left, extent)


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
    view = PlotViewport(*start, width, height, y_range=tuple(limits))
    moved = view.pan(-dx, -dy)
    return bound_x(moved.start, view.end - view.start, extent), moved.y_range
