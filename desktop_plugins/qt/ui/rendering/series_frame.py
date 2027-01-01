"""Render the curves for one exact viewport on a worker-owned Qt image."""

from dataclasses import dataclass, replace
from math import ceil, floor, isclose, isfinite, nextafter

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap

from laicp.display.series import RenderPlan, auto_y
from laicp.navigation import bound_y

from .renderer import PainterRenderer


FULL_HD = (1920, 1080)


def raster_ratio(width, height, dpr, limit):
    if limit is None or (width * dpr <= limit[0] and height * dpr <= limit[1]):
        return dpr
    return nextafter(min(limit[0] / width, limit[1] / height), 0.)


def _vertical_values(prepared):
    for _, curve, bounds in prepared.values():
        yield from bounds
        # The neighbours outside X can still contribute strokes at the edges.
        if curve:
            for point in (curve[0], curve[-1]):
                if point is not None:
                    yield point[1]


def covers_curves(prepared, ylim, height, weight):
    lo, hi = ylim
    pad = (hi - lo) * (weight + 2) / height
    return all(lo + pad <= y <= hi - pad for y in _vertical_values(prepared))


@dataclass(frozen=True, slots=True)
class CurveImage:
    raster: QImage | QPixmap
    source: QRectF
    limits: tuple
    ylim: tuple
    preview: bool
    auto_y: bool = False
    complete_y: bool = False

    def pan(self, limits, ylim, width, height, dpr):
        """Crop a native-resolution pan buffer without changing its scale."""
        a, b = self.limits
        lo, hi = self.ylim
        left, right = limits
        bottom, top = ylim
        if not (a <= left < right <= b and (self.complete_y or lo <= bottom < top <= hi)):
            return None
        x_scale = self.source.width() / (b - a)
        y_scale = self.source.height() / (hi - lo)
        w, h = width * dpr, height * dpr
        if not (isclose((right - left) * x_scale, w, abs_tol=1.e-6)
                and isclose((top - bottom) * y_scale, h, abs_tol=1.e-6)):
            return None
        source = QRectF(self.source.x() + (left - a) * x_scale,
                        self.source.y() + (hi - top) * y_scale, w, h)
        return CurveImage(self.raster, source, limits, ylim, False)

    def draw(self, painter, area):
        """Draw at the viewport the axes already represent."""
        painter.save()
        painter.setClipRect(area, Qt.ClipOperation.IntersectClip)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, self.preview)
        if isinstance(self.raster, QImage):
            painter.drawImage(area, self.raster, self.source)
        else:
            painter.drawPixmap(area, self.raster, self.source)
        painter.restore()


@dataclass(frozen=True, slots=True)
class SeriesView:
    limits: tuple
    width: float
    height: float
    ratio: float
    colors: dict
    weight: float
    log: bool
    zero: bool
    fixed_y: tuple | None
    manual_y: tuple | None
    fit_values: tuple
    preview: bool
    antialias: bool = True

    @property
    def pixel_size(self):
        return ceil(self.width * self.ratio), ceil(self.height * self.ratio)

    def _raster(self):
        image = QImage(*self.pixel_size, QImage.Format.Format_ARGB32_Premultiplied)
        if image.isNull():
            raise MemoryError("Qt series image")
        image.setDevicePixelRatio(self.ratio)
        image.fill(Qt.GlobalColor.transparent)
        return image

    def _curves(self, painter, prepared, ylim, cancelled):
        curves = {key: row[1] for key, row in prepared.items()}
        plan = RenderPlan(self.width, self.height, curves, self.limits, ylim, self.colors)
        PainterRenderer(painter, weight=self.weight).draw_curves(plan, joined=True, cancelled=cancelled)

    def render(self, prepared, cancelled):
        ranges = [v for _, _, bounds in prepared.values() for v in bounds]
        if not ranges:
            return None
        a, b = self.limits
        manual = self.manual_y
        if manual is not None:
            manual = bound_y(manual, (pt[1] for _, curve, _ in prepared.values() for pt in curve
                                      if pt is not None and a <= pt[0] <= b))
        ylim = self.fixed_y or manual or auto_y(ranges + list(self.fit_values), self.log, zero=self.zero)
        image = self._raster()
        area = QRectF(0, 0, self.width, self.height)
        with QPainter(image) as painter:
            painter.setClipRect(area)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, self.antialias)
            self._curves(painter, prepared, ylim, cancelled)
        source = QRectF(0, 0, self.width * self.ratio, self.height * self.ratio)
        return CurveImage(image, source, self.limits, ylim, self.preview, self.fixed_y is None and manual is None,
                          covers_curves(prepared, ylim, self.height, self.weight))

    def render_pan(self, seed, margins, max_bytes, prepared, cancelled):
        """Cache the entire curve height for this X range when it fits."""
        a, b = self.limits
        lo, hi = self.fixed_y
        pixel = (hi - lo) / (self.height * self.ratio)
        if not isfinite(pixel) or pixel <= 0:
            return None
        origin = seed.ylim[0] if seed is not None else lo
        values = [y for rows in prepared for y in _vertical_values(rows)]
        if values:
            guard = (self.weight + 2) * self.ratio
            lower = (min(values) - origin) / pixel - guard
            upper = (max(values) - origin) / pixel + guard
        else:
            lower = upper = 0.
        if seed is not None:
            lower = min(lower, (seed.ylim[0] - origin) / pixel)
            upper = max(upper, (seed.ylim[1] - origin) / pixel)
        canvas = self
        complete = (isfinite(lower) and isfinite(upper) and
                    0 < ceil(upper) - floor(lower) <= max_bytes // (4 * self.pixel_size[0]))
        if complete:
            bottom, top = floor(lower), ceil(upper)
            lo, hi = origin + bottom * pixel, origin + top * pixel
            canvas = replace(self, height=(top - bottom) / self.ratio, fixed_y=(lo, hi))
        image = canvas._raster()
        scale_x, scale_y = canvas.width / (b - a), canvas.height / (hi - lo)
        with QPainter(image) as painter:
            if seed is not None:
                center = QRectF((seed.limits[0] - a) * scale_x, (hi - seed.ylim[1]) * scale_y,
                                seed.source.width() / self.ratio, seed.source.height() / self.ratio)
                seed.draw(painter, center)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, self.antialias)
            for ((left, right), _), data in zip(margins, prepared):
                painter.setClipRect(QRectF((left-a) * scale_x, 0, (right-left) * scale_x, canvas.height))
                canvas._curves(painter, data, (lo, hi), cancelled)
        source = QRectF(0, 0, canvas.width * self.ratio, canvas.height * self.ratio)
        return CurveImage(image, source, self.limits, (lo, hi), False, complete_y=complete)
