"""Coalesce QWidget damage and let Scientific Core pace the submissions."""
from dataclasses import dataclass
from functools import partial
from math import ceil, isfinite
from weakref import ref

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QTimer, Slot
from PySide6.QtGui import QGuiApplication, QRegion

try:
    from scientific_core import resources
    from scientific_core.lifecycle import ScopeClosed
except ModuleNotFoundError as exc:
    if exc.name not in ("scientific_core", "scientific_core.resources"):
        raise
    resources = None
    ScopeClosed = ()


def application_group():
    """All windows share a single host. A separate application owns a separate budget."""
    app = QGuiApplication.instance()
    if app is None or not hasattr(resources, "ResourceGroup"):
        return None
    if not hasattr(app, "_scientific_display_group"):
        from scientific_core.lifecycle import ResourceScope
        scope = ResourceScope()
        # Core caps slots at the detected CPU width. Its default memory grant
        # is zero, so give the desktop a shared ceiling for transient rasters.
        limits = resources.Resources(slots=64, memory_bytes=48*1024**2)
        if hasattr(resources, "LocalTelemetry"):
            host = resources.ResourceHost.local(limits, policy=resources.Policy(mode="balanced"))
            # Collect only local process data. One timer for the entire desktop,
            # outside paintEvent, with no polling while the application is idle.
            readings = scope.enter(resources.LocalTelemetry())
            timer = QTimer(app, singleShot=True, interval=1000)
            timer.timeout.connect(partial(host.sample, readings))
            scope.on_stop(timer.stop)

            def record(timing):
                if not scope.closed:
                    readings.record_frame(timing)
                    if not timer.isActive():
                        timer.start()

            app._scientific_display_timing = record
        else:
            host = resources.ResourceHost.local(limits)
        app._scientific_display_group = resources.ResourceGroup(host, scope, host.limits)
        app.aboutToQuit.connect(scope.close)
    return app._scientific_display_group


@dataclass(frozen=True)
class FrameStats:
    requests: int
    updates: int
    rendered: int
    last_cpu_ms: float | None
    effective_hz: float | None
    pending: bool
    rates: object | None


def _retire(owner, pacer, *_):
    # Cyclic GC can clear the Python child before Qt emits parent.destroyed.
    # Keep only the Core resource alive, never the dying widget or its wrapper.
    bridge = owner()
    if bridge is not None:
        bridge.close()
    elif pacer is not None:
        pacer.close()


class FrameBridge(QObject):
    """One GUI-thread owner per widget. Pair request() with painted() in paintEvent.

    All frame costs and rates refer to work submitted by this bridge. A normal
    QWidget cannot confirm actual display times. The Core leaves these unknown.
    With older SDKs we only coalesce damage within the Qt event loop.
    """
    def __init__(self, widget, *, resource_group=None, refresh_hz=None):
        super().__init__(widget)
        self._timer = QTimer(self, singleShot=True, timerType=Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._dispatch)
        self._requests = self._updates = self._rendered = 0
        self._last_cpu = self._mode = self._ticket = self._region = None
        self._queued = self._closed = False
        self._visible = widget.isVisible()
        self._group = resource_group
        self._motion_cpu = None
        self._pacer = None
        factory = (getattr(resources, "FramePacer", None) if resource_group is None
                   else getattr(resource_group, "frame_pacer", None))
        if factory is not None:
            if refresh_hz is None:
                refresh_hz = max([60, *(s.refreshRate() for s in QGuiApplication.screens())])
            self._pacer = factory(refresh_hz=refresh_hz, min_fps=min(refresh_hz, 30), max_in_flight=1)
            self._display()
            self._pacer.set_visible(self._visible)
        widget.installEventFilter(self)
        widget.destroyed.connect(partial(_retire, ref(self), self._pacer))

    def _display(self):
        screen = self.parent().screen()
        hz = screen.refreshRate() if screen else 0
        self._pacer.set_display(hz if hz > 0 else None)

    def eventFilter(self, obj, event):
        kind = event.type()
        if self._closed:
            return False
        if kind == QEvent.Type.Hide:
            pending = self._queued or self._ticket is not None
            self.cancel()
            self._visible = False
            if pending:
                self._queued, self._mode = True, "final"
        elif kind == QEvent.Type.Show:
            self._visible = True
        elif kind != QEvent.Type.ScreenChangeInternal:
            return False
        if self._pacer is not None:
            try:
                self._pacer.set_visible(self._visible)
                if self._visible:
                    self._display()
            except ScopeClosed:
                self.close()
        if self._visible and self._queued:
            self._schedule()
        return False

    def request(self, mode="motion", rect=None):
        """Invalidate the whole widget, or a QRect, QRectF or QRegion in local coordinates."""
        if self._closed:
            return
        if mode not in ("motion", "overlay", "refine", "results", "progress", "final"):
            raise ValueError("Unknown presentation mode.")
        if rect is not None:
            rect = QRegion(rect.toAlignedRect() if isinstance(rect, QRectF) else rect)
            rect = rect.intersected(self.parent().rect())
            if rect.isEmpty():
                return
        self._requests += 1
        if not self._queued:
            self._region = rect
        elif rect is None:
            self._region = None
        elif self._region is not None:
            self._region |= rect
        reschedule = not self._queued or self._mode != mode
        self._queued, self._mode = True, mode
        if reschedule:
            self._schedule()

    def _schedule(self):
        if self._closed or not self._visible or self._ticket is not None:
            return
        self._timer.stop()
        if self._pacer is None:
            self._timer.start(0)
            return
        try:
            self._pacer.request(self._mode)
            delay = self._pacer.delay_ms
            if delay is not None:
                self._timer.start(ceil(delay))
        except ScopeClosed:
            self.close()

    @Slot()
    def _dispatch(self):
        if self._closed or not self._visible:
            return
        if self._ticket is not None or not self._queued:
            # A clipped widget can lose its paint event after update(). Retire
            # that ticket and retry only if more damage arrived in the meantime.
            retry = self._queued
            self.cancel()
            if retry:
                self._queued, self._mode = True, "final"
                self._schedule()
            return
        widget = self.parent()
        visible = widget.visibleRegion()
        if not widget.updatesEnabled() or visible.isEmpty() or (
                self._region is not None and not visible.intersects(self._region)):
            self.cancel()
            return
        if self._pacer is not None:
            try:
                self._ticket = self._pacer.begin()
            except ScopeClosed:
                self.close()
                return
            if self._ticket is None:
                self._schedule()
                return
        else:
            self._ticket = True
        region, self._region, self._queued = self._region, None, False
        self._updates += 1
        self._timer.start(500)
        if region is None:
            widget.update()
        else:
            widget.update(region)

    def painted(self, cpu_ms):
        """Retire one Qt submission. Ignore unrequested paints such as exposures."""
        if self._ticket is None:
            return
        if not isfinite(cpu_ms) or cpu_ms < 0:
            raise ValueError("Expected finite nonnegative CPU time in milliseconds.")
        ticket, self._ticket = self._ticket, None
        self._timer.stop()
        self._last_cpu = float(cpu_ms)
        if self._mode == "motion":
            self._motion_cpu = self._last_cpu
        self._rendered += 1
        if self._pacer is not None:
            self._pacer.rendered(ticket)
            timing = resources.FrameTiming(cpu_ms=self._last_cpu)
            self._pacer.complete(ticket, timing)
            record = getattr(QGuiApplication.instance(), "_scientific_display_timing", None)
            if record and self._group is not None:
                record(timing)
        if self._queued:
            self._schedule()
        elif self._pacer is not None and self._mode in ("motion", "overlay"):
            self._timer.start(250)

    def cancel(self):
        """Discard queued damage, release any ticket and permit future requests."""
        if self._closed:
            return
        self._timer.stop()
        self._queued = False
        self._region = self._mode = None
        if self._pacer is not None:
            if self._ticket is not None:
                self._pacer.complete(self._ticket)
            try:
                self._pacer.idle()
            except ScopeClosed:
                self._closed = True
        self._ticket = None

    def close(self):
        if not self._closed:
            self.cancel()
            self._closed = True
            if self._pacer is not None:
                self._pacer.close()

    def motion_columns(self, initial=1200):
        """Use Core's live frame allowance for transient detail only."""
        if self._closed or not self._pacer or not hasattr(self._group, "frame_budget_ms"):
            return initial
        target = 800 / self._pacer.display_hz
        budget = self._group.frame_budget_ms(target)
        cost = self._motion_cpu
        factor = min(1., budget / max(target, cost or 0.))
        if self._group.pressure:
            factor = min(factor, .5)
        return max(initial//4, round(initial*factor))

    def reserve_pixels(self, size):
        if self._closed or not hasattr(self._group, "reserve") or getattr(self._group, "pressure", None):
            return None
        try:
            return self._group.reserve(resources.Resources(memory_bytes=size))
        except (ScopeClosed, resources.ResourceBusy, ValueError):
            return None

    def stats(self):
        rates = hz = None
        if not self._closed and self._pacer is not None:
            try:
                rates = self._pacer.rates()
                hz = self._pacer.effective_hz
            except ScopeClosed:
                self.close()
        return FrameStats(self._requests, self._updates, self._rendered, self._last_cpu,
                          hz, self._queued or self._ticket is not None, rates)
