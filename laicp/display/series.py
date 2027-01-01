"""Plot description and geometry shared by desktop, web and batch clients.

All coordinates and colours are plain values. Rows are borrowed read-only
for the lifetime of a chart. A None vertex breaks a stroke.
"""
from collections.abc import Mapping, Sequence
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field, replace
import math
from typing import Protocol, TypeVar

from scientific_core.ui_model import PlotFrame, PlotModel, PlotViewport
from scientific_core.data import TimeSeries
from ..navigation import axis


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
    frame: PlotFrame | None = field(default=None, repr=False, compare=False)
    viewport: PlotViewport = field(init=False, repr=False)
    _vertical: PlotViewport = field(init=False, repr=False)

    def __post_init__(self):
        object.__setattr__(self, "viewport", PlotViewport(*self.xlim, self.width, self.height,
                                                         y_range=tuple(self.ylim)))
        object.__setattr__(self, "_vertical", axis(*self.ylim, self.height))

    def projected(self, key):
        """Project Core paths into the padded plot or a shared comparison axis."""
        frame = self.frame
        if frame is not None and key in frame.paths and frame.bounds:
            view = frame.viewport
            lo, hi = frame.bounds
            if frame.scale == "log":
                lo, hi = math.log10(lo), math.log10(hi)
            left, right = self.x(view.start), self.x(view.end)
            top, bottom = self.y(hi), self.y(lo)
            sx, sy = (right - left) / view.width, (bottom - top) / view.height
            for point in frame.paths[key]:
                yield None if point is None else (left + point[0]*sx, top + point[1]*sy)
        else:
            # Reuse the spans for every vertex. Keep the viewport's overflow
            # handling for exceptional coordinates.
            start, end = self.xlim
            lo, hi = self.ylim
            span_x, span_y = end - start, hi - lo
            if math.isfinite(span_x) and math.isfinite(span_y):
                width, height = self.width, self.height
                for point in self.curves[key]:
                    if point is None:
                        yield None
                        continue
                    dx, dy = point[0] - start, point[1] - lo
                    if math.isfinite(dx) and math.isfinite(dy):
                        yield dx / span_x * width, height - dy / span_y * height
                    else:
                        yield self.x(point[0]), self.y(point[1])
            else:
                for point in self.curves[key]:
                    yield None if point is None else (self.x(point[0]), self.y(point[1]))

    def x(self, value):
        return self.viewport.x(value)

    def y(self, value):
        return self.height - self._vertical.x(value)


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
        dense = self.joined and not full and len(self.x) > width
        frame, prepared = prepare_curves(self.x, self.series, width, height, self.log, full=not dense)
        return self.plan_from_curves(width, height, limits, prepared, frame=frame)

    def plan_from_curves(self, width, height, limits, prepared, *, frame=None, fast=False):
        curves = {key: row[1] for key, row in prepared.items()}
        ranges = [row[2] for row in prepared.values() if row[2]]
        if not ranges:
            raise ValueError("No visible values on this scale.")
        yrange = auto_y((min(r[0] for r in ranges), max(r[1] for r in ranges)), self.log)
        return RenderPlan(width, height, curves, limits, yrange, self.colors, fast=fast, frame=frame)


def prepare_curves(times, rows, width, height, log, *, full):
    """Prepare a shared Core frame or read a full-resolution Core window."""
    from .motion import MappedSeries, _prepared, screen_prepared
    mapped = not full and all(isinstance(row, MappedSeries) and row.extrema for row in rows.values())
    if len(times) > 1 and rows and times[0] < times[-1]:
        # Avoid a second array of projected vertices on large exports.
        if mapped or (full and len(times) * len(rows) > 100_000):
            prepared = screen_prepared(times, rows, log, None if full else width)
            if prepared is not None:
                return None, prepared
        else:
            frame = _frame(times, rows, width, height, log, full=full)
            if frame is not None:
                return frame, _prepared(frame.window, log)
    # Unordered categories, duplicate timestamps or a single observation.
    prepared = {}
    for key, values in rows.items():
        points = _samples(times, values, 0, len(times), log)
        prepared[key] = None, points, curve_range(points)
    return None, prepared


def _frame(times, rows, width, height, log, *, full):
    """Use Core for aligned series, preserving raw samples on export."""
    try:
        series = TimeSeries(times, rows, cache_points=0)
    except (TypeError, ValueError):
        return None
    try:
        model = PlotModel(series, scale="log" if log else "linear", aggregation="m4")
        try:
            view = PlotViewport(times[0], times[-1], width, height)
            return model.frame(view, full=full, max_points=2 * len(times) * len(rows))
        finally:
            model.close()
    finally:
        series.close()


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
    """Use Core M4 for dense previews. Full-resolution exports keep every point."""
    if pixel > 0 and stop - start > 1:
        span = x[stop - 1] - x[start]
        width = span / pixel
        if 0 < width < stop - start:
            from .motion import screen_curves
            curves = screen_curves(x[start:stop], {"signal": y[start:stop]}, log, max(1, round(width)))
            if curves is not None:
                return list(curves["signal"])
    if stop - start > 1:
        from .motion import screen_prepared
        times = x if start == 0 and stop == len(x) else x[start:stop]
        values = y if start == 0 and stop == len(y) else y[start:stop]
        exact = screen_prepared(times, {"signal": values}, log, None)
        if exact is not None:
            return exact["signal"][1]
    return _samples(x, y, start, stop, log)


def _samples(x, y, start, stop, log):
    points = []
    for i in range(start, stop):
        v = y[i]
        if v is not None and math.isfinite(v) and (not log or v > 0):
            points.append((x[i], math.log10(v) if log else v))
        elif points and points[-1] is not None:
            points.append(None)
    return points
