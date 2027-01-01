"""Interactive trace, profile and FFT display. Reduction affects the screen only."""

import math
from concurrent.futures import CancelledError, Future
from dataclasses import dataclass, replace
from functools import partial
from time import monotonic, thread_time_ns

from laicp.display.series import Chart, RenderPlan, curve as _curve, auto_y as _auto_y, prepare_curves
from laicp.display.motion import MotionPreview
from laicp.display.axis import number, positions, timeline_labels
from laicp.typography import FONT
from .rendering.renderer import PainterRenderer, pan_image
from .rendering.series_frame import CurveImage, FULL_HD, SeriesView, covers_curves, raster_ratio
from .rendering.frame import FrameBridge, application_group
from bisect import bisect_left, bisect_right

from PySide6.QtCore import QEvent, QPointF, QRectF, QSizeF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPen, QPixmap, QRegion
from PySide6.QtWidgets import QApplication, QSizePolicy, QToolTip, QWidget

from laicp.figure import _isotope, _linear, _tick
from laicp.language import tr
from laicp import navigation
from laicp.navigation import axis, bound_x, bound_y, pan, trackpad_view, zoom_x


_ZONES = {"bg": ("Фон", "#707db0"), "signal": ("Сигнал", "#078b7c")}
_CENTER = Qt.AlignmentFlag.AlignCenter
_AXIS = "#708296"
_MASK_INK = "#c44952"
_PREVIOUS_LAYER_BYTES = 24 * 1024**2
_PAN_WIDTH = 1.5
_PAN_HEIGHT = 1.25
_PAN_BYTES = 32 * 1024**2
ZOOM_STEP = getattr(navigation, "ZOOM_STEP", 1.15)


@dataclass(frozen=True, slots=True)
class _SeriesFrameJob:
    future: Future
    size: QSizeF
    dpr: float
    view: SeriesView
    kind: str


def _pan_size(size):
    width, height, ratio = size
    return math.ceil(width * _PAN_WIDTH * ratio), math.ceil(height * _PAN_HEIGHT * ratio)


def _between(current, target, frame):
    return all(min(a, b) <= c <= max(a, b) for a, b, c in zip(current, target, frame))


def _rasterize_pan(curves, limits, size, yrange, line_width, colors):
    """Pure raster work. Only the GUI thread may access the widget or a QPixmap."""
    width, height, ratio = size
    lo, hi = yrange
    pad = (hi - lo) * (_PAN_HEIGHT - 1) / 2
    key = (lo - pad, hi + pad, (line_width, tuple(colors.get(k) for k in curves)))
    layer = pan_image(*_pan_size(size), ratio)
    plan = RenderPlan(width*_PAN_WIDTH, height*_PAN_HEIGHT, curves, limits, key[:2], colors, fast=True)
    chart = Chart("", (), {}, colors, {}, "", "", joined=True)
    with QPainter(layer) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        PainterRenderer(painter, weight=1.55*line_width).render(plan, chart)
    return key, layer


def _heat_colors():
    stops = [(35, 18, 74), (83, 39, 139), (160, 64, 144), (236, 117, 87), (255, 227, 128)]
    return [QColor(*(round(x + (y - x) * n / 63) for x, y in zip(a, b))).rgb()
            for a, b in zip(stops, stops[1:]) for n in range(64)]


_HEAT = _heat_colors()


def heat_key():
    """Use exactly the same colors as the heat map pixels."""
    image = QImage(96, 10, QImage.Format_RGB32)
    for x in range(image.width()):
        rgb = _HEAT[round(255 * x / (image.width() - 1))]
        for y in range(image.height()):
            image.setPixel(x, y, rgb)
    return QPixmap.fromImage(image)


def _fit_value(y0, y1, u):
    """Interpolate from the nearer endpoint to preserve tiny positive knots."""
    return y0 + u*(y1-y0) if u <= .5 else y1 + (1-u)*(y0-y1)




def _font(painter, size=12, bold=False):
    font = painter.font()
    font.setFamily(FONT)
    font.setPixelSize(size)
    font.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    painter.setFont(font)


def _tick_label(painter, value, width, notation=None, scientific=False):
    for precision in (9, 6, 5, 4, 3):
        text = (number(value, notation, precision, scientific=scientific) if notation else
                _tick(float(f"{value:.{precision}g}")))
        if painter.fontMetrics().horizontalAdvance(text) <= width:
            return text
    return number(value, notation, 2, scientific=scientific) if notation else f"{value:.2g}"


def _line(painter, x, y, u, v, color, dashed=True, width=1):
    pen = QPen(QColor(color), width)
    if dashed:
        pen.setDashPattern([3, 4])
    painter.setPen(pen)
    painter.drawLine(QPointF(x, y), QPointF(u, v))


class _Graph(QWidget):
    """Display preferences shared by the signal and both drift views."""

    def __init__(self, parent=None):
        super().__init__(parent)
        font = self.font()
        font.setFamily(FONT)
        self.setFont(font)
        self.setProperty("helpTopic", "plot")
        from .display_options import graph_settings
        self._grid = True
        self._sample_scale = self._axis_scale = self._line_width = 1.
        self._read_options(graph_settings())

    def _read_options(self, options):
        self._grid = options.get("grid", self._grid)
        self._line_width = options.get("line_width", self._line_width)
        self._sample_scale = options.get("sample_scale", self._sample_scale)
        self._axis_scale = options.get("axis_scale", self._axis_scale)
        self._x_step = options.get("x_step")
        self._y_notation = options.get("y_notation", "power")
        # Reserve room for large labels without shrinking the default margins.
        self._space = max(1., self._axis_scale)

    def set_graph_settings(self, options):
        self._read_options(options)
        self.update()

    def _axis_font(self, painter, size=12, bold=False):
        _font(painter, round(size * self._axis_scale), bold)

    def _x_tick(self, p, area, x, value):
        p.setPen(QColor("#536478"))
        text = _tick_label(p, value, 72 * self._space)
        half = p.fontMetrics().horizontalAdvance(text) / 2
        center = min(x, self.width() - half - 3)
        w = 80 * self._space
        p.drawText(QRectF(center - w / 2, area.bottom() + 1, w, 20 * self._space), _CENTER, text)

    def _horizontal_ticks(self, lo, hi, target):
        return list(positions((lo, hi), target, step=self._x_step))

    def _x_title(self, p, area, title):
        p.setPen(QColor("#263449"))
        self._axis_font(p, 12, True)
        box = QRectF(area.left(), area.bottom() + 21 * self._space, area.width(), 20 * self._space)
        text = p.fontMetrics().elidedText(_isotope(tr(title)), Qt.TextElideMode.ElideRight, int(box.width()))
        p.drawText(box, _CENTER, text)

    def _y_tick(self, p, area, y, value, *, rotated_title=False, scientific=False):
        if self._grid:
            _line(p, area.left(), y, area.right(), y, "#dce4ec", value != 0)
        p.setPen(QColor("#536478"))
        left = 24 * self._space if rotated_title else 2
        width = area.left() - left - 7
        p.drawText(QRectF(left, y - 11 * self._space, width, 22 * self._space),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   _tick_label(p, value, width - 1, self._y_notation, scientific))


class Plot(_Graph):
    viewportChanged = Signal()
    cursorChanged = Signal(object)
    maskSelected = Signal(int, int)
    maskMoved = Signal(int, int, int)
    maskRemoved = Signal(int)
    windowsChanged = Signal(dict)
    windowsPreviewed = Signal(dict)
    pickChanged = Signal(str, str)
    measurementSelected = Signal(int)
    logToggleRequested = Signal()

    def __init__(self, parent=None, *, renderer=PainterRenderer, resource_group=None):
        super().__init__(parent)
        # Both the cached and the live paths cover the entire dirty region.
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self._renderer = renderer
        budget = application_group() if resource_group is None else None
        if budget is not None:
            resource_group = budget.child()
        self._frames = FrameBridge(self, resource_group=resource_group)
        self._motion = MotionPreview(resource_group=resource_group, shared=budget is not None)
        self.destroyed.connect(self._motion.close)
        if budget is not None:
            self.destroyed.connect(resource_group.close)
        self._strip = self._strip_reservation = None
        self._gesture_end = QTimer(self, singleShot=True, interval=110)
        self._gesture_end.timeout.connect(self._refresh)
        self._wheel_settle = QTimer(self, singleShot=True, interval=120)
        self._wheel_settle.timeout.connect(self._finish_wheel)
        self._series_poll = QTimer(self, singleShot=True, interval=6)
        self._series_poll.timeout.connect(self._finish_series_frame)
        self._series_exact_timer = QTimer(self, singleShot=True, interval=12)
        self._series_exact_timer.timeout.connect(self._submit_series_frame)
        self._series_idle_timer = QTimer(self, singleShot=True, interval=28)
        self._series_idle_timer.timeout.connect(self._prepare_series_ahead)
        self._series_image = self._series_overview = None
        self._series_target = self._series_target_y = self._series_job = None
        self._series_pointer = self._series_wheel_image = self._series_pan_image = None
        self._series_zoom = False
        self._series_last_input = 0.
        self._series_preview_limit = None
        self._series_preview_antialias = True
        self._fast = False
        self._transition = None
        self._frames.beforeFrame.connect(self._advance_view)
        self.setMinimumSize(230, 200)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._x = []
        self._xlabel = ""
        self._fft_limit = None
        self._zoom = None
        self._yview = self._yrange = None
        self._core_frame = None
        self._curve_axis = None
        self._prepared = {}
        self._hidden_series_layers = frozenset()
        self._layer = None
        self._recent_layers = []
        self._heatmap = False
        self._shared_scale = False
        self._masks = []
        self._lock_x = self._lock_y = False
        self.intervals_locked = False
        self._fixed_y = self._peer_x = self._peer_windows = self._reference = None
        self.picking = ""
        self._pick_start = None
        self._title_timer = QTimer(self, singleShot=True, timerType=Qt.TimerType.PreciseTimer)
        self._title_timer.timeout.connect(self.logToggleRequested.emit)
        self.set_data([], {}, {}, "", "")

    def present(self, chart, *, lang="ru", **overlays):
        """Apply the shared chart, retaining application-specific tools in this view."""
        self.set_data(chart.x, chart.series, chart.colors, chart.xlabel, chart.ylabel,
                      log=chart.log, **overlays)
        self._chart = chart

    def export_chart(self, title):
        from laicp.display.series import crop_chart
        chart = Chart(title, self._x, self._series, self._colors,
                      {k: self._series_label(k) for k in self._series}, self._xlabel, self._ylabel, self._log)
        return crop_chart(chart, self._zoom)

    def set_data(self, x: list, series: dict[str, list], colors: dict[str, str],
                 xlabel: str, ylabel: str, log: bool = False, windows: dict | None = None,
                 markers: list | None = None, error: str | None = None,
                 segments=None, active=None, separate=False, trends: dict | None = None,
                 heatmap=False, shared_scale=False, masks=None,
                 series_labels: dict[str, str] | None = None, fft_limit: float | None = None):
        self._stop_series_frames(clear=True)
        self._cancel_title_click()
        self._y_title_rect = QRectF()
        self.cancel_pick(restore=False)
        self._peer_x = self._peer_windows = self._reference = None
        if (self._xlabel != xlabel or getattr(self, "_ylabel", None) != ylabel
                or getattr(self, "_log", None) != log):
            self._fixed_y = None
        if self._fft_limit != fft_limit:
            self._fft_limit = fft_limit
            self._zoom = self._yview = None
        elif self._xlabel != xlabel or self._x != x:
            if self._lock_x and self._xlabel == xlabel and len(x) > 1 and len(self._x) > 1:
                left, right = self._limits
                self._zoom = bound_x(left, right - left, (x[0], x[-1]))
            else:
                self._zoom = None
            self._yview = None
        if (getattr(self, "_series", {}).keys() != series.keys()
                or getattr(self, "_log", None) != log or getattr(self, "_ylabel", None) != ylabel
                or getattr(self, "_separate", None) != separate
                or getattr(self, "_trends", {}).keys() != (trends or {}).keys()):
            self._yview = None
        self._heatmap, self._shared_scale = heatmap, shared_scale
        self._separate = separate or heatmap
        self._masks = masks or []
        self._mask_drag = self._mask_preview = self._mask_selected = self._mask_hot = None
        self._segments = segments or []
        self._active = active
        # Windows stay local to their trace, including while dragging. Only the
        # plotted times use the joined axis (which also contains gap samples).
        self._selected = next((s for s in self._segments if s["index"] == active), None)
        self._offset, self._length = 0, len(x)
        if self._selected:
            self._offset = self._selected.get("offset", bisect_left(x, self._selected["start"]))
            self._length = bisect_right(x, self._selected["end"]) - self._offset
        elif self._segments:
            windows = None
        if segments and not self._separate:
            self._motion.retain_if_equal(x, series, log)
        elif not len(x):
            self._motion.invalidate()
        self._chart = Chart("", x, series, colors, series_labels or {}, xlabel, ylabel, log, bool(segments))
        if getattr(self, "_frozen_axis", None) is not x and getattr(self, "_frozen_axis", None) is not None:
            self._frozen_axis = self._curve_axis = None
            self._prepared.clear()
        self._x, self._series, self._colors = x, series, colors
        # Sample names are project data. Never localize them or parse them as
        # isotope codes, even when a name happens to look like one.
        self._series_labels = {key: " ".join(name.splitlines()).replace("\t", " ")
                               for key, name in (series_labels or {}).items() if key in series and name.strip()}
        self._size_for_axes()
        self._xlabel, self._ylabel, self._log = xlabel, ylabel, log
        # None is read-only (e.g. FFT or a blank). An empty mapping is an
        # editable recording where neither integration range has been drawn.
        self._editable = windows is not None
        self._windows = {k: list(windows[k]) for k in _ZONES if k in windows} if windows else {}
        self._trends = trends or {}
        self._markers = markers or []
        self._error = error
        if len(x) < 2 or x[-1] <= x[0] or not series or any(len(y) != len(x) for y in series.values()):
            self._error = error or "Нет данных для выбранных каналов."
        if self._error or self._separate:
            self._layer = None
            self._recent_layers = []
        self._hover = self._pan = self._handle = self._moving = self._preview = None
        self.unsetCursor()
        self._refresh()

    def lock_axes(self, x, y):
        if y != self._lock_y:
            self._fixed_y = self._yrange if y and not self._separate and not self._error else None
            self._yview = None
        self._lock_x, self._lock_y = x, y
        self._refresh()

    def set_reference(self, data):
        self._reference = data
        self._refresh()

    def linked_cursor(self, x):
        if self._peer_x == x:
            return
        old, self._peer_x = self._peer_x, x
        if self._error:
            return
        lo, hi = self._limits
        dirty = QRegion()
        for value in (old, x):
            if value is not None and lo <= value <= hi:
                dirty |= QRegion(round(self._px(value))-3, 0, 7, self.height())
        if not dirty.isEmpty():
            self.update(dirty)

    def linked_windows(self, bounds):
        self._peer_windows = bounds if self._editable and bounds != self._windows else None
        self.update()

    def linked_zoom(self, zoom):
        if self._transition is not None or self._zoom != zoom:
            self._clear_mask_edit()
            self._zoom = zoom
            self._yview = self._hover = None
            self._refresh()

    def _refresh(self, *, motion=False):
        self._image = None
        self._fast = bool(motion and self._segments and not self._separate)
        if not motion:
            self._stop_series_frames()
            self._gesture_end.stop()
            self._wheel_settle.stop()
            self._transition = None
            self._release_strip()
        self._frames.request("motion" if motion else "final")

    def set_series_layers(self, hidden):
        hidden = frozenset(hidden)
        if hidden != self._hidden_series_layers:
            self._hidden_series_layers = hidden
            self._refresh()

    def set_series_preload(self, enabled):
        if hasattr(self._motion, "set_preload"):
            self._motion.set_preload(enabled)
            self._curve_axis = None
            self._refresh()

    def set_series_preview_full_hd(self, enabled):
        self._series_preview_limit = FULL_HD if enabled else None
        self._refresh()

    def clear_series_cache(self):
        self._stop_series_frames(clear=True)
        self._motion.invalidate()
        self._recent_layers.clear()

    def _cancel_series_job(self):
        if self._series_job is not None:
            self._motion.cancel_frame()
        self._series_poll.stop()
        self._series_job = None

    def _stop_series_frames(self, *, clear=False):
        self._cancel_series_job()
        self._series_exact_timer.stop()
        self._series_idle_timer.stop()
        self._series_target = self._series_target_y = None
        self._series_wheel_image = self._series_pan_image = None
        self._series_zoom = False
        if clear:
            self._series_image = self._series_overview = None

    def _series_frame_on_path(self, view):
        if self._series_target is None or not _between(self._limits, self._series_target, view.limits):
            return False
        if view.manual_y == self._series_target_y:
            return True
        return (self._pan is not None and view.manual_y is not None and self._series_target_y is not None
                and _between(self._yrange, self._series_target_y, view.manual_y))

    def _same_wheel_view(self, wanted, prepared):
        # A tiny pointer movement between hover and the notch can displace the
        # zoom anchor by less than one physical pixel.
        pixels = max(1., self._area.width() * self.devicePixelRatioF())
        tolerance = (wanted[1] - wanted[0]) / pixels
        return all(abs(a - b) <= tolerance for a, b in zip(wanted, prepared))

    def _can_render_series_frame(self):
        return (self._series_image is not None and not self._separate and bool(self._segments)
                and not self._reference and self._series_layer_visible("curves")
                and self._motion.has_saved_index())

    def _queue_series_frame(self, limits, manual_y=None, *, settle_pan=False, wheel=False):
        if not self._can_render_series_frame():
            return False
        self._series_last_input = monotonic()
        self._transition = self._hover = None
        self._fast = False
        self._wheel_settle.stop()
        self._gesture_end.stop()
        self._series_idle_timer.stop()
        self._release_strip()
        self._series_zoom = True
        self._series_target, self._series_target_y = limits, manual_y
        current = self._series_image
        if (settle_pan or self._yview != manual_y
                or (manual_y is None and self._fixed_y is None and not current.auto_y)):
            current = None
        for cached in (current, self._series_overview, self._series_wheel_image):
            if (cached is not None and not cached.preview
                    and (cached.limits == limits or (wheel and cached is self._series_wheel_image
                         and self._same_wheel_view(limits, cached.limits)))
                    and self._fixed_y in (None, cached.ylim)
                    and (cached is current or manual_y is None)):
                self._cancel_series_job()
                self._series_exact_timer.stop()
                self._series_target = self._series_target_y = None
                self._publish_series_frame(cached, manual_y)
                return True
        if self._series_job is not None:
            job = self._series_job
            same = (job.view.limits, job.view.manual_y) == (limits, manual_y)
            if wheel and job.kind == "wheel" and self._same_wheel_view(limits, job.view.limits):
                self._series_target = job.view.limits
                same = True
            continues = job.view.limits != self._limits and self._series_frame_on_path(job.view)
            if job.kind == "pan" or not (same or continues):
                self._cancel_series_job()
        if self._series_job is None and not self._series_exact_timer.isActive():
            self._submit_series_frame()
        if self._series_target is not None:
            self._frames.request("overlay")
        return True

    def _submit_series_frame(self, *, native=False):
        if self._series_target is None or self._series_job is not None:
            return
        if not self._request_series_image(self._series_target, self._series_target_y, native=native):
            self._fallback_series_frame()

    def _request_series_image(self, limits, manual_y=None, *, kind="view", native=False):
        area = self._area
        width, height = area.width(), area.height()
        if width <= 0 or height <= 0:
            return False
        dpr = self.devicePixelRatioF()
        ratio = raster_ratio(width, height, dpr, None if native or kind != "view" else self._series_preview_limit)
        preview = ratio < dpr
        fixed_y = self._fixed_y
        seed = None
        fits = ()
        if kind == "pan":
            x_extra = 0. if self._lock_x or limits == self._extent else _PAN_WIDTH - 1
            y_extra = 0. if self._lock_y else _PAN_HEIGHT - 1
            base_cost = 4 * width * height * dpr**2
            max_extra = (1 + x_extra) * (1 + y_extra) - 1
            if max_extra <= 0 or base_cost >= _PAN_BYTES:
                return False
            margin = min(1., (_PAN_BYTES / base_cost - 1) / max_extra)
            x_pixels = math.floor(width * dpr * x_extra * margin / 2)
            y_pixels = math.floor(height * dpr * y_extra * margin / 2)
            if not (x_pixels or y_pixels):
                return False
            lo, hi = manual_y or self._yrange
            a, b = limits
            x_step, y_step = (b - a) / (width * dpr), (hi - lo) / (height * dpr)
            x_pad, y_pad = x_step * x_pixels, y_step * y_pixels
            limits, fixed_y = (a - x_pad, b + x_pad), (lo - y_pad, hi + y_pad)
            width += 2 * x_pixels / dpr
            height += 2 * y_pixels / dpr
            band = self._series_pan_image
            for candidate in (band, self._series_image):
                if candidate is None or candidate.preview or not candidate.complete_y:
                    continue
                left, right = candidate.limits
                bottom, top = candidate.ylim
                if (left < limits[1] and right > limits[0]
                        and math.isclose((right - left) / candidate.source.width(), x_step)
                        and math.isclose((top - bottom) / candidate.source.height(), y_step)):
                    seed = candidate
                    if isinstance(seed.raster, QPixmap):
                        seed = replace(seed, raster=seed.raster.toImage())
                    if x_pixels:
                        # Keep the existing M4 bins aligned with the copied pixels.
                        start = left + round((limits[0] - left) / x_step) * x_step
                        limits = start, start + width * dpr * x_step
                    break
            if seed is None and band is not None and math.isclose(band.source.width(), width * dpr):
                left, right = band.limits
                if left + x_pad / 2 <= a < b <= right - x_pad / 2:
                    # The pixel bins are shared by all vertical positions of
                    # this strip. Reuse its M4 points when it still covers X.
                    limits = band.limits
            manual_y = None
        else:
            fits = tuple(y for key in self._series for y in self._background_range(key, limits))
        view = SeriesView(limits, width, height, ratio, dict(self._colors), 1.55 * self._line_width, self._log,
                          limits == self._extent and bool(self._windows or self._markers),
                          fixed_y, manual_y, fits, preview, not preview or self._series_preview_antialias)
        px, py = view.pixel_size
        if kind == "pan" and 4 * px * py > _PAN_BYTES:
            return False
        # Worker images are independent of the widget and its backing store.
        try:
            if kind != "pan":
                job = self._motion.request_frame(limits, width, dpr, preview=False, render=view.render,
                                                 rendered_bytes=4 * px * py)
            else:
                a, b = limits
                gaps = ((a, b),) if seed is None else ((a, min(b, seed.limits[0])), (max(a, seed.limits[1]), b))
                margins = tuple(((left, right), (right - left) * width / (b - a))
                                for left, right in gaps if left < right)
                job = self._motion.request_frames(margins, dpr, preview=False,
                                                  render=partial(view.render_pan, seed, margins, _PAN_BYTES),
                                                  rendered_bytes=_PAN_BYTES)
        except (MemoryError, RuntimeError):
            job = None
        if job is None:
            return False
        self._series_job = _SeriesFrameJob(job, area.size(), dpr, view, kind)
        self._series_poll.start()
        return True

    def _schedule_series_ahead(self):
        delay = max(65, math.ceil(180 - 1000 * (monotonic() - self._series_last_input)))
        self._series_idle_timer.start(delay)

    def _prepare_series_ahead(self):
        if (not self.isVisible() or not self._can_render_series_frame() or self._error
                or self._series_target is not None
                or self._series_image.limits != self._limits or self._series_image.preview
                or self._pan or self.picking or self._moving or self._handle or self._mask_drag):
            return
        target = None
        if self._series_pointer is not None and self._over_data(self._series_pointer) and self._can_scale():
            target = self._scaled_limits(ZOOM_STEP, self._at(self._series_pointer), wheel=True)
            if (target == self._limits or
                    bisect_right(self._x, target[1]) - bisect_left(self._x, target[0]) < 2 or
                    (self._series_wheel_image is not None
                     and self._same_wheel_view(target, self._series_wheel_image.limits))):
                target = None
        if self._series_job is not None:
            return
        if target is not None and self._limits == self._extent and self._request_series_image(target, kind="wheel"):
            return
        if (self._yrange and not (self._lock_x and self._lock_y)
                and not self._pan_crop(self._limits, self._yrange)
                and self._request_series_image(self._limits, self._yrange, kind="pan")):
            return
        if target is not None:
            self._request_series_image(target, kind="wheel")

    def _pan_crop(self, limits, ylim):
        if self._series_pan_image is not None:
            area = self._area
            return self._series_pan_image.pan(limits, ylim, area.width(), area.height(), self.devicePixelRatioF())
        return None

    def _show_series_pan(self, limits, y):
        ylim = y or self._pan[2]
        image = self._pan_crop(limits, ylim)
        exact = image is not None
        if image is None and self._series_pan_image is not None:
            # The pointer may be past the edge of a strip that just arrived.
            # Show the closest available viewport while the next strip builds.
            band = self._series_pan_image
            x = bound_x(limits[0], limits[1] - limits[0], band.limits)
            vertical = ylim if band.complete_y else bound_x(ylim[0], ylim[1] - ylim[0], band.ylim)
            if (_between(self._limits, limits, x) and _between(self._yrange, ylim, vertical)
                    and (x, vertical) != (self._limits, self._yrange)):
                image = self._pan_crop(x, vertical)
        if image is None:
            return False
        if exact:
            if self._series_job is not None and self._series_job.kind != "pan":
                self._cancel_series_job()
            self._series_exact_timer.stop()
            self._series_target = self._series_target_y = None
        self._publish_series_frame(image, y, panning=True)
        return exact

    def _pan_ahead(self, limits, ylim, dx, dy):
        band = self._series_pan_image
        if band is None:
            return False

        def lead(view, coverage, delta):
            span = view[1] - view[0]
            margin = max(0., (coverage[1] - coverage[0] - span) / 2)
            if delta < 0 and view[0] - coverage[0] < margin / 2:
                return -margin * .75
            if delta > 0 and coverage[1] - view[1] < margin / 2:
                return margin * .75
            return 0.

        horizontal = lead(limits, band.limits, dx)
        vertical = 0. if band.complete_y else lead(ylim, band.ylim, dy)
        x = bound_x(limits[0] + horizontal, limits[1] - limits[0], self._extent) if horizontal else limits
        if x == limits and vertical == 0:
            return False
        return self._request_series_image(x, tuple(v + vertical for v in ylim), kind="pan")

    def _queue_series_pan(self, limits, y):
        self._series_last_input = monotonic()
        self._series_idle_timer.stop()
        ylim = y or self._pan[2]
        dx, dy = limits[0] - self._limits[0], ylim[0] - self._yrange[0]
        self._series_target, self._series_target_y = limits, y
        if self._series_job is not None and self._series_job.kind == "wheel":
            self._cancel_series_job()
        if self._show_series_pan(limits, y):
            if self._series_job is None:
                self._pan_ahead(limits, ylim, dx, dy)
            return
        if self._series_job is None and not self._series_exact_timer.isActive():
            if not self._request_series_image(limits, ylim, kind="pan"):
                self._submit_series_frame()
        if self._series_target is not None:
            self._frames.request("overlay")

    def _finish_series_frame(self):
        job = self._series_job
        if job is None:
            return
        if not job.future.done():
            self._series_poll.start()
            return
        self._series_job = None
        self._motion.cancel_frame()
        try:
            image = job.future.result()
        except (CancelledError, MemoryError, RuntimeError, TypeError, ValueError):
            image = None
        if job.size != self._area.size() or job.dpr != self.devicePixelRatioF():
            if self._series_target is not None:
                self._series_exact_timer.start()
            return
        if job.kind == "pan":
            prior = self._series_pan_image
            if image is not None:
                self._series_pan_image = image
            if self._pan and self._series_target is not None:
                limits, y = self._series_target, self._series_target_y
                if not self._show_series_pan(limits, y):
                    ylim = y or self._pan[2]
                    missed = (image is not None and
                              (limits[0] < image.limits[0] or limits[1] > image.limits[1]
                               or (not image.complete_y and (ylim[0] < image.ylim[0] or ylim[1] > image.ylim[1]))))
                    if not missed or not self._request_series_image(limits, ylim, kind="pan"):
                        self._submit_series_frame()
            elif self._pan and self._pan_crop(self._limits, self._yrange) is None:
                self._series_pan_image = prior
            elif image is not None and self._yrange is not None and self._pan_crop(self._limits, self._yrange):
                self._schedule_series_ahead()
            return
        if job.kind == "wheel" and self._series_target is None:
            if image is not None:
                self._series_wheel_image = image
                self._schedule_series_ahead()
            return
        if not self._series_frame_on_path(job.view):
            if self._series_target is not None:
                self._series_exact_timer.start()
            return
        if image is None:
            self._fallback_series_frame()
            return
        if image.limits == self._series_target and job.view.manual_y == self._series_target_y and not image.preview:
            self._series_target = self._series_target_y = None
        self._publish_series_frame(image, job.view.manual_y)
        if self._series_target is not None:
            if image.preview and image.limits == self._series_target:
                self._submit_series_frame(native=True)
            else:
                self._series_exact_timer.start()

    def _publish_series_frame(self, image, manual_y=None, *, panning=False):
        yview = image.ylim if manual_y is not None else None
        changed = (image.limits, yview) != (self._limits, self._yview)
        self._series_zoom = True
        self._series_image = image
        self._zoom = None if image.limits == self._extent else image.limits
        self._yview = yview
        self._yrange = image.ylim
        if not panning and not image.preview and manual_y is None and image.limits == self._extent:
            self._series_overview = image
        self._image = None
        self._frames.request("motion" if panning else "refine" if image.preview else "final")
        if not panning and not image.preview and self._series_target is None:
            self._schedule_series_ahead()
        if changed:
            self.viewportChanged.emit()

    def _fallback_series_frame(self):
        limits = self._series_target
        if limits is not None:
            self._zoom = None if limits == self._extent else limits
            self._yview = self._series_target_y
        self._refresh()
        self.viewportChanged.emit()

    def _series_layer_visible(self, layer):
        return not self._segments or layer not in self._hidden_series_layers

    def _finish_motion(self):
        if self._transition is not None or self._fast:
            self._refresh()

    def _finish_wheel(self):
        self._advance_view()
        self._refresh()

    def _navigate(self, target, y=None, *, drag=False):
        """Keep exactly one destination, even across a burst of wheel events."""
        self._gesture_end.stop()
        self._wheel_settle.stop()
        self._hover = None
        if not self.isVisible() or self._fft_limit or self._separate or not self._segments:
            self._zoom = None if target == self._extent else target
            self._yview = y
            self._refresh()
            self.viewportChanged.emit()
            return
        if drag:
            self._stop_series_frames()
            # The frame pacer already coalesces pointer events. Sample the most
            # recent position on the next frame, without a second animation.
            self._transition = (0., 0., self._limits, target, None, y)
            self._frames.request("motion")
            return
        start_y = (self._yview or self._yrange) if y is not None else None
        # Many pointer samples can arrive between two paints. Preserve the
        # start time of the pending frame, avoiding starvation at high input rates.
        start = monotonic()
        if self._transition and self._transition[2] == self._limits and self._transition[4] == start_y:
            start = self._transition[0]
        self._transition = (start, .095, self._limits, target, start_y, y)
        self._frames.request("motion")

    def _advance_view(self):
        if self._transition is None:
            return
        start, duration, old, target, old_y, target_y = self._transition
        t = min(1., max(0., (monotonic()-start)/duration)) if duration else 1.
        # Cubic ease-out follows the cursor without overshooting the limits.
        # Interpolating both endpoints together keeps the wheel anchor fixed.
        if t < 1:
            def ease(a, b):
                return tuple(v + (u-v)*(1-t)**3 for u, v in zip(a, b))
            view = ease(old, target)
            y = ease(old_y, target_y) if old_y is not None else target_y
        else:
            view, y = target, target_y
            self._transition = None
        self._zoom = None if view == self._extent else view
        self._yview = y
        self._image = None
        self._fast = self._transition is not None or self._pan is not None or self._wheel_settle.isActive()
        if self._transition is not None:
            self._frames.request("motion")
        if not self._fast:
            self._release_strip()
        self.viewportChanged.emit()

    def set_graph_settings(self, options):
        super().set_graph_settings(options)
        self._stop_series_frames(clear=True)
        self._finish_motion()
        self._release_strip()
        self._image = self._layer = None
        self._recent_layers.clear()
        self._y_title_rect = QRectF()
        self._size_for_axes()
        if self.picking:
            status, self._pick_status = self._pick_status, None
            self._pick_hint(status)

    def _layout_segment_labels(self):
        self._label_px = round(11 * self._sample_scale)
        self._label_pitch = self._label_px + 4
        font = self.font()
        font.setPixelSize(self._label_px)
        font.setWeight(QFont.Weight.DemiBold)
        names = tuple(seg["name"] for seg in self._segments)
        key = font.key(), names
        if key == getattr(self, "_label_key", None):
            return
        self._label_key = key
        self._top = 31
        self._segment_text = {}
        if names:
            metrics = QFontMetrics(font)
            length = max(map(metrics.horizontalAdvance, names))
            self._top = min(round(155*self._sample_scale), length) + 22
            self._segment_text = {name: metrics.elidedText(name, Qt.TextElideMode.ElideRight, self._top-14)
                                  for name in names}

    def _size_for_axes(self):
        self._layout_segment_labels()
        self._left = round(87 * self._space)
        self._bottom = round(44 * self._space)
        lanes = round(len(self._series) * (22 if self._heatmap else 78) * self._space) if self._separate else 0
        self.setMinimumWidth(230)
        self.setMinimumHeight(self._top + self._bottom + max(125, lanes))

    @property
    def _area(self):
        return QRectF(self._left, self._top, self.width() - self._left - 25,
                      self.height() - self._top - self._bottom)

    @property
    def _extent(self):
        # The interaction range never extends past the last Fourier bin.
        end = self._x[-1]
        return self._x[0], min(end, self._fft_limit) if self._fft_limit else end

    @property
    def _limits(self):
        if self._fft_limit and self._zoom is None:
            return self._x[0], self._fft_limit
        return self._zoom or self._extent

    def _over_data(self, pos):
        return self._area.contains(pos) and (not self._fft_limit or self._at(pos) <= self._x[-1])

    def _px(self, x):
        a, b = self._limits
        return self._area.left() + axis(a, b, self._area.width()).x(x)

    def _at(self, pos):
        a, b = self._limits
        return axis(a, b, self._area.width()).time_at(pos.x() - self._area.left())

    def _nearest(self, pos):
        x = self._at(pos)
        i = bisect_left(self._x, x)
        if i and (i == len(self._x) or x - self._x[i-1] < self._x[i] - x):
            return i - 1
        return i

    def reset_zoom(self):
        self._clear_mask_edit()
        self._hover = self._pan = self._yview = None
        self.unsetCursor()
        if not self._lock_x:
            if self._x and self._queue_series_frame(self._extent):
                return
            self._zoom = None
        self._refresh()
        self.viewportChanged.emit()

    def zoom(self, factor: float, *, smooth=False):
        if not self._error:
            self._scale(factor, sum(self._zoom or self._extent) / 2, wheel=smooth)

    def focus_window(self, key):
        """Zoom to one integration interval with room for both handles."""
        if key in self._windows and not self._error and not self._lock_x:
            self._clear_mask_edit()
            start, end = (self._x[self._offset+i] for i in self._windows[key])
            pad = (end - start) * 0.08
            view = bound_x(start-pad, end-start + 2*pad, self._extent)
            self._zoom = None if view == self._extent else view
            self._hover = self._yview = None
            self._refresh()
            self.viewportChanged.emit()

    def _can_scale(self):
        return not (self._lock_x or self._handle or self._moving or self._pan
                    or self._mask_drag or self._pick_start is not None)

    def _scaled_limits(self, factor, center, *, wheel):
        a, b = self._zoom or self._extent
        fraction = (center-a)/(b-a)
        if wheel:
            if self._series_target is not None:
                a, b = self._series_target
            elif self._transition is not None:
                a, b = self._transition[3]
        left, right = zoom_x((a, b), factor, fraction)
        return bound_x(left, right-left, self._extent)

    def _scale(self, factor, center, *, wheel=False):
        if not self._can_scale() or factor <= 0:
            return
        target = self._scaled_limits(factor, center, wheel=wheel)
        if target != self._extent and bisect_right(self._x, target[1]) - bisect_left(self._x, target[0]) < 2:
            return
        self._clear_mask_edit()
        if wheel and self._queue_series_frame(target, wheel=True):
            return
        if wheel and target != self._limits:
            self._navigate(target)
            if self._transition is not None:
                self._wheel_settle.start()
        else:
            self._zoom = None if target == self._extent else target
            self._yview = None
            self._refresh()
            self.viewportChanged.emit()

    def _trackpad(self, pos, **motion):
        if self._error or not self._over_data(pos) or not self._can_scale():
            return False
        area = self._area
        current = self._series_target or self._limits
        target = trackpad_view(current, self._extent, area.width(), pos.x()-area.left(), **motion)
        if target == current:
            return True
        if target != self._extent and bisect_right(self._x, target[1]) - bisect_left(self._x, target[0]) < 2:
            return True
        self._clear_mask_edit()
        if self._queue_series_frame(target):
            return True
        # The trackpad already delivers intermediate positions. Keep the
        # cursor anchored and let the frame scheduler coalesce repaints.
        self._wheel_settle.stop()
        self._transition = self._hover = None
        self._zoom = None if target == self._extent else target
        if not self._lock_y:
            self._yview = None
        self._refresh(motion=True)
        self._gesture_end.start()
        self.viewportChanged.emit()
        return True

    def wheelEvent(self, event):
        if self._error or not self._over_data(event.position()):
            event.ignore()
            return
        event.accept()
        phase = event.phase()
        if phase in (Qt.ScrollPhase.ScrollEnd, Qt.ScrollPhase.ScrollMomentum):
            # Do not keep changing scale after the fingers lift.
            if self._gesture_end.isActive():
                self._refresh()
            return
        pixels = event.pixelDelta()
        if not pixels.isNull():
            self._trackpad(event.position(), dx=pixels.x(), dy=pixels.y())
        else:
            delta = event.angleDelta().y()
            if delta:
                factor = navigation.wheel_factor(delta) if hasattr(navigation, "wheel_factor") else (
                    ZOOM_STEP ** max(-4., min(4., delta / 120.)))
                self._scale(factor, self._at(event.position()), wheel=True)

    def _cancel_title_click(self):
        self._title_press = None
        self._title_timer.stop()

    def hideEvent(self, event):
        self._stop_series_frames(clear=True)
        self._series_pointer = None
        self._gesture_end.stop()
        self._wheel_settle.stop()
        self._transition = None
        self._recent_layers.clear()
        self._release_strip()
        if self._fast:
            self._fast = False
            self._image = None
        self._cancel_title_click()
        self._clear_mask_edit()
        super().hideEvent(event)

    def resizeEvent(self, event):
        self._stop_series_frames(clear=True)
        super().resizeEvent(event)

    def focusOutEvent(self, event):
        self._clear_mask_edit()
        super().focusOutEvent(event)

    def moveEvent(self, event):
        super().moveEvent(event)
        if self._separate and event.oldPos().y() != event.pos().y():
            # The title and mask controls follow the visible lanes while scrolling.
            self.update(0, 0, self.width() if self._masks else round(25 * self._space), self.height())

    def event(self, event):
        if event.type() == QEvent.Type.NativeGesture:
            gesture = event.gestureType()
            types = Qt.NativeGestureType
            if gesture == types.BeginNativeGesture and self._trackpad(event.position()):
                event.accept()
                return True
            if gesture == types.EndNativeGesture and self._gesture_end.isActive():
                self._refresh()
                event.accept()
                return True
            if gesture in (types.ZoomNativeGesture, types.SmartZoomNativeGesture):
                if self._trackpad(event.position(), magnify=event.value(), smart=gesture == types.SmartZoomNativeGesture):
                    event.accept()
                    return True
        if (event.type() == QEvent.Type.ToolTip and not self.picking and not self._mask_drag
                and (hit := self._mask_hit(event.pos()))):
            i, part = hit
            mask = self._masks[i]
            channels = ", ".join(map(_isotope, mask["channels"])) or tr("Все каналы")
            hint = (tr("Потяните крестик, чтобы сдвинуть участок. Щёлкните, чтобы вернуть отсчёты в расчёт.") if part == "cross" else
                    tr("Тяните за полосу для переноса, за край для изменения границ. Крестик или Delete вернёт участок в расчёт."))
            times = self._mask_times(mask["start"], mask["end"])
            text = [f"№{i+1}  ·  {times}", channels, mask.get("note"), hint]
            QToolTip.showText(event.globalPos(), "\n".join(filter(None, text)), self)
            return True
        if (event.type() == QEvent.Type.ToolTip and not self.picking
                and self._y_title_rect.contains(event.pos())):
            target = "линейную" if self._log else "логарифмическую"
            hint = (tr("Щелчок — включить ") + tr(target)
                    + tr(" шкалу Y.\nДвойной щелчок — автоподбор по Y."))
            QToolTip.showText(event.globalPos(), hint, self, self._y_title_rect.toAlignedRect())
            return True
        return super().event(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self._cancel_title_click()
        if self.picking:
            self.mousePressEvent(event)
            return
        if event.position().x() <= self._area.left():
            self._hover = self._pan = self._yview = None
            self._refresh()
        else:
            self.reset_zoom()

    def _segment(self, pos):
        x = self._at(pos)
        return next((s for s in self._segments if s["start"] <= x <= s["end"]), None)

    def pick_window(self, key):
        """Arm one drag on the active trace, with all bounds kept trace-local."""
        self._finish_motion()
        self._cancel_title_click()
        self._clear_mask_edit()
        self.cancel_pick()
        if self.intervals_locked and key != "mask":
            return
        if self._error or not self._editable or key not in (*_ZONES, "mask"):
            return
        if key == "mask" and len(self._windows) != len(_ZONES):
            return
        self.picking = key
        self._pick_status = None
        self._hover = None
        self.setFocus()
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._pick_hint()
        self.update()

    def _pick_hint(self, error=""):
        if self._pick_status == error:
            return
        self._pick_status = error
        scope = "активной записи" if self._selected else "графику"
        hint = tr(error) if error else (tr("Протяните мышью по ") + tr(scope)
                                        + tr(", удерживая левую кнопку."))
        title = tr("Исключить участок" if self.picking == "mask" else _ZONES[self.picking][0])
        self.pickChanged.emit(self.picking, title + "   ·   " + hint + tr("   ·   Esc — отмена"))

    def cancel_pick(self, *, restore=True):
        if not self.picking:
            return
        self.picking = ""
        self._pick_start = self._preview = None
        self.unsetCursor()
        if restore:
            self.windowsPreviewed.emit(self._windows)
        self.pickChanged.emit("", "")
        self._refresh()

    def retry_pick(self, error):
        self._pick_start = self._preview = None
        self.windowsPreviewed.emit(self._windows)
        self._pick_hint(error)
        self._refresh()

    def _pick_index(self, pos):
        start, stop = self._offset, self._offset + self._length
        if (self._area.contains(pos) and
                self._px(self._x[start]) - .5 <= pos.x() <= self._px(self._x[stop-1]) + .5):
            return max(0, min(self._length-1, self._nearest(pos) - start))
        return None

    def _pick_move(self, pos):
        end = self._pick_index(pos)
        other = self._windows.get("signal" if self.picking == "bg" else "bg")
        error = ""
        if end is None:
            error = "Выделите интервал внутри активной записи."
        elif self.picking == "mask":
            lo, hi = sorted((self._pick_start, end))
            if lo < self._windows["signal"][0] or hi > self._windows["signal"][1]:
                error = "Выделите участок внутри окна сигнала."
        elif end == self._pick_start:
            error = "Нужно хотя бы два отсчёта."
        else:
            lo, hi = sorted((self._pick_start, end))
            if other and lo <= other[1] and hi >= other[0]:
                error = "Фон и сигнал не должны пересекаться."
        bounds = self._windows if error else {**self._windows, self.picking: [lo, hi]}
        if bounds != self._preview:
            self._preview = bounds
            if self.picking != "mask":
                self.windowsPreviewed.emit(bounds)
        self._pick_hint(error)
        self.update()
        return error

    def _handles_visible(self):
        if not (self.picking or self._series_layer_visible("regions")):
            return False
        return bool(self._preview or self._peer_windows or self._windows) and (not self._selected or
                self._px(self._selected["end"]) - self._px(self._selected["start"]) > 70)

    def _hit(self, pos):
        if self.intervals_locked or not self._handles_visible():
            return None
        if not self._area.adjusted(-8, 0 if self._segments else -15, 8, 0).contains(pos):
            return None
        if self._selected and not (self._px(self._selected["start"])-1 <= pos.x()
                                   <= self._px(self._selected["end"])+1):
            return None
        handles = [(abs(self._px(self._x[self._offset+j]) - pos.x()), key, end)
                   for key, pair in self._windows.items() for end, j in enumerate(pair)
                   if self._limits[0] <= self._x[self._offset+j] <= self._limits[1]]
        distance, key, end = min(handles, default=(math.inf, None, None))
        return (key, end) if distance <= 8 else None

    def _move_rect(self, key):
        """Centre the grip in the visible part, leaving both resize handles free."""
        windows = self._preview or self._peer_windows or self._windows
        if key not in windows or not self._handles_visible():
            return QRectF()
        area = self._area
        a, b = (self._px(self._x[self._offset+j]) for j in windows[key])
        left, right = max(a + 9, area.left()), min(b - 9, area.right())
        font = self.font()
        font.setPixelSize(12)
        font.setWeight(QFont.Weight.DemiBold)
        label = "↔  " + tr(_ZONES[key][0])
        desired = max(64 if key == "bg" else 86, QFontMetrics(font).horizontalAdvance(label) + 10)
        width = min(right - left, desired, 160)
        if width < 18:
            return QRectF()
        return QRectF((left + right - width) / 2, area.top()+2 if self._segments else 3, width, 20)

    def _move_hit(self, pos):
        if self.intervals_locked:
            return None
        top = self._area.top()+2 if self._segments else 3
        if top <= pos.y() <= top+20:
            return next((k for k in self._windows if self._move_rect(k).contains(pos)), None)
        return None

    def _move_window(self, pos):
        key, origin, anchor = self._moving
        if self._preview is None and abs(pos.x() - origin.x()) < 4:
            return
        start, end = self._windows[key]
        other = self._windows.get("bg" if key == "signal" else "signal")
        # Work in sample indices so an irregular time grid cannot resize a window.
        low, high = -start, self._length - 1 - end
        if other and end < other[0]:
            high = other[0] - 1 - end
        elif other:
            low = other[1] + 1 - start
        delta = max(low, min(high, self._nearest(pos) - anchor))
        pair = [start + delta, end + delta]
        if pair != (self._preview or self._windows)[key]:
            if self._preview is None and self._trends:
                self._image = None
            self._preview = {**self._windows, key: pair}
            self.windowsPreviewed.emit(self._preview)

    def _clear_mask_edit(self):
        if self._mask_drag or self._mask_hot or self._mask_selected is not None:
            self._mask_drag = self._mask_preview = self._mask_hot = self._mask_selected = None
            self.unsetCursor()
            self.update()

    def _mask_times(self, start, end):
        lo, hi = (self._x[self._offset+j] for j in (start, end))
        unit = tr(self._xlabel).rsplit(",", 1)[-1].strip() if "," in self._xlabel else ""
        prefix = ""
        if self._selected and "origin" in self._selected:
            shift = self._x[self._offset] - self._selected["origin"]
            lo, hi = lo-shift, hi-shift
            prefix = tr("Время в записи") + "  ·  "
        return f"{prefix}{lo:.7g} – {hi:.7g} {unit}   ·   N = {end-start+1}"

    def _mask_geometry(self):
        """One band per affected lane, one grip per exclusion. Keep original list indices."""
        preview = self._preview or self._peer_windows or self._windows
        bands, tags = [], {}
        if (len(self._windows) != len(_ZONES) or "signal" not in preview
                or not (self._masks or "mask" in preview)):
            return bands, tags
        area = self._area
        height = area.height() / len(self._series) if self._separate else area.height()
        lo, hi = preview["signal"]
        entries = self._masks
        if "mask" in preview:
            entries = [*entries, dict(start=preview["mask"][0], end=preview["mask"][1], channels=[])]
        for i, mask in enumerate(entries):
            start, end = mask["start"], mask["end"]
            if self._mask_preview and self._mask_drag[0] == i:
                start, end = self._mask_preview
            start, end = max(start, lo), min(end, hi)
            if start > end:
                continue
            left, right = (self._px(self._x[self._offset+j]) for j in (start, end))
            if left > area.right() or right < area.left():
                continue
            keys = mask["channels"]
            if not keys and self._selected and "channels" in self._selected:
                # The series can contain isotopes missing from this acquisition.
                recorded = self._selected["channels"]
                if not self._series.keys() <= set(recorded):
                    keys = recorded
            if not keys or not self._separate:
                # An all-channel exclusion spans the plot. A single rectangle
                # avoids repainting the same boundaries for every isotope.
                if not keys or any(c in self._series for c in keys):
                    bands.append((i, left, right, area.top(), area.height()))
            else:
                for j, c in enumerate(self._series):
                    if c in keys:
                        bands.append((i, left, right, area.top()+j*height, height))
        if not bands or self.picking or self._preview or self._peer_windows or not self._handles_visible():
            return bands, tags
        visible = self.visibleRegion().boundingRect()
        occupied = QRegion()
        # Reserve the labels and both edge handles even when the bounds are locked.
        handle_top = area.top() + (1 if self._segments else -11)
        for key, pair in self._windows.items():
            occupied |= self._move_rect(key).toAlignedRect()
            for j in pair:
                edge = self._px(self._x[self._offset+j])
                if area.left() <= edge <= area.right():
                    occupied |= QRectF(edge-8, handle_top, 16, 20).toAlignedRect()
        # The cross follows its band. Drop it below a grip or an adjoining cross.
        size = 20
        if area.width() < size:
            return bands, tags
        for i, left, right, top, h in bands:
            if i in tags:
                continue
            center = (max(area.left(), left) + min(area.right(), right)) / 2
            x = max(area.left(), min(center-size/2, area.right()-size))
            first = (area.top()+2 if self._segments else 3) if top == area.top() else top+2
            first = max(first, visible.top()+2)
            bottom = min(top+h, visible.bottom()) - 2
            for level in range(6):
                rect = QRectF(x, first+24*level, size, size)
                if rect.bottom() > bottom:
                    break
                if not occupied.intersects(rect.adjusted(-2, -2, 2, 2).toAlignedRect()):
                    tags[i] = rect
                    occupied |= rect.toAlignedRect()
                    break
        return bands, tags

    def _mask_hit(self, pos):
        if (not self._masks or self._error or (self._image is not None and self._message)
                or self.picking or self._preview or self._peer_windows
                or not self._handles_visible() or not self._area.adjusted(0, -self._area.top(), 0, 0).contains(pos)):
            return None
        bands, tags = self._mask_geometry()
        for i, rect in tags.items():
            if rect.contains(pos):
                return i, "cross"
        if not self._area.contains(pos):
            return None
        # Leave the top handles available even for a mask at a signal boundary.
        if pos.y() < self._area.top() + (24 if self._segments else 10) and (self._hit(pos) or self._move_hit(pos)):
            return None
        for i, left, right, top, h in reversed(bands):
            x = pos.x()
            if top <= pos.y() < top+h and left-6 <= x <= right+6:
                if abs(x - (left+right)/2) <= 2 or left+6 < x < right-6:
                    return i, "move"
                return i, "start" if x < (left+right)/2 else "end"
        return None

    def _move_mask(self, pos):
        i, part, origin = self._mask_drag
        mask = self._masks[i]
        start, end = mask["start"], mask["end"]
        lo, hi = self._windows["signal"]
        dx = pos.x() - origin.x()
        # A drag returning to its origin must never be treated as a removal.
        distance = (pos-origin).manhattanLength() if part == "cross" else abs(dx)
        if distance < 3 and self._mask_preview is None:
            return
        if part in ("move", "cross"):
            # Anchor to a real scan even if a narrow band's grip extends outside it.
            anchor = max(start, min(end, self._nearest(origin) - self._offset))
            point = QPointF(self._px(self._x[self._offset+anchor]) + dx, 0)
            delta = self._nearest(point) - self._offset - anchor
            # An earlier signal edit may have clipped an existing mask. Do
            # not silently truncate it or change the scan count while moving.
            if delta and end-start <= hi-lo:
                delta = max(lo-start, min(hi-end, delta))
            else:
                delta = 0
            start, end = start+delta, end+delta
        elif part == "start":
            start = max(lo, min(self._nearest(pos) - self._offset, end, hi))
        else:
            end = min(hi, max(self._nearest(pos) - self._offset, start, lo))
        self._mask_preview = start, end
        self.update()

    def _finish_mask(self, pos):
        self._move_mask(pos)
        i, part, _ = self._mask_drag
        bounds = self._mask_preview
        self._mask_drag = self._mask_preview = self._mask_hot = None
        self.unsetCursor()
        self.update()
        # The controller validates, records undo and repaints from committed data.
        if part == "cross" and bounds is None and self._mask_hit(pos) == (i, "cross"):
            self._mask_selected = None
            self.maskRemoved.emit(i)
        elif bounds and bounds != (self._masks[i]["start"], self._masks[i]["end"]):
            self.maskMoved.emit(i, *bounds)

    def mousePressEvent(self, event):
        self._finish_motion()
        self._cancel_title_click()
        middle = event.button() == Qt.MouseButton.MiddleButton
        if self._error or self._pan or self._handle or self._moving or self._mask_drag:
            return
        if event.button() != Qt.MouseButton.LeftButton and (not middle or self.picking):
            return
        pos = event.position()
        self._hover = None
        if self.picking:
            self._pick_start = self._pick_index(pos)
            if self._pick_start is None:
                self._pick_hint("Начните выделение внутри активной записи.")
            else:
                self._preview = self._windows
                if self._trends:
                    self._image = None
                self._pick_hint()
            self.update()
            return
        pan_only = middle or bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
        self._clear_mask_edit()
        if not pan_only and (mask := self._mask_hit(pos)):
            QToolTip.hideText()
            self._mask_selected = mask[0]
            self._mask_drag = *mask, pos
            self.setCursor(Qt.CursorShape.ClosedHandCursor if mask[1] in ("cross", "move") else Qt.CursorShape.SizeHorCursor)
            self.update()
            return
        if not pan_only and self._y_title_rect.contains(pos):
            self._title_press = pos
            return
        handle, zone = self._hit(pos), self._move_hit(pos)
        self._handle = None if pan_only else handle
        if self._handle:
            self._preview = {k: w.copy() for k, w in self._windows.items()}
            if self._trends:
                self._image = None  # The cached fit belongs to the committed windows.
        elif zone and not pan_only:
            self._moving = zone, pos, self._nearest(pos)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif not pan_only and self._segments and 0 <= pos.y() < self._area.top():
            for label, index in getattr(self, "_labels", []):
                if label.contains(pos):
                    self.measurementSelected.emit(index)
                    return
        elif ((self._over_data(pos) or handle or zone)
              and (self._yrange is not None or self._segments)):
            self._series_last_input = monotonic()
            self._series_idle_timer.stop()
            if self._series_target is not None:
                self._cancel_series_job()
                self._series_exact_timer.stop()
                self._series_target = self._series_target_y = None
            elif self._series_job is not None and self._series_job.kind == "wheel":
                self._cancel_series_job()
            self._pan = pos, self._limits, self._yrange, self._zoom, self._yview
            self._pan_button = event.button()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if self._can_render_series_frame() and self._yrange is not None:
                image = self._series_image
                if (image.complete_y and not image.preview and image.limits == self._limits
                        and self._pan_crop(self._limits, self._yrange) is None):
                    self._series_pan_image = image
                    if self._series_job is None and self._limits != self._extent:
                        self._request_series_image(self._limits, self._yrange, kind="pan")
        self.update()

    def _pan_to(self, pos, *, finish=False):
        origin, horizontal, vertical, _, prior_y = self._pan
        delta = pos - origin
        area = self._area
        x, y = pan(horizontal, vertical or (0, 1), self._extent,
                   delta.x(), delta.y(), area.width(), area.height())
        if self._lock_x:
            x = horizontal
        if self._lock_y or self._separate or vertical is None or (prior_y is None and not delta.y()):
            y = None
        elif self._log and (y[0] < -250 or y[1] > 250):
            y = vertical
        if vertical is not None and self._can_render_series_frame():
            pending = ((self._series_target, self._series_target_y) if self._series_target is not None
                       else (self._limits, self._yview))
            if finish:
                if self._series_target is not None or (x, y) != (horizontal, prior_y) or (x, y) != pending:
                    self._queue_series_frame(x, y, settle_pan=True)
            elif (x, y) != pending:
                self._queue_series_pan(x, y)
            return
        current = (self._transition[3], self._transition[5]) if self._transition else (self._limits, self._yview)
        if (x, y) != current:
            self._navigate(x, y, drag=True)

    def mouseMoveEvent(self, event):
        if self._error:
            return
        pos = event.position()
        if self._title_press is not None:
            if (not self._y_title_rect.contains(pos)
                    or (pos-self._title_press).manhattanLength() >= QApplication.startDragDistance()):
                self._title_press = None
            return
        if self.picking:
            self.setCursor(Qt.CursorShape.CrossCursor)
            if self._pick_start is not None:
                self._pick_move(pos)
            else:
                self._move_hover(pos)
            return
        elif self._mask_drag:
            self._move_mask(pos)
            return
        elif self._moving:
            self._move_window(pos)
        elif self._handle:
            key, end = self._handle
            pair = self._preview[key]
            other = self._windows.get("bg" if key == "signal" else "signal")
            low, high = (pair[0] + 1, self._length - 1) if end else (0, pair[1] - 1)
            if other and pair[1] < other[0]:
                high = min(high, other[0] - 1)
            elif other:
                low = max(low, other[1] + 1)
            value = max(low, min(high, self._nearest(pos) - self._offset))
            if pair[end] != value:
                pair[end] = value
                self.windowsPreviewed.emit(self._preview)
        elif self._pan:
            self._pan_to(pos)
            return
        else:
            grip = self._move_hit(pos)
            mask = None if event.modifiers() & Qt.KeyboardModifier.AltModifier else self._mask_hit(pos)
            if mask != self._mask_hot:
                self._mask_hot = mask
                self.update()
            self._move_hover(None if grip or mask else pos)
            if self._can_render_series_frame() and self._area.contains(pos) and pos != self._series_pointer:
                self._series_pointer = pos
                self._schedule_series_ahead()
            if mask:
                self.setCursor(Qt.CursorShape.OpenHandCursor if mask[1] in ("cross", "move") else Qt.CursorShape.SizeHorCursor)
            elif grip:
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            elif self._y_title_rect.contains(pos) or (self._segments and pos.y() < self._top):
                self.setCursor(Qt.CursorShape.PointingHandCursor)
            elif event.modifiers() & Qt.KeyboardModifier.AltModifier and self._hover:
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            elif self._hit(pos):
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            elif self._hover:
                self.setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.unsetCursor()
            return
        self.update()

    def mouseReleaseEvent(self, event):
        if self._title_press is not None and event.button() == Qt.MouseButton.LeftButton:
            if (self._y_title_rect.contains(event.position()) and
                    (event.position()-self._title_press).manhattanLength() < QApplication.startDragDistance()):
                # Qt sends the first release before it recognises a double click.
                self._title_timer.start(QApplication.doubleClickInterval())
            self._title_press = None
            return
        if event.button() == (self._pan_button if self._pan else Qt.MouseButton.LeftButton):
            if self._mask_drag:
                self._finish_mask(event.position())
                return
            if self.picking:
                if self._pick_start is None:
                    return
                error = self._pick_move(event.position())
                if error:
                    self.retry_pick(error)
                    return
                preview = self._preview
                if self.picking == "mask":
                    bounds = preview["mask"]
                    self.cancel_pick()
                    self.maskSelected.emit(*bounds)
                    return
                if preview != self._windows:
                    self.windowsChanged.emit(preview)
                # The controller may already have redrawn or rejected the edit.
                if self._preview is preview:
                    if preview != self._windows:
                        self._trends = {}
                    self._windows = preview
                    self.cancel_pick(restore=False)
                return
            if self._moving:
                self._move_window(event.position())
            preview = self._preview
            segment = None
            origin = self._pan[0] if self._pan else self._moving[1] if self._moving else None
            if (self._segments and origin is not None and not preview and
                    event.button() == Qt.MouseButton.LeftButton and
                    (event.position()-origin).manhattanLength() < 4):
                segment = self._segment(event.position())
            if self._pan and not segment:
                # Qt may combine the final move and release between two frames.
                self._pan_to(event.position(), finish=True)
                self._advance_view()
                self._series_pointer = event.position()
            elif self._pan and self._series_target is not None:
                self._cancel_series_job()
                self._series_exact_timer.stop()
                self._series_target = self._series_target_y = None
            self._handle = self._moving = self._pan = self._preview = None
            if segment or self._transition is None:
                self._finish_motion()
            self.unsetCursor()
            if preview and self._trends:
                self._image = None
            if segment:
                self.measurementSelected.emit(segment["index"])
            if preview and preview != self._windows:
                self._windows = preview
                self._trends = {}  # Wait for the new fit from windowsChanged.
                self.windowsChanged.emit(preview)
            self.update()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self._mask_selected is not None:
            self._clear_mask_edit()
        elif (event.key() == Qt.Key.Key_Delete and event.modifiers() == Qt.NoModifier and self._mask_selected is not None
              and not self._mask_drag and not event.isAutoRepeat()):
            index = self._mask_selected
            self._clear_mask_edit()
            self.maskRemoved.emit(index)
        elif event.key() == Qt.Key.Key_Escape and (self._title_press is not None or self._title_timer.isActive()):
            self._cancel_title_click()
        elif event.key() == Qt.Key.Key_Escape and self.picking:
            self.cancel_pick()
        elif event.key() == Qt.Key.Key_Escape and self._pan:
            self._zoom, self._yview = self._pan[-2:]
            self._pan = None
            self.unsetCursor()
            self._refresh()
            self.viewportChanged.emit()
        elif event.key() == Qt.Key.Key_Escape and (self._handle or self._moving):
            self._preview = self._handle = self._moving = None
            self.unsetCursor()
            if self._trends:
                self._image = None
            self.windowsPreviewed.emit(self._windows)
            self.update()
        else:
            super().keyPressEvent(event)

    def leaveEvent(self, event):
        self._series_pointer = None
        if not self._pan:
            self._release_strip()
        if self._mask_hot:
            self._mask_hot = None
            self.update()
        self._move_hover(None)

    def _move_hover(self, pos):
        """Invalidate only the previous and new crosshair and tooltip bands."""
        old = self._hover
        pos = pos if pos is not None and self._over_data(pos) else None
        if old is None and pos is None:
            return
        if (old is not None and pos is not None and old.y() == pos.y()
                and self._nearest(old) == self._nearest(pos)
                and (not self._segments or self._segment(old) is self._segment(pos))):
            return
        self._hover = pos
        self.cursorChanged.emit(self._x[self._nearest(pos)] if pos is not None else None)
        visible = self.visibleRegion().boundingRect()
        rows = 1 if self._separate else min(12, len(self._series))
        height = 30 + rows * 19
        dirty = QRegion()
        for point in (old, pos):
            if point is None:
                continue
            x = round(self._px(self._x[self._nearest(point)]))
            y = max(visible.top()+2, min(round(point.y())-24, visible.bottom()-height-2))
            dirty |= QRegion(x-3, visible.top(), 7, visible.height())
            dirty |= QRegion(visible.left(), y-4, visible.width(), height+8)
        self.update(dirty)

    def _series_label(self, key):
        return self._series_labels.get(key) or _isotope(key)

    def _legend_layout(self):
        """Return aligned column count, pitch and header height in logical pixels."""
        if self._series_labels:
            font = self.font()
            font.setPixelSize(12)
            font.setWeight(QFont.Weight.Normal)
            metrics = QFontMetrics(font)
            longest = max(metrics.horizontalAdvance(self._series_label(k)) for k in self._series)
            space = self.width() - 32
            # One long acquisition name should not force all the other
            # samples into a single column on a wide plot.
            target = min(300, max(84, 36 + longest))
            columns = min(len(self._series), max(1, space // target))
            pitch = space // columns
        else:
            columns, pitch = max(1, (self.width()-24) // 84), 84
        return columns, pitch, 36 + 21 * math.ceil(len(self._series) / columns)

    def snapshot_size(self) -> tuple[int, int]:
        """Pixel dimensions including the title and legend, before allocating the 3× image."""
        return 3 * self.width(), 3 * (self.height() + self._legend_layout()[2])

    def snapshot(self, title):
        """Redraw the displayed viewport at 3x, without hover or application chrome."""
        if self._error:
            raise ValueError(self._error)
        columns, pitch, top = self._legend_layout()
        if self.width() * (self.height()+top) > 14_000_000:
            raise ValueError("Для такого размера снимка выберите меньше каналов.")
        image = QImage(self.width()*3, (self.height()+top)*3, QImage.Format.Format_RGB32)
        if image.isNull():
            raise ValueError("Недостаточно памяти для снимка графика.")
        image.fill(Qt.GlobalColor.white)
        with QPainter(image) as p:
            p.scale(3, 3)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setFont(self.font())
            _font(p, 14, True)
            p.setPen(QColor("#263752"))
            p.drawText(14, 20, p.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, self.width()-28))
            _font(p, 12)
            for n, key in enumerate(self._series):
                x, y = 16 + pitch * (n % columns), 38 + 21 * (n // columns)
                p.setPen(QPen(self._color(key), 2 * self._line_width))
                p.drawLine(x, y, x+17, y)
                p.setPen(QColor("#263752"))
                name = self._series_label(key)
                if self._series_labels:
                    name = p.fontMetrics().elidedText(name, Qt.ElideRight, pitch - 34)
                p.drawText(x+22, y+4, name)
            p.translate(0, top)
            # Export always starts with the original samples, even mid-gesture.
            previous = self._curve_axis, self._prepared, self._layer, self._core_frame
            if self._segments:
                self._curve_axis, self._prepared, self._layer, self._core_frame = None, {}, None, None
            try:
                message = self._draw_curves(p)
            finally:
                if self._segments:
                    self._curve_axis, self._prepared, self._layer, self._core_frame = previous
            if message:
                raise ValueError(message)
            self._draw_y_title(p, screen=False)
            self._draw_zones(p)
        return image

    def paintEvent(self, event):
        start = thread_time_ns()
        try:
            self._paint()
        finally:
            self._frames.painted((thread_time_ns() - start) / 1e6)

    def _paint(self):
        # Cache axes and curves separately from the interactive overlay.
        dpr = self.devicePixelRatioF()
        # Qt already double-buffers QWidget paints. During navigation draw
        # directly into that buffer and clear it before painting any curves.
        live = (self._fast or (self._pan is not None and self._series_zoom)) and self._renderer is PainterRenderer
        if not live and (self._image is None or self._image.size() != self.size() * dpr
                         or self._image.devicePixelRatio() != dpr):
            self._image = QPixmap(self.size() * dpr)
            self._image.setDevicePixelRatio(dpr)
            self._image.fill(Qt.GlobalColor.white)
            with QPainter(self._image) as p:
                self._paint_base(p)
        with QPainter(self) as p:
            if live:
                self._image = None
                p.fillRect(self.rect(), Qt.GlobalColor.white)
                p.save()
                self._paint_base(p)
                p.restore()
            else:
                p.drawPixmap(0, 0, self._image)
            if not self._error:
                # The title remains available if log hides every data point.
                self._draw_y_title(p, screen=True)
            if not self._message:
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                self._draw_zones(p)
                if self._peer_x is not None and self._limits[0] <= self._peer_x <= self._limits[1]:
                    x = self._px(self._peer_x)
                    _line(p, x, self._area.top(), x, self._area.bottom(), "#8143b6", True)
                if self._hover is not None:
                    self._draw_tip(p)
                if self._series_target is not None and self._series_target != self._limits:
                    a, b = self._limits
                    for t in self._series_target:
                        if a < t < b:
                            x = self._px(t)
                            _line(p, x, self._area.top(), x, self._area.bottom(), "#895eac", True)

    def _paint_base(self, p):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(self.font())
        _font(p)
        self._message = self._error or self._draw_curves(p)
        if self._message:
            p.setPen(QColor("#64748b"))
            p.drawText(self.rect().adjusted(26, 8, -16, -8),
                       _CENTER | Qt.TextFlag.TextWordWrap, tr(self._message))

    def _background_range(self, key, limits=None):
        """Keep the extrapolation in frame when zooming into a high signal."""
        if self._preview is not None:
            return
        left, right = self._limits if limits is None else limits
        for fit in self._trends.get(key, {}).values():
            if not fit or not fit.get("extrapolated"):
                continue
            x0, x1 = fit["time"]
            if x1 < left or x0 > right or x1 <= x0:
                continue
            y0, y1 = fit["fit"]
            if self._log and (min(y0, y1) <= 0 or x1 <= left or x0 >= right):
                continue
            for t in (max(left, x0), min(right, x1)):
                u = (t-x0)/(x1-x0)
                yield math.log10(_fit_value(y0, y1, u)) if self._log else y0+(y1-y0)*u

    def _release_strip(self):
        self._strip = None
        if self._strip_reservation is not None:
            self._strip_reservation.close()
            self._strip_reservation = None

    def _preview_window(self, a, b, width):
        # Cache a margin on all sides so a one-pixel vertical movement during
        # a horizontal drag doesn't restroke the entire timeline.
        # Overlays and axes still follow the actual viewport on every frame.
        ratio = self.devicePixelRatioF()
        if self._fast and (self._pan or self._strip) and self._renderer is PainterRenderer and self._motion.poll():
            height = self._area.height()
            pan_ratio = raster_ratio(width*_PAN_WIDTH, height*_PAN_HEIGHT, ratio, self._series_preview_limit)
            span = b-a
            if self._strip:
                start, end, size, data, _, _ = self._strip
                if (start <= a and b <= end and size == (width, height, pan_ratio)
                        and math.isclose(end-start, _PAN_WIDTH*span, rel_tol=1e-10)):
                    return data
                self._release_strip()
            cost = math.prod(_pan_size((width, height, pan_ratio))) * 4
            if cost <= _PAN_BYTES:
                self._strip_reservation = self._frames.reserve_pixels(cost)
                if self._strip_reservation is not None:
                    pad = span * (_PAN_WIDTH - 1) / 2
                    start, end = a-pad, b+pad
                    data = self._motion.window((start, end), width*_PAN_WIDTH, pan_ratio)
                    if data is not None:
                        self._strip = (start, end, (width, height, pan_ratio), data, None, None)
                        return data
                    self._release_strip()
        if self._fast and self._pan is None and hasattr(self._motion, "preview"):
            return self._motion.preview((a, b), width, ratio)
        return self._motion.window((a, b), width, ratio)

    def _draw_strip(self, p, area, curves, lo, hi):
        start, end, size, data, key, layer = self._strip
        style = (self._line_width, tuple(self._colors.get(k) for k in curves))
        height = size[1]
        span = hi - lo
        if (key is None or key[2] != style or not (key[0] <= lo and hi <= key[1])
                or not math.isclose(key[1] - key[0], span * _PAN_HEIGHT, rel_tol=1e-10)):
            self._strip = (start, end, size, data, None, None)
            del layer
            try:
                key, layer = _rasterize_pan(curves, (start, end), size, (lo, hi), self._line_width, self._colors)
            except MemoryError:
                self._release_strip()
                self._stroke_curves(p, curves, area, (lo, hi), True)
                return
            self._strip = (start, end, size, data, key, layer)
        # Translate only. Never stretch a previous raster or blend two frames.
        top = area.top() - (key[1] - hi) * height / span
        p.drawImage(QPointF(self._px(start), top), layer)

    def _prepare_curves(self, *, screen=True):
        """Keep just the current viewport. Compare samples, not list identities.

        A selection change can rebuild the joined timeline with equal values.
        Conversely, the caller may have changed a channel in place.
        """
        area = self._area
        a, b = self._limits
        start = max(0, bisect_left(self._x, a) - 1)
        stop = min(len(self._x), bisect_right(self._x, b) + 1)
        if self._fft_limit and self._fft_limit < self._x[-1]:
            stop = min(stop, bisect_right(self._x, self._fft_limit))
        # Never split a point allowance between channels. Core receives the
        # physical viewport for each channel. Export, a cold index or a failed
        # background task uses every visible observation, including gaps.
        width = max(1., area.width())
        ratio = self.devicePixelRatioF()
        pan_cache = (self._fast and self._pan is not None
                     and (self._strip is not None or (stop-start)*len(self._series) >= 2000))
        if screen and self._segments and not self._separate and (stop-start > width*ratio or pan_cache):
            self._motion.prime(self._x, self._series, self._log)
            axis = self._motion.generation, a, b, width, ratio
            if self._curve_axis == axis and not self._fast:
                return {k: self._prepared[k][1] for k in self._series}
            preview = self._preview_window(a, b, width)
            if preview is not None:
                self._core_frame = None
                self._prepared = preview
                self._curve_axis = None if self._strip or self._fast else axis
                return {k: preview[k][1] for k in self._series}
        frozen = type(self._x) is tuple and all(type(row) is tuple for row in self._series.values())
        if frozen:
            # Compare immutable timeline columns by identity without slicing.
            axis_key = self._log, start, stop
            same = getattr(self, "_frozen_axis", None) is self._x and self._curve_axis == axis_key
            self._frozen_axis = self._x
            sources = self._series
        else:
            self._frozen_axis = None
            times = self._x[start:stop]
            axis_key = self._log, times
            same = self._curve_axis == axis_key
            sources = {k: row[start:stop] for k, row in self._series.items()}
        cached = self._prepared if same else {}
        changed = {k: row for k, row in sources.items() if k not in cached or
                   (cached[k][0] is not row if frozen else cached[k][0] != row)}
        fresh = {}
        if changed:
            if frozen:
                times = self._x[start:stop]
                changed = {k: row[start:stop] for k, row in changed.items()}
            frame, fresh = prepare_curves(times, changed, width, max(1., area.height()), self._log, full=True)
            self._core_frame = frame
        self._prepared = {k: (row, *fresh[k][1:]) if k in changed else cached[k]
                          for k, row in sources.items()}
        self._curve_axis = axis_key
        return {key: data[1] for key, data in self._prepared.items()}

    def _draw_curves(self, p):
        area = self._area
        if not self._series_layer_visible("curves"):
            lo, hi = self._fixed_y or self._yview or self._yrange or (0., 1.)
            self._yrange = lo, hi
            yaxis = axis(lo, hi, area.height())

            def py(y):
                return area.bottom() - yaxis.x(y)

            self._draw_segments(p)
            self._draw_axes(p, lo, hi, py)
            p.save()
            p.setClipRect(area)
            self._draw_fits(p, self._series, py, lo, hi)
            p.restore()
            return
        screen = p.device() is self or isinstance(p.device(), QPixmap)
        if screen and self._series_zoom and self._series_image.limits == self._limits:
            self._draw_series_frame(p, area)
            return
        curves = self._prepare_curves(screen=screen)
        if self._strip and (p.device() is self or isinstance(p.device(), QPixmap)) and self._prepared is self._strip[3]:
            # Extra samples outside the screen must not set the visible Y range.
            a, b = self._limits
            visible = (pt[1] for curve in curves.values() for pt in curve if pt and a <= pt[0] <= b)
            if self._yview is not None:
                # Manual Y needs just one point inside the viewport. Avoid
                # copying and scanning every channel on every pointer event.
                self._yview = bound_y(self._yview, visible)
                ys = list(self._yview or ())
            else:
                ys = list(visible)
        else:
            ys = [v for _, _, limits in self._prepared.values() for v in limits]
        if not ys:
            if (p.device() is self or isinstance(p.device(), QPixmap)):
                self._layer = None
                self._recent_layers = []
            self._yrange = self._yview = None
            return ("Нет положительных значений. Выберите линейную шкалу." if self._log
                    else "Нет данных. Проверьте калибровку и выбранные каналы.")
        self._draw_segments(p)
        if self._heatmap:
            return self._draw_heatmap(p, curves, min(ys), max(ys))
        if self._separate:
            return self._draw_lanes(p, curves)
        if self._yview is not None and not (self._strip and self._prepared is self._strip[3]):
            # Neighbours outside the clip, fitted lines and zero padding are
            # not observations. Only actual visible curve points constrain pan.
            a, b = self._limits
            self._yview = bound_y(self._yview, (point[1] for curve in curves.values()
                                               for point in curve if point and a <= point[0] <= b))
        for key in curves:
            ys.extend(self._background_range(key))
        if self._reference:
            ys.extend(self._reference_range())
        lo, hi = self._fixed_y or self._yview or _auto_y(ys, self._log, zero=not self._zoom and (self._windows or self._markers))
        if self._lock_y:
            self._fixed_y = (lo, hi)
        self._yrange = (lo, hi)
        yaxis = axis(lo, hi, area.height())

        def py(y):
            return area.bottom() - yaxis.x(y)

        self._draw_axes(p, lo, hi, py)
        self._draw_paths(p, curves, area, py, lo, hi)

    def _draw_series_frame(self, p, area):
        image = self._series_image
        lo, hi = self._yrange = image.ylim
        yaxis = axis(lo, hi, area.height())

        def py(y):
            return area.bottom() - yaxis.x(y)

        self._draw_segments(p)
        self._draw_axes(p, lo, hi, py)
        image.draw(p, area)
        p.save()
        p.setClipRect(area)
        self._draw_fits(p, self._series, py, lo, hi)
        p.restore()

    def _draw_segments(self, p):
        self._labels = []
        measurements = self._series_layer_visible("measurements")
        regions = self._series_layer_visible("regions")
        if not self._segments or not (measurements or regions):
            return
        r = self._area
        p.save()
        pitch = self._label_pitch
        labels = list(timeline_labels(self._segments, self._active, self._px, r.left(), r.right(), pitch))
        selected_label = next((x for _, _, _, _, x, active, _ in labels if active), None)
        previous_label = -math.inf
        for seg, left, right, center, x, active, ink in labels:
            if active and regions:
                p.fillRect(QRectF(left, r.top(), right-left, r.height()), QColor("#f3e8fc"))
            if regions and not active and seg.get("windows"):
                for key, pair in seg["windows"].items():
                    if key in _ZONES:
                        self._fill_zone(p, key, pair, seg["offset"], passive=True)
            if not measurements:
                continue
            p.fillRect(QRectF(left, r.top()-5, right-left, 3), QColor(ink))
            if not active and (x - previous_label < pitch or
                               selected_label is not None and abs(x - selected_label) < pitch):
                continue
            previous_label = x
            if abs(center-x) > 1:
                _line(p, center, r.top()-5, x, r.top()-12, ink, False)
            self._labels.append((QRectF(x-pitch/2, 0, pitch, r.top()), seg["index"]))
            p.save()
            p.translate(x, r.top()-13)
            p.rotate(-90)
            p.setPen(QColor(ink))
            _font(p, self._label_px, seg["index"] == self._active)
            p.drawText(QPointF(0, round(self._label_px*.35)), self._segment_text[seg["name"]])
            p.restore()
        p.restore()

    def _draw_heatmap(self, p, curves, shared_low, shared_high):
        area = self._area
        self._yrange = (0., 1.)
        self._draw_axes(p, 0, 1, lambda y: area.bottom() - y*area.height())
        height = area.height() / len(curves)
        width = max(1, round(area.width()))
        p.save()
        self._axis_font(p, 12, True)
        a, b = self._limits
        pixels_x = axis(a, b, width-1)
        for j, (key, points) in enumerate(curves.items()):
            top = area.top() + height*j
            p.setPen(self._color(key).darker(140))
            self._draw_lane_label(p, key, top, height)
            limits = self._prepared[key][2]
            if not limits:
                continue
            lo, hi = (shared_low, shared_high) if self._shared_scale else limits
            # Use peaks for dense traces. Only bridge adjacent valid samples.
            intensity = axis(lo, hi, 255) if hi > lo else None
            pixels = [-1] * width
            previous = None
            for point in points:
                if point is None:
                    previous = None
                    continue
                x, v = point
                col = round(pixels_x.x(x)) if width > 1 else 0
                level = min(255, max(0, round(intensity.x(v)))) if intensity else 127
                if 0 <= col < width:
                    pixels[col] = max(pixels[col], level)
                if previous and col > previous[0]+1:
                    mid = (previous[0]+col)//2
                    for ix in range(max(previous[0]+1, 0), min(col, width)):
                        pixels[ix] = previous[1] if ix <= mid else level
                previous = col, level
            line = QImage(width, 1, QImage.Format.Format_RGB32)
            for ix, value in enumerate(pixels):
                line.setPixel(ix, 0, _HEAT[value] if value >= 0 else 0xffffffff)
            p.drawImage(QRectF(area.left(), top, area.width(), max(1., height-1)), line)
        p.restore()

    def _draw_lane_label(self, p, key, top, height):
        area = QRectF(25*self._space, top, 58*self._space, height)
        name = self._series_label(key)
        if self._series_labels:
            name = p.fontMetrics().elidedText(name, Qt.ElideRight, int(area.width()))
        p.drawText(area, _CENTER, name)

    def _draw_lanes(self, p, curves):
        """One independently scaled Y axis per channel, all sharing the same time map."""
        area = self._area
        height = area.height() / len(curves)
        self._yrange = (0., 1.)
        self._draw_axes(p, 0, 1, lambda y: area.bottom() - y*area.height())
        p.save()
        for j, (key, curve) in enumerate(curves.items()):
            top = area.top() + height*j
            lane = QRectF(area.left(), top+5, area.width(), height-10)
            if j:
                _line(p, 25, top, area.right(), top, "#c8d3df", False)
            p.setPen(self._color(key).darker(140))
            self._axis_font(p, 13, True)
            self._draw_lane_label(p, key, top, height)
            ys = list(self._prepared[key][2])
            self._axis_font(p, 11)
            p.setPen(QColor("#536478"))
            if not ys:
                p.drawText(lane, _CENTER, tr("Нет значений для выбранной шкалы"))
                continue
            ys.extend(self._background_range(key))
            lo, hi = _auto_y(ys, self._log, lanes=True)
            def py(y):
                return lane.bottom() - axis(lo, hi, lane.height()).x(y)
            dy = height / 2 - 12 * self._space
            for value, offset in [(min(ys), dy), (max(ys), -dy)]:
                text = _tick_label(p, 10**value if self._log else value, 55 * self._space,
                                   self._y_notation, self._log and value == round(value))
                p.drawText(QRectF(24*self._space, lane.center().y() + offset - 9*self._space,
                                  58*self._space, 18*self._space), _CENTER, text)
            self._draw_paths(p, {key: curve}, lane, py, lo, hi)
        p.restore()

    def _draw_paths(self, p, curves, area, py, lo, hi):
        # A cached screen layer lets the timeline highlight a different trace
        # without stroking every channel again. Snapshots always redraw at 3x.
        screen = (p.device() is self or isinstance(p.device(), QPixmap))
        p.setClipRect(area)
        if screen and self._fast:
            if self._strip and self._prepared is self._strip[3]:
                self._draw_strip(p, area, curves, lo, hi)
            else:
                self._stroke_curves(p, curves, area, (lo, hi), True)
        elif screen and not self._separate:
            style = tuple((k, self._colors.get(k)) for k in curves)
            # The index generation identifies one immutable snapshot (including
            # gaps). Do not pin all its Python vertices just to reuse a pixmap.
            # Unindexed inputs still need a comparison of the actual points.
            indexed = self._segments and all(row[0] is None for row in self._prepared.values())
            content = self._motion.generation if indexed else curves
            key = (self._limits, area, lo, hi, style, self.devicePixelRatioF(),
                   self._fast, self._log, self._line_width, self._renderer, content)
            # Compare the same complete render key as for the active layer.
            # Only screen rasters participate. Export always draws original data.
            if self._layer is None or self._layer[0] != key:
                hit = next((i for i, layer in enumerate(self._recent_layers)
                            if layer[0] == key), None)
                cached = self._recent_layers.pop(hit) if hit is not None else None
                if self._layer and self._layer[2]:
                    self._recent_layers.insert(0, self._layer)
                    used = sum(layer[2] for layer in self._recent_layers)
                    while used > _PREVIOUS_LAYER_BYTES or len(self._recent_layers) > 10:
                        used -= self._recent_layers.pop()[2]
                self._layer = cached
            if self._layer is None:
                pixmap = QPixmap(self._image.size())
                pixmap.setDevicePixelRatio(self._image.devicePixelRatio())
                pixmap.fill(Qt.GlobalColor.transparent)
                with QPainter(pixmap) as painter:
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                    painter.setClipRect(area)
                    self._stroke_curves(painter, curves, area, (lo, hi), True)
                # Charge physical pixels
                # plus a conservative estimate for retained Python vertices.
                count = sum(map(len, curves.values()))
                cost = pixmap.width() * pixmap.height() * 4 + (0 if indexed else 128 * count)
                retain = not self._fast and count >= 2000 and cost <= _PREVIOUS_LAYER_BYTES
                self._layer = key, pixmap, cost if retain else 0
            raster = self._layer[1]
            p.drawPixmap(0, 0, raster)
            if (indexed and self._renderer is PainterRenderer
                    and getattr(self._motion, "has_saved_index", lambda: False)()):
                ratio = raster.devicePixelRatio()
                region = QRectF(area.x()*ratio, area.y()*ratio, area.width()*ratio, area.height()*ratio)
                image = CurveImage(raster, region, self._limits, (lo, hi), False,
                                   self._fixed_y is None and self._yview is None,
                                   covers_curves(self._prepared, (lo, hi), area.height(), 1.55 * self._line_width))
                self._series_image = image
                if image.limits == self._extent and self._yview is None:
                    self._series_overview = image
                self._schedule_series_ahead()
        else:
            self._stroke_curves(p, curves, area, (lo, hi), screen)
        self._draw_fits(p, curves, py, lo, hi)
        p.setClipping(False)

    def _draw_fits(self, p, curves, py, lo, hi):
        if self._reference and self._reference["channel"] in curves:
            self._draw_reference(p, py)
        if self._series_layer_visible("baseline") and self._trends and self._preview is None:
            for key in curves:
                if self._trends.get(key):
                    self._draw_trends(p, key, py, lo, hi)

    def _reference_range(self):
        ref = self._reference
        a, b = self._limits
        start, stop = bisect_left(ref["x"], a), bisect_right(ref["x"], b)
        for line in (ref["values"], *(ref["band"] or ())):
            for v in line[start:stop]:
                if v is not None and (not self._log or v > 0):
                    yield math.log10(v) if self._log else v

    def _draw_reference(self, p, py):
        ref = self._reference
        grid = ref["x"]
        a, b = self._limits
        start = max(0, bisect_left(grid, a)-1)
        stop = min(len(grid), bisect_right(grid, b)+1)
        left, horizontal = self._area.left(), axis(a, b, self._area.width())
        def point(i, v):
            if v is None or (self._log and v <= 0):
                return None
            return QPointF(left + horizontal.x(grid[i]), py(math.log10(v) if self._log else v))
        line, band = QPainterPath(), QPainterPath()
        bottom, previous = [], None
        for i in range(start, stop):
            value = point(i, ref["values"][i])
            if value is not None:
                if previous is None:
                    line.moveTo(value)
                else:
                    line.lineTo(value)
            previous = value
            if ref["band"]:
                lo, hi = (point(i, side[i]) for side in ref["band"])
                if lo is not None and hi is not None:
                    if bottom:
                        band.lineTo(hi)
                    else:
                        band.moveTo(hi)
                    bottom.append(lo)
                if (lo is None or hi is None or i == stop-1) and bottom:
                    for v in reversed(bottom):
                        band.lineTo(v)
                    band.closeSubpath()
                    bottom.clear()
        p.fillPath(band, QColor(117, 62, 165, 34))
        p.strokePath(line, QPen(QColor("#7937ab"), 1.65*self._line_width, Qt.PenStyle.DashLine))

    def _stroke_curves(self, p, curves, area, ylim, split):
        plan = RenderPlan(area.width(), area.height(), curves, self._limits, ylim,
                          self._colors, fast=split and self._fast, frame=self._core_frame)
        target = self._renderer(p, area.left(), area.top(), weight=1.55 * self._line_width, split=split)
        target.render(plan, self._chart)

    def _positive_samples(self, x0, x1, y0, y1):
        """Bound a local straight-line fit by actual sample times with positive predictions."""
        slope = (y1-y0)/(x1-x0)

        def value(t):
            return y0 + slope*(t-x0) if t-x0 <= x1-t else y1 + slope*(t-x1)

        start = bisect_left(self._x, x0)
        stop = bisect_right(self._x, x1)
        if y0 <= 0:
            start = bisect_right(self._x, 0, start, stop, key=value)
        else:
            stop = bisect_left(self._x, 0, start, stop, key=lambda t: -value(t))
        if start < stop:
            first, last = self._x[start], self._x[stop-1]
            return first, last, value(first), value(last)
        return None

    def _draw_trends(self, p, key, py, lo, hi):
        """Draw window fits in raw CPS, clipped to this channel's visible extent."""
        left, right = self._limits
        if self._log:
            lo, hi = 10.0**lo, 10.0**hi
        measured, extended = QPainterPath(), QPainterPath()
        knots = QPainterPath()
        knots.setFillRule(Qt.FillRule.WindingFill)
        for fit in self._trends[key].values():
            if not fit:
                continue
            path = extended if fit.get("extrapolated") else measured
            x0, x1 = fit["time"]
            y0, y1 = fit["fit"]
            if x1 <= x0 or x1 < left or x0 > right or max(y0, y1) < lo or min(y0, y1) > hi:
                continue
            # A local OLS line has sample times inside the fitted window.
            # A link between background knots has no such interior support.
            if self._log and min(y0, y1) <= 0 and not fit.get("extrapolated"):
                samples = self._positive_samples(x0, x1, y0, y1)
                if samples is None:
                    continue
                x0, x1, y0, y1 = samples
            if self._log and (min(y0, y1) <= 0 or x0 == x1):
                for t, y in ((x0, y0), (x1, y1)):
                    if left <= t <= right and y > 0 and lo <= y <= hi:
                        knots.addEllipse(QPointF(self._px(t), py(math.log10(y))), 2, 2)
                continue
            dx, dy = x1 - x0, y1 - y0
            # Clip in CPS before projecting the fit into screen coordinates.
            a, b = max(0, (left-x0)/dx), min(1, (right-x0)/dx)
            if dy:
                first, last = sorted(((lo-y0)/dy, (hi-y0)/dy))
                a, b = max(a, first), min(b, last)
            if a >= b:
                continue
            start, end = self._px(x0+a*dx), self._px(x0+b*dx)
            # A straight line in CPS is curved after a logarithmic projection.
            steps = max(1, math.ceil((end-start)/2)) if self._log and dy else 1
            for j in range(steps + 1):
                u = j / steps
                fraction = a + u*(b-a)
                y = py(math.log10(_fit_value(y0, y1, fraction)) if self._log else y0 + fraction*dy)
                point = QPointF(start + u*(end-start), y)
                if j:
                    path.lineTo(point)
                else:
                    path.moveTo(point)
        for path, dark in ((measured, 175), (extended, 125)):
            pen = QPen(self._color(key).darker(dark), self._line_width)
            pen.setDashPattern([4, 3])
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.strokePath(path, pen)
        if not knots.isEmpty():
            p.fillPath(knots, self._color(key).darker(125))

    def _color(self, key):
        return QColor(self._colors.get(key, "#0072b2"))

    def _draw_y_title(self, p, *, screen):
        p.save()
        p.setPen(QColor("#33475b"))
        self._axis_font(p, 12, True)
        center = self._area.center().y()
        height = self.height()
        if screen and self._separate:
            visible = self.visibleRegion().boundingRect()
            if 0 < visible.height() < height:
                height = visible.height()
                center = visible.center().y()
        caption = _isotope(tr(self._ylabel))
        metrics = p.fontMetrics()
        if height == self.height() and metrics.horizontalAdvance(caption) > 2 * min(center, height-center) - 10:
            center = height / 2
            caption = metrics.elidedText(caption, Qt.TextElideMode.ElideMiddle, max(1, height-10))
        p.translate(13 * self._space, center)
        p.rotate(-90)
        bounds = QRectF(-height/2 + 5, -12 * self._space, height-10, 24 * self._space)
        text = p.drawText(bounds, _CENTER, caption)
        if screen:
            # Use the actual rotated text bounds. Ignore the scaled PNG painter.
            self._y_title_rect = p.worldTransform().mapRect(text.intersected(bounds))
            if (self.underMouse() and not (self.picking or self._pan or self._handle or self._moving or self._mask_drag)
                    and self._y_title_rect.contains(self.mapFromGlobal(QCursor.pos()))):
                self.setCursor(Qt.CursorShape.PointingHandCursor)
        p.restore()

    def _draw_frequency_limit(self, p, marked):
        area = self._area
        edge = self._px(self._x[-1])
        zone = QRectF(edge, area.top(), area.right() - edge, area.height())
        p.fillRect(zone, QColor("#eef1f5"))
        _line(p, edge, area.top(), edge, area.bottom(), "#8391a4")
        _font(p, 12, True)
        p.setPen(QColor("#536478"))
        text = tr("Выше предела Найквиста")
        limit = "fs/2 = " + _tick(float(f"{self._x[-1]:.5g}")) + tr(" Гц")
        metrics = p.fontMetrics()
        width = metrics.horizontalAdvance(limit) + 10
        if zone.width() >= max(width, metrics.horizontalAdvance(text) + 10):
            p.drawText(zone, _CENTER, text + "\n" + limit)
        elif zone.width() >= width:
            p.drawText(zone, _CENTER, limit)
        else:
            # A limit just below 15 Hz leaves too little room inside the band.
            box = QRectF(area.right() - width, 4, width, 23)
            p.drawText(box, _CENTER, limit)
            marked.append(box)

    def _draw_axes(self, p, lo, hi, py):
        r = self._area
        a, b = self._limits
        self._axis_font(p)
        count = max(3, r.height() / (39 * self._space))
        if self._log and hi - lo > 2:
            ticks = range(math.ceil(lo), math.floor(hi) + 1, math.ceil((hi - lo) / count))
        elif self._log and hi - lo < 0.6:
            ticks = [math.log10(v) for v in _linear(10**lo, 10**hi, count) if v > 0]
        else:
            ticks = _linear(lo, hi, count)
        for v in (() if self._separate else ticks):
            y = py(v)
            self._y_tick(p, r, y, 10**v if self._log else v, rotated_title=True,
                         scientific=self._log and v == round(v))
        xticks = self._horizontal_ticks(a, b, max(2, r.width() / (85 * self._space)))
        if self._fft_limit and self._zoom is None:
            xticks = [v for v in xticks if r.right() - self._px(v) > 40 * self._space] + [b]
        for v in xticks:
            x = self._px(v)
            if self._grid:
                _line(p, x, r.top(), x, r.bottom(), "#e4ebf1")
            self._x_tick(p, r, x, v)
        marked = []
        if self._fft_limit and b > self._x[-1] and not math.isclose(b, self._x[-1], rel_tol=1e-12):
            self._draw_frequency_limit(p, marked)
        _line(p, r.left(), r.top(), r.left(), r.bottom(), _AXIS, False)
        _line(p, r.left(), r.bottom(), r.right(), r.bottom(), _AXIS, False)
        p.setPen(QColor("#33475b"))
        self._x_title(p, r, self._xlabel)
        _font(p, 12, True)
        for i, (value, label) in enumerate(self._markers):
            x = self._px(value)
            if not r.left() <= x <= r.right():
                continue
            width = max(30, p.fontMetrics().horizontalAdvance(label) + 10)
            center = max(width / 2, min(x, self.width() - width / 2))
            label_rect = QRectF(center - width / 2, 4, width, 23)
            if not any(label_rect.intersects(existing) for existing in marked):
                color = "#c15627" if not i else "#78899a"
                _line(p, x, r.top(), x, r.bottom(), color)
                p.setPen(QColor(color).darker(130))
                p.drawText(label_rect, _CENTER, label)
                marked.append(label_rect)

    def _fill_zone(self, p, key, pair, offset, passive=False):
        r = self._area
        x0, x1 = [self._px(self._x[offset+j]) for j in pair]
        left, right = max(r.left(), x0), min(r.right(), x1)
        if left > right:
            return None
        fill = QColor(_ZONES[key][1])
        if self._segments:
            fill.setAlpha(30 if passive else 54)
        else:
            fill.setAlpha(27 if key == "bg" else 16)
        p.fillRect(QRectF(left, r.top(), right-left, r.height()), fill)
        return x0, x1, left, right

    def _draw_zones(self, p):
        if not (self.picking or self._series_layer_visible("regions")):
            return
        r = self._area
        _font(p, 12, True)
        bands, tags = self._mask_geometry()
        self._draw_masks(p, bands)
        for key, pair in (self._preview or self._peer_windows or self._windows).items():
            if key == "mask":
                continue
            text, ink = _ZONES[key]
            bounds = self._fill_zone(p, key, pair, self._offset)
            if not bounds or not self._handles_visible():
                continue
            x0, x1, _, _ = bounds
            grip = self._move_rect(key)
            if not grip.isEmpty():
                held = self._moving and self._moving[0] == key
                p.setPen(QPen(QColor(ink), 1))
                p.setBrush(QColor(ink if held else "#f9fbff"))
                p.drawRoundedRect(grip, 5, 5)
                p.setPen(QColor("white") if held else QColor(ink).darker(125))
                text = tr(text)
                labels = (text, text[0]) if self.intervals_locked else ("↔  " + text, text, "↔ " + text[0], "↔")
                for label in labels:
                    if p.fontMetrics().horizontalAdvance(label) + 4 <= grip.width():
                        p.drawText(grip, _CENTER, label)
                        break
            handle_top = r.top() + (1 if self._segments else -11)
            for x in (x0, x1):
                if r.left() <= x <= r.right():
                    _line(p, x, r.top(), x, r.bottom(), ink)
                    if self.intervals_locked:
                        continue
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(ink))
                    p.drawRoundedRect(QRectF(x - 4.5, handle_top, 9, 20), 3, 3)
                    _line(p, x, handle_top+5, x, handle_top+15, "#ffffff", False)
        if self._pick_start is not None:
            x = self._px(self._x[self._offset+self._pick_start])
            ink = _MASK_INK if self.picking == "mask" else _ZONES[self.picking][1]
            _line(p, x, r.top(), x, r.bottom(), ink, False)
        elif self._handle:
            key, end = self._handle
            value = self._x[self._offset + self._preview[key][end]]
            self._bubble(p, self._px(value), r.top() + 16, value, [])
        if tags and p.device() is self:
            self._draw_mask_tags(p, tags)

    def _draw_masks(self, p, bands):
        if not bands:
            return
        area = self._area
        p.save()
        p.setClipRect(area)
        for i, left, right, y, h in bands:
            active = p.device() is self and (i == self._mask_selected or self._mask_hot and self._mask_hot[0] == i)
            start, end = max(area.left(), left-1), min(area.right(), right+1)
            p.fillRect(QRectF(start, y, max(3., end-start), h), QColor(220, 57, 78, 86 if active else 64))
            for x in (left, right):
                if area.left() <= x <= area.right():
                    _line(p, x, y, x, y+h, _MASK_INK, not active, 2 if active else 1)
        p.restore()

    def _draw_mask_tags(self, p, tags):
        p.save()
        _font(p, 12, True)
        for i, rect in tags.items():
            active = i == self._mask_selected
            hover = self._mask_hot and self._mask_hot[0] == i
            border = QColor("#b02e40")
            p.setPen(QPen(border, 1))
            p.setBrush(QColor("#ffdae0" if active or hover else "white"))
            p.drawRoundedRect(rect, 4, 4)
            x, y = rect.center().x(), rect.center().y()
            for d in (-4, 4):
                _line(p, x-4, y+d, x+4, y-d, border, False, 1.8)
            if self._mask_preview and i == self._mask_selected:
                text = self._mask_times(*self._mask_preview)
                w = min(self.width()-4, p.fontMetrics().horizontalAdvance(text)+16)
                x = max(2, min(rect.center().x()-w/2, self.width()-w-2))
                box = QRectF(x, rect.bottom()+5, w, 22)
                p.setPen(border)
                p.setBrush(QColor("white"))
                p.drawRoundedRect(box, 4, 4)
                p.drawText(box, _CENTER, p.fontMetrics().elidedText(text, Qt.ElideMiddle, int(w-6)))
        p.restore()

    def _bubble(self, p, x, y, value, rows, segment=None):
        xlabel = tr(self._xlabel)
        unit = xlabel.rsplit(",", 1)[-1].strip() if "," in xlabel else ""
        title = f"{value:.7g} {unit}".strip()
        _font(p, 12, True)
        if segment:
            name = p.fontMetrics().elidedText(segment["name"], Qt.TextElideMode.ElideRight,
                                             max(32, self.width()//2 - 60))
            title = name + "   ·   " + title
        w = max(148 if rows else 66, p.fontMetrics().horizontalAdvance(title) + 20)
        entries = [(key, self._series_label(key), "—" if val is None else f"{val:.5g}") for key, val in rows]
        if self._series_labels and entries:
            _font(p)
            metrics = p.fontMetrics()
            values = max(metrics.horizontalAdvance(text) for _, _, text in entries)
            names = max(metrics.horizontalAdvance(name) for _, name, _ in entries)
            # Reserve a separate, right-aligned column for the widest number.
            w = min(self.width() - 4, max(w, min(420, 47 + names + values)))
            entries = [(key, metrics.elidedText(name, Qt.ElideRight, max(0, w - 47 - values)), text)
                       for key, name, text in entries]
            _font(p, 12, True)
            title = p.fontMetrics().elidedText(title, Qt.ElideRight, w - 20)
        h = 30 + len(rows) * 19
        x = max(2, x - w - 12) if x + w + 12 > self.width() else x + 12
        visible = self.visibleRegion().boundingRect()
        y = max(visible.top()+2, min(visible.bottom() - h - 2, y))
        p.setPen(QColor("#cbd5e1"))
        p.setBrush(QColor(255, 255, 255, 247))
        p.drawRoundedRect(QRectF(x, y, w, h), 6, 6)
        p.setPen(QColor("#1e3448"))
        p.drawText(QPointF(x + 10, y + 19), title)
        _font(p)
        for i, (key, name, text) in enumerate(entries):
            row = y + 34 + i * 19
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self._color(key))
            p.drawEllipse(QPointF(x + 13, row), 4, 4)
            p.setPen(QColor("#33475b"))
            p.drawText(QPointF(x + 25, row + 4), name)
            p.drawText(QPointF(x + w - p.fontMetrics().horizontalAdvance(text) - 10, row + 4), text)

    def _draw_tip(self, p):
        segment = self._segment(self._hover)
        if self._segments and not segment:
            return
        j = self._nearest(self._hover)
        x = self._px(self._x[j])
        if not self._area.left() <= x <= self._area.right() or not self._x[0] <= self._at(self._hover) <= self._x[-1]:
            return
        _line(p, x, self._area.top(), x, self._area.bottom(), "#64758b")
        count = max(1, min(12, (self.visibleRegion().boundingRect().height() - 35) // 19))
        keys = list(self._series)
        if self._separate:
            lane = int((self._hover.y()-self._area.top()) / self._area.height()*len(keys))
            keys = [keys[min(lane, len(keys)-1)]]
        rows = [(k, self._series[k][j]) for k in keys[:count]]
        self._bubble(p, x, self._hover.y() - 24, self._x[j], rows, segment)
