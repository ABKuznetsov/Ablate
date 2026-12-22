"""Plot description and geometry shared by desktop, web and batch clients.

All coordinates and colours are plain values. Rows are borrowed read-only
for the lifetime of a chart. A None vertex breaks a stroke.
"""
from collections.abc import Mapping, Sequence
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, replace
import math
from typing import Protocol, TypeVar


Point = tuple[float, float]
Limits = tuple[float, float]
Curves = Mapping[str, Sequence[Point | None]]


@dataclass(frozen=True, slots=True)
class RenderPlan:
    width: float
    height: float
    curves: Curves
    xlim: Limits
    ylim: Limits
    colors: Mapping[str, str]
    fast: bool = False

    def x(self, value):
        left, right = self.xlim
        return (value-left) * (self.width/(right-left))

    def y(self, value):
        low, high = self.ylim
        return self.height - (value-low) * (self.height/(high-low))


@dataclass(frozen=True, slots=True)
class Chart:
    title: str
    x: Sequence[float]
    series: Mapping[str, Sequence[float | None]]
    colors: Mapping[str, str]
    labels: Mapping[str, str]
    xlabel: str
    ylabel: str
    log: bool = False
    joined: bool = False

    def plan(self, width, height, *, full=False):
        if (width <= 0 or height <= 0 or len(self.x) < 2 or self.x[0] >= self.x[-1]
                or any(len(row) != len(self.x) for row in self.series.values())):
            raise ValueError("Invalid graph dimensions or time axis.")
        limits = self.x[0], self.x[-1]
        curves = None
        if self.joined and not full and len(self.x) > width:
            # Tk calls the same physical-pixel M4 reducer as the Qt viewport.
            # Unlike Qt, Tk already supplies cropped data and needs no index.
            from laicp.display.motion import screen_curves
            curves = screen_curves(self.x, self.series, self.log, width)
        if curves is None:
            curves = {key: curve(self.x, y, 0, len(self.x), 0, self.log)
                      for key, y in self.series.items()}
        ranges = [r for points in curves.values() if (r := curve_range(points))]
        if not ranges:
            raise ValueError("No visible values on this scale.")
        yrange = auto_y((min(r[0] for r in ranges), max(r[1] for r in ranges)), self.log)
        return RenderPlan(width, height, curves, limits, yrange, self.colors)


def crop_chart(chart, bounds):
    """Keep the original sampling grid and at least two adjacent readings."""
    if bounds is None or len(chart.x) < 2:
        return chart
    x = chart.x
    start = min(len(x)-2, max(0, bisect_right(x, bounds[0])-1))
    stop = min(len(x), max(start+2, bisect_left(x, bounds[1])+1))
    return replace(chart, x=x[start:stop], series={k: y[start:stop] for k, y in chart.series.items()})


Output = TypeVar("Output", covariant=True)


class Renderer(Protocol[Output]):
    def render(self, plan: RenderPlan, chart: Chart, *, lang: str = "ru") -> Output: ...


class Presentation(Protocol[Output]):
    def present(self, chart: Chart, *, lang: str = "ru") -> Output: ...


def curve_range(points):
    values = [v[1] for v in points if v is not None]
    return (min(values), max(values)) if values else ()


def auto_y(ys, log, *, lanes=False, zero=False):
    """Bounds in plot coordinates. Keep the low-intensity end away from the frame."""
    lo, hi = min(ys), max(ys)
    if zero and not log:
        lo = min(0, lo)
    span = hi-lo
    pad = span * (0.07 if lanes else 0.045) or (0.25 if log else abs(lo)*0.1 or 1)
    if log and span >= 1:
        # A full low-end decade for a multi-order trace. Preserve fine structure
        # when the visible subrange itself is narrower than one order.
        bottom = max(pad, min(1., span * .24))
        return lo-bottom, hi+max(pad, .09)
    return lo-pad, hi+pad


def curve(x, y, start, stop, pixel, log):
    """Keep ordered extrema per pixel, splitting the path at every missing run."""
    points = []
    if not pixel:
        for i in range(start, stop):
            v = y[i]
            if v is not None and math.isfinite(v) and (not log or v > 0):
                points.append((x[i], math.log10(v) if log else v))
            elif points and points[-1] is not None:
                points.append(None)
        return points
    edge = -math.inf
    low = high = None
    for i in range(start, stop):
        v = y[i]
        valid = v is not None and math.isfinite(v) and (not log or v > 0)
        if not valid or x[i] >= edge:
            if low is not None:
                # Retain exact endpoints of each trace, even on a flat plateau.
                if (not points or points[-1] is None) and first < min(low, high):
                    points.append(first)
                points.append(min(low, high))
                if high != low:
                    points.append(max(low, high))
                if not valid and i-1 > max(low, high):
                    points.append(i-1)
                low = high = None
            if not valid:
                if points and points[-1] is not None:
                    points.append(None)
                edge = -math.inf
                continue
            edge = x[i] + pixel
            first = low = high = i
        elif v < y[low]:
            low = i
        elif v > y[high]:
            high = i
    if low is not None:
        if (not points or points[-1] is None) and first < min(low, high):
            points.append(first)
        points.extend(sorted({low, high, stop - 1}))
    return [(x[i], math.log10(y[i]) if log else y[i]) if i is not None else None
            for i in points]
