"""A Qt CPU target for a toolkit-neutral line plan. No scientific imports."""
from functools import lru_cache

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen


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
            if plan.fast:
                p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            for key, curve in plan.curves.items():
                color = plan.colors.get(key, "#0072b2")
                p.setPen(_pen(color, 1.0 if plan.fast else self.weight))
                path = QPainterPath()
                isolated = []
                for i, point in enumerate(curve):
                    if point is None:
                        # Keep a real break. On a thin preview pen a compound
                        # path is cheaper than thousands of individual strokes.
                        if self.split and not plan.fast:
                            p.drawPath(path)
                            path = QPainterPath()
                        continue
                    x = self.left + plan.x(point[0])
                    y = self.top + plan.y(point[1])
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
