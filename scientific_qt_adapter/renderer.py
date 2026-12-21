"""A Qt CPU target for a toolkit-neutral line plan. No scientific imports."""
from functools import lru_cache
import mmap

from PySide6.QtCore import QLineF, QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainterPath, QPen


def pan_image(width, height, ratio):
    """One writable mapping shared by the raster painter and QWidget blit."""
    fmt = QImage.Format.Format_ARGB32_Premultiplied
    try:
        pixels = mmap.mmap(-1, width * height * 4)
        image = QImage(pixels, width, height, width * 4, fmt)
        # Keep the backing store alive even on bindings that borrow the buffer.
        image._mapping = pixels
    except (OSError, OverflowError, MemoryError, TypeError, ValueError):
        image = QImage(width, height, fmt)
    if image.isNull():
        raise MemoryError("Qt pan image")
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.GlobalColor.transparent)
    return image


@lru_cache(maxsize=256)
def _pen(color, weight):
    pen = QPen(QColor(color), weight)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _segments(painter, curve, color, weight, left, bottom, x0, y0, sx, sy):
    """Submit disconnected segments with overlapping ends, including sharp turns."""
    pen = QPen(QColor(color), weight)
    # Round caps tessellate two arcs per segment in Qt's CPU rasterizer.
    # Square ends overlap at joins without changing the configured width.
    pen.setCapStyle(Qt.PenCapStyle.SquareCap)
    painter.setPen(pen)
    lines, dots = [], []
    previous = None
    for i, point in enumerate(curve):
        if point is None:
            previous = None
            continue
        x = left + (point[0]-x0)*sx
        y = bottom - (point[1]-y0)*sy
        if previous is not None:
            lines.append(QLineF(px, py, x, y))
            if len(lines) == 8192:
                painter.drawLines(lines)
                lines.clear()
        elif i+1 == len(curve) or curve[i+1] is None:
            dots.append(QPointF(x, y))
        px, py, previous = x, y, point
    if lines:
        painter.drawLines(lines)
    if dots:
        pen.setWidthF(weight + 2)
        painter.setPen(pen)
        painter.drawPoints(dots)


class PainterRenderer:
    """Draw into the caller's clipped plot area, leaving axes and tools to the host."""
    def __init__(self, painter, left=0, top=0, *, weight=1.55, split=True):
        self.painter = painter
        self.left, self.top = left, top
        self.weight, self.split = weight, split

    def render(self, plan, chart, *, lang="ru"):
        p = self.painter
        p.save()
        try:
            x0, x1 = plan.xlim
            y0, y1 = plan.ylim
            sx, sy = plan.width/(x1-x0), plan.height/(y1-y0)
            bottom = self.top + plan.height
            for key, curve in plan.curves.items():
                color = plan.colors.get(key, "#0072b2")
                if self.split and chart.joined and len(curve) >= 1024:
                    _segments(p, curve, color, self.weight, self.left, bottom, x0, y0, sx, sy)
                    continue
                p.setPen(_pen(color, self.weight))
                path = QPainterPath()
                isolated = []
                for i, point in enumerate(curve):
                    if point is None:
                        # Each run starts with moveTo, even on a compound path.
                        if self.split:
                            p.drawPath(path)
                            path = QPainterPath()
                        continue
                    x = self.left + (point[0]-x0)*sx
                    y = bottom - (point[1]-y0)*sy
                    if i == 0 or curve[i-1] is None:
                        path.moveTo(x, y)
                        if i + 1 == len(curve) or curve[i+1] is None:
                            if plan.fast:
                                isolated.append(QPointF(x, y))
                            else:
                                path.addEllipse(QPointF(x, y), 1, 1)
                    else:
                        path.lineTo(x, y)
                p.drawPath(path)
                if isolated:
                    p.drawPoints(isolated)
        finally:
            p.restore()
