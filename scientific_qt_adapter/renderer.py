"""A Qt CPU target for a toolkit-neutral line plan. No scientific imports."""
from functools import lru_cache

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainterPath, QPen


@lru_cache(maxsize=256)
def _pen(color, weight):
    pen = QPen(QColor(color), weight)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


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
            # Motion changes sampling density, never the chosen pen width.
            x0, x1 = plan.xlim
            y0, y1 = plan.ylim
            sx, sy = plan.width/(x1-x0), plan.height/(y1-y0)
            bottom = self.top + plan.height
            for key, curve in plan.curves.items():
                color = plan.colors.get(key, "#0072b2")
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
