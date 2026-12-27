"""Compare the two reduction states within the current integration windows."""

from bisect import bisect_left

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QSizePolicy

from .controls import shown
from .drift_plot import _CENTER, _INK, _MUTED, _limits
from laicp.figure import _isotope, _linear
from laicp.navigation import axis
from laicp.language import tr
from .plot import _AXIS, _Graph, _curve, _font, _line


_LINES = {
    "before": ("До", "#749bd0", 1.25),
    "after": ("После", "#1a9c8b", 1.25),
    "fit_before": ("Тренд до", "#65379c", 2.2),
    "fit_after": ("Тренд после", "#d25914", 2.2),
}


def _pen(key, scale):
    _, color, width = _LINES[key]
    pen = QPen(QColor(color), width * scale)
    if key == "fit_after":
        pen.setDashPattern([3, 2])
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


class LocalDriftPlot(_Graph):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(480, 320)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.set_data(None, "", "")

    def set_graph_settings(self, options):
        super().set_graph_settings(options)
        self._image = self._hover = None
        self._areas = {}

    def set_data(self, data, channel, name):
        self._data = data
        self._title = f"{_isotope(channel)}  ·  {name}"
        self._image = self._hover = None
        self._areas = {}
        self.update()

    def paintEvent(self, event):
        dpr = self.devicePixelRatioF()
        if (self._image is None or self._image.size() != self.size() * dpr
                or self._image.devicePixelRatio() != dpr):
            self._image = QPixmap(self.size() * dpr)
            self._image.setDevicePixelRatio(dpr)
            self._image.fill(Qt.GlobalColor.white)
            with QPainter(self._image) as p:
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                p.setFont(self.font())
                self._draw(p)
        with QPainter(self) as p:
            p.drawPixmap(0, 0, self._image)
            if self._hover:
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                self._bubble(p, *self._hover)

    def _draw(self, p):
        _font(p)
        if not self._data or not self._data.get("bg"):
            p.setPen(QColor(_MUTED))
            p.drawText(self.rect(), _CENTER, tr("Нет данных для выбранного канала."))
            return
        x = self.width() - 13
        for key in reversed(_LINES):
            label = tr(_LINES[key][0])
            x -= p.fontMetrics().horizontalAdvance(label)
            p.setPen(QColor(_INK))
            p.drawText(QPointF(x, 18), label)
            p.setPen(_pen(key, self._line_width))
            p.drawLine(QPointF(x - 26, 14), QPointF(x - 6, 14))
            x -= 40
        _font(p, 13, True)
        p.setPen(QColor(_INK))
        p.drawText(QPointF(12, 18), p.fontMetrics().elidedText(
            self._title, Qt.TextElideMode.ElideRight, x - 12))

        left = round(76 * self._space)
        top = 52 + round(14 * (self._space - 1))
        area = QRectF(left, top, self.width() - left - 20, self.height() - top - 44 * self._space)
        bottom = area
        if self._data.get("signal") is not None:
            gap = 48 * self._space
            area.setHeight((area.height() - gap) / 2)
            bottom = area.translated(0, area.height() + gap)
            self._panel(p, area, "bg", "Фон, CPS")
            self._panel(p, bottom, "signal", "Чистый сигнал, CPS")
        else:
            self._panel(p, area, "bg", "Фон холостой пробы, CPS")
        p.setPen(QColor(_INK))
        self._x_title(p, bottom, "Время от начала измерения, с")

    def _panel(self, p, area, key, title):
        window = self._data[key]
        times = window["time"]
        title = tr(title)
        self._axis_font(p, 12, True)
        p.setPen(QColor(_INK))
        p.drawText(QPointF(12, area.top() - 10), title)
        title_end = 12 + p.fontMetrics().horizontalAdvance(title)
        if len(times) < 2:
            p.drawText(area, _CENTER, tr("Недостаточно отсчётов для тренда."))
            return
        self._areas[key] = area
        start, end = times[0], times[-1]
        lo, hi = _limits([v for k in _LINES for v in window[k]], 0.09)

        def px(t):
            return area.left() + axis(start, end, area.width()).x(t)

        def py(v):
            return area.bottom() - axis(lo, hi, area.height()).x(v)

        _font(p, 11)
        if window["before"] == window["after"]:
            p.setPen(QColor(_MUTED))
            note = p.fontMetrics().elidedText(tr("Значения до и после совпадают"), Qt.TextElideMode.ElideRight,
                                             max(0, int(area.right() - title_end - 10)))
            p.drawText(QPointF(area.right() - p.fontMetrics().horizontalAdvance(note), area.top() - 10), note)
        self._axis_font(p, 11)
        for v in _linear(lo, hi, max(2, area.height() / (35 * self._space))):
            self._y_tick(p, area, py(v), v)
        for v in self._horizontal_ticks(start, end, area.width() / (86 * self._space)):
            x = px(v)
            if self._grid:
                _line(p, x, area.top(), x, area.bottom(), "#e4ebf1")
            self._x_tick(p, area, x, v)
        _line(p, area.left(), area.top(), area.left(), area.bottom(), _AXIS, False)
        _line(p, area.left(), area.bottom(), area.right(), area.bottom(), _AXIS, False)

        pixel = (end - start) / area.width() if len(times) > 3 * area.width() else 0
        for series in ("before", "after"):
            points = _curve(times, window[series], 0, len(times), pixel, False)
            path = QPainterPath()
            for i, (t, value) in enumerate(points):
                (path.lineTo if i else path.moveTo)(px(t), py(value))
            p.setPen(_pen(series, self._line_width))
            p.drawPath(path)
        # A dashed second fit keeps both lines legible when they coincide.
        for series in ("fit_before", "fit_after"):
            first, last = window[series]
            p.setPen(_pen(series, self._line_width))
            p.drawLine(QPointF(area.left(), py(first)), QPointF(area.right(), py(last)))

    def mouseMoveEvent(self, event):
        pos = event.position()
        hover = None
        for key, area in self._areas.items():
            if area.contains(pos):
                t = self._data[key]["time"]
                value = axis(t[0], t[-1], area.width()).time_at(pos.x() - area.left())
                j = min(len(t) - 1, bisect_left(t, value))
                if j and value - t[j-1] < t[j] - value:
                    j -= 1
                hover = key, j
                break
        if self._hover != hover:
            self._hover = hover
            self.update()

    def leaveEvent(self, event):
        self._hover = None
        self.update()

    def _bubble(self, p, key, i):
        area, window = self._areas[key], self._data[key]
        t = window["time"]
        fraction = (t[i] - t[0]) / (t[-1] - t[0])
        x = area.left() + fraction * area.width()
        _line(p, x, area.top(), x, area.bottom(), _MUTED)
        w, h = 213, 111
        x = x + 12 if x + w + 14 < self.width() else x - w - 12
        y = area.center().y() - h / 2
        p.setPen(QColor("#cbd5e1"))
        p.setBrush(QColor(255, 255, 255, 248))
        p.drawRoundedRect(QRectF(x, y, w, h), 6, 6)
        _font(p, 12, True)
        p.setPen(QColor(_INK))
        p.drawText(QPointF(x + 10, y + 19), shown(t[i]) + tr(" с  ·  CPS"))
        _font(p)
        for j, series in enumerate(_LINES):
            if series.startswith("fit_"):
                a, b = window[series]
                value = a + fraction * (b - a)
            else:
                value = window[series][i]
            baseline = y + 39 + 19 * j
            p.setPen(_pen(series, self._line_width))
            p.drawLine(QPointF(x + 10, baseline - 4), QPointF(x + 28, baseline - 4))
            p.setPen(QColor(_INK))
            p.drawText(QPointF(x + 34, baseline), tr(_LINES[series][0]))
            text = shown(value)
            p.drawText(QPointF(x + w - 10 - p.fontMetrics().horizontalAdvance(text), baseline), text)
