"""Time-aligned background and net-signal views of the drift preview."""

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy

from .controls import shown
from laicp.figure import _isotope, _linear
from laicp.navigation import axis
from laicp.language import tr
from .plot import _AXIS, _Graph, _font, _line
from laicp.shell import KINDS, ROLES
from laicp.trend_metrics import EMPTY, FIELDS, TITLES


_INK, _MUTED = "#263752", "#536478"
_ACTIVE, _CONTROL = "#783caa", "#bd6317"
_BEFORE, _AFTER = "#416ba4", "#008577"
_MODEL, _BLANK = "#70429c", "#ad426d"
_CENTER = Qt.AlignmentFlag.AlignCenter


def _limits(values, padding):
    a, b = min(values), max(values)
    pad = (b - a) * padding or abs(a) * 0.1 or 1
    return a - pad, b + pad


def _symbol(p, point, before):
    p.setPen(QPen(QColor(_BEFORE), 1.5) if before else Qt.PenStyle.NoPen)
    p.setBrush(QColor("white" if before else _AFTER))
    if before:
        p.drawEllipse(point, 3.8, 3.8)
    else:
        p.drawRect(QRectF(point.x() - 2.4, point.y() - 2.4, 4.8, 4.8))
    p.setBrush(Qt.BrushStyle.NoBrush)


def _blank(p, point, outside=0):
    offsets = [(0, -5), (4, 0), (0, 5), (-4, 0)]
    if outside:
        offsets = [(0, -5 * outside), (5, 4 * outside), (-5, 4 * outside)]
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(_BLANK))
    p.drawPolygon(QPolygonF([point + QPointF(dx, dy) for dx, dy in offsets]))
    p.setBrush(Qt.BrushStyle.NoBrush)


class DriftPlot(_Graph):
    selected = Signal(int)
    activated = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(480, 320)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.set_rows([], "", None, True)

    def set_graph_settings(self, options):
        super().set_graph_settings(options)
        self._points, self._labels, self._controls = {}, [], []
        self._hover = None

    def set_rows(self, rows, channel, active, clock, background_rows=None, metric="net", show_model=True):
        self._metric = metric
        self._signal_keys = FIELDS[metric]
        self._rows = sorted(rows, key=lambda row: row["time"])
        self._background = self._rows if background_rows is None else list(background_rows)
        combined = {r["index"]: r for r in self._rows + self._background}
        self._all_rows = sorted(combined.values(), key=lambda row: row["time"])
        self._channel, self._active = _isotope(channel), active
        self._xlabel = "Время от начала серии, с" if clock else "Условное время серии, с"
        self._samples = any(r["role"] == "sample" for r in self._rows)
        role = "sample" if self._samples else "reference"
        self._net_rows = [r for r in self._rows if r["role"] == role]
        self._blanks = [r for r in self._background if r["role"] == "blank"]
        self._anchors = [r for r in self._background if r["role"] != "blank"]
        self._bg_keys = ("bg_local", "bg")
        if show_model and any(r.get("bg_model") is not None for r in self._anchors):
            self._bg_keys += ("bg_model",)
        self._outside = {}
        self._bg_range = self._background_range()
        self._points, self._labels, self._controls = {}, [], []
        self._hover = None
        self.unsetCursor()
        self.update()

    def _background_range(self):
        values = [r[k] for r in self._anchors for k in self._bg_keys if r.get(k) is not None]
        blanks = [r["bg_local"] for r in self._blanks]
        if not values:
            return _limits(blanks, 0.13) if blanks else None
        # A high blank should not flatten the changes in the actual windows.
        lo, hi = _limits(values, 0.13)
        margin = (hi - lo) / 2
        values.extend(v for v in blanks if lo - margin <= v <= hi + margin)
        lo, hi = _limits(values, 0.13)
        for r in self._blanks:
            if not lo <= r["bg_local"] <= hi:
                self._outside[r["index"]] = 1 if r["bg_local"] > hi else -1
        return lo, hi

    def paintEvent(self, event):
        self._points, self._labels, self._controls = {}, [], []
        with QPainter(self) as p:
            p.fillRect(self.rect(), Qt.GlobalColor.white)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            _font(p)
            if not self._all_rows:
                p.setPen(QColor(_MUTED))
                p.drawText(self.rect(), _CENTER, tr("Нет включённых измерений для выбранного канала."))
                return

            _font(p, 11, True)
            height = max(p.fontMetrics().horizontalAdvance(r["name"]) for r in self._all_rows)
            extra = round(14 * (self._space - 1))
            top = 43 + extra + min(height, 120, self.height() // 4)
            gap = 36 + extra
            h = (self.height() - top - gap - 44 * self._space) / 2
            left = round(76 * self._space)
            upper = QRectF(left, top, self.width() - left - 20, h)
            lower = upper.translated(0, h + gap)
            times = [r[k] for r in self._all_rows for k in ("bg_time", "time")]
            lo, hi = _limits(times, 10 / upper.width())

            def px(t):
                return upper.left() + axis(lo, hi, upper.width()).x(t)

            self._header(p, 17 + extra, True)
            self._names(p, upper, px, 26 + extra)
            self._header(p, lower.top() - 14, False)
            self._axis_font(p, 11)
            for value in self._horizontal_ticks(lo, hi, upper.width() / (86 * self._space)):
                x = px(value)
                if self._grid:
                    for area in (upper, lower):
                        _line(p, x, area.top(), x, area.bottom(), "#e4ebf1")
                self._x_tick(p, lower, x, value)
            p.setPen(QColor(_INK))
            self._x_title(p, lower, self._xlabel)
            self._panel(p, upper, px, self._anchors, self._bg_keys)
            self._panel(p, lower, px, self._net_rows, self._signal_keys)
            if self._hover is not None:
                self._bubble(p, self._hover, px(self._hover["time"]))

    def _header(self, p, y, background):
        title = "Чистый сигнал образцов" if self._samples else "Чистый сигнал стандартов"
        if not self._net_rows:
            title = "Чистый сигнал"
        lower = tr(title) + ", CPS" if self._metric == "net" else tr(TITLES[self._metric])
        compact = self.width() < 660 * self._space
        labels = [("before", "До" if compact else "До коррекции"),
                  ("after", "После" if compact else "После коррекции")]
        if background:
            labels = []
            if self._anchors:
                labels += [("before", "Измер." if compact else "Измеренный"),
                           ("after", "Прим." if compact else "Применённый")]
            if "bg_model" in self._bg_keys:
                labels.append(("model", "Модель"))
            if self._blanks:
                labels.append(("blank", "Хол." if compact else "Холостые"))
                if self._outside and not compact:
                    labels.append(("outside", "Вне шкалы"))
            if any(r["control"] for r in self._background):
                labels.append(("control", "Контр." if compact else "Контроль"))
        elif not self._net_rows:
            labels = []
        _font(p, 11 if compact else 12)
        x = self.width() - 14
        for marker, text in reversed(labels):
            text = tr(text)
            x -= p.fontMetrics().horizontalAdvance(text)
            p.setPen(QColor(_INK))
            p.drawText(QPointF(x, y), text)
            x -= 13 if compact else 16
            if marker == "control":
                _line(p, x, y - 11, x, y + 3, _CONTROL)
            elif marker in ("blank", "outside"):
                _blank(p, QPointF(x, y - 4), int(marker == "outside"))
            elif marker == "model":
                _line(p, x - 10, y - 4, x + 10, y - 4, _MODEL, width=self._line_width)
            else:
                before = marker == "before"
                if before or not background:
                    _line(p, x - 10, y - 4, x + 10, y - 4, _BEFORE if before else _AFTER,
                          not background and before, self._line_width)
                _symbol(p, QPointF(x, y - 4), before)
            x -= 18 if compact else 26
        self._axis_font(p, 12, True)
        p.setPen(QColor(_INK))
        caption = self._channel + tr("  ·  Фон, CPS") if background else lower
        p.drawText(QPointF(12, y), p.fontMetrics().elidedText(caption, Qt.TextElideMode.ElideRight,
                                                               max(0, x - 14)))

    def _names(self, p, area, px, top):
        # Keep names in time order. Only move the labels, never their measurements.
        pitch = 15
        capacity = max(1, int(area.width() / pitch))
        step = (len(self._all_rows) + capacity - 1) // capacity
        visible = [max(self._all_rows[i:i+step], key=lambda r: (r["index"] == self._active, r["control"]))
                   for i in range(0, len(self._all_rows), step)]
        edge = area.left() + pitch / 2
        for j, r in enumerate(visible):
            center = px(r["time"])
            last = area.right() - (len(visible) - j - 0.5) * pitch
            x = max(edge, min(last, center))
            edge = x + pitch
            active = r["index"] == self._active
            color = _ACTIVE if active else _CONTROL if r["control"] else _MUTED
            y = area.top() - 13
            _line(p, x, y + 2, center, area.top() - 2, color, False)
            self._labels.append((QRectF(x - pitch / 2, top, pitch, y - top + 2), r))
            p.save()
            p.translate(x, y)
            p.rotate(-90)
            _font(p, 11, active or r["control"])
            p.setPen(QColor(color))
            name = p.fontMetrics().elidedText(r["name"], Qt.TextElideMode.ElideRight, int(y - top))
            p.drawText(QPointF(0, 4), name)
            p.restore()

    def _panel(self, p, area, px, rows, keys):
        self._axis_font(p, 11)
        background = keys[0] == "bg_local"
        if background:
            limits = self._bg_range
        else:
            data = [r[k] for r in rows for k in keys if r.get(k) is not None]
            limits = _limits(data, 0.13) if data else None
        if not limits:
            p.setPen(QColor(_MUTED))
            p.drawText(area, _CENTER | Qt.TextFlag.TextWordWrap,
                       tr("Нет значений фона." if background else EMPTY[self._metric]))
            return
        lo, hi = limits

        def py(v):
            return area.bottom() - axis(lo, hi, area.height()).x(v)

        for value in _linear(lo, hi, max(2, area.height() / (32 * self._space))):
            self._y_tick(p, area, py(value), value)
        _line(p, area.left(), area.top(), area.left(), area.bottom(), _AXIS, False)
        _line(p, area.left(), area.bottom(), area.right(), area.bottom(), _AXIS, False)
        for r in self._background if background else self._rows:
            x = px(r["time"])
            if r["index"] == self._active:
                p.fillRect(QRectF(x - 5, area.top(), 10, area.height()), QColor("#f2eafb"))
            if r["control"]:
                _line(p, x, area.top(), x, area.bottom(), _CONTROL)
                self._controls.append((QRectF(x - 4, area.top(), 8, area.height()), r))

        markers = []
        for key in keys:
            t = "bg_time" if key in ("bg_local", "bg_model") else "time"
            before = key == keys[0]
            path = QPainterPath()
            restart = True
            for r in sorted(rows, key=lambda row: row[t]):
                if r.get(key) is None:
                    restart = True
                    continue
                point = QPointF(px(r[t]), py(r[key]))
                self._points[r["index"], key] = point
                if key != "bg_model":
                    markers.append((point, before, r["index"] == self._active))
                if restart:
                    path.moveTo(point)
                else:
                    path.lineTo(point)
                restart = False
            # Applied backgrounds are individual estimates at the signal times.
            if key != "bg":
                pen = QPen(QColor(_BEFORE if before else _AFTER), 1.5 * self._line_width)
                if key == "bg_model":
                    pen = QPen(QColor(_MODEL), 1.15 * self._line_width)
                    pen.setDashPattern([3, 4])
                elif not background and before:
                    pen.setDashPattern([4, 3])
                p.setPen(pen)
                p.drawPath(path)
        for point, before, active in markers:
            _symbol(p, point, before)
            if active:
                p.setPen(QPen(QColor(_ACTIVE), 1.5))
                p.drawEllipse(point, 6, 6)
        if background:
            for r in self._blanks:
                outside = self._outside.get(r["index"], 0)
                y = py(r["bg_local"])
                if outside:
                    y = area.top() + 6 if outside > 0 else area.bottom() - 6
                point = QPointF(px(r["bg_time"]), y)
                self._points[r["index"], "bg_local"] = point
                _blank(p, point, outside)
                if r["index"] == self._active:
                    p.setPen(QPen(QColor(_ACTIVE), 1.5))
                    p.drawEllipse(point, 7, 7)

    def _hit(self, pos):
        for rect, row in self._labels:
            if rect.contains(pos):
                return row
        distance, index = min((((point - pos).manhattanLength(), i)
                               for (i, _), point in self._points.items()), default=(float("inf"), None))
        if index is not None and distance <= 9:
            return next((r for r in self._all_rows if r["index"] == index), None)
        return next((r for rect, r in self._controls if rect.contains(pos)), None)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            row = self._hit(event.position())
            if row:
                self.selected.emit(row["index"])

    def mouseDoubleClickEvent(self, event):
        row = self._hit(event.position())
        if event.button() == Qt.MouseButton.LeftButton and row:
            self.activated.emit(row["index"])

    def mouseMoveEvent(self, event):
        row = self._hit(event.position())
        if row is not self._hover:
            self._hover = row
            self.setCursor(Qt.CursorShape.PointingHandCursor if row else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, event):
        self._hover = None
        self.unsetCursor()
        self.update()

    def _bubble(self, p, row, anchor):
        role = tr("Контрольный стандарт" if row["control"] else ROLES[row["role"]])
        if row["index"] in self._outside:
            role += tr(" вне шкалы")
        detail = f'{role}  ·  {tr(KINDS[row["kind"]])}  ·  {self._channel}'
        values = [(tr("Время фона, с"), "bg_time"), (tr("Измеренный фон, CPS"), "bg_local")]
        if row["role"] != "blank":
            if row.get("bg_model") is not None:
                values.append((tr("Модель фона, CPS"), "bg_model"))
            unit = {"net": ", CPS", "ratio": "", "rsd": ", %", "sensitivity": ", CPS/ppm"}[self._metric]
            if self._metric == "ratio" and row.get("internal"):
                detail += " / " + _isotope(row["internal"])
            values.extend([(tr("Время сигнала, с"), "time"), (tr("Применённый фон, CPS"), "bg"),
                           (tr("До коррекции")+unit, self._signal_keys[0]),
                           (tr("После коррекции")+unit, self._signal_keys[1])])
        width, height = 265, 55 + len(values) * 19
        x = anchor + 16 if anchor + width + 18 < self.width() else anchor - width - 16
        x = max(2, x)
        y = (self.height() - height) / 2
        p.setPen(QColor("#cbd5e1"))
        p.setBrush(QColor(255, 255, 255, 248))
        p.drawRoundedRect(QRectF(x, y, width, height), 6, 6)
        _font(p, 12, True)
        p.setPen(QColor(_INK))
        name = p.fontMetrics().elidedText(row["name"], Qt.TextElideMode.ElideRight, width - 20)
        p.drawText(QPointF(x + 10, y + 19), name)
        _font(p)
        p.setPen(QColor(_MUTED))
        p.drawText(QPointF(x + 10, y + 37), detail)
        p.setPen(QColor(_INK))
        for i, (title, key) in enumerate(values):
            baseline = y + 57 + i * 19
            p.drawText(QPointF(x + 10, baseline), title)
            text = shown(row.get(key))
            p.drawText(QPointF(x + width - 10 - p.fontMetrics().horizontalAdvance(text), baseline), text)
