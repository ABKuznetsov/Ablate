"""Exercise native pinch, high-resolution scrolling and mouse input on chart widgets."""
import importlib
from math import isclose
import os
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from laicp import navigation

extent = (0., 100.)
x = [i/10 for i in range(1001)]


def close(pair, expected):
    assert all(isclose(a, b, abs_tol=1e-8) for a,b in zip(pair, expected, strict=True)), (pair, expected)


def model():
    view = navigation.trackpad_view
    zoomed = view(extent, extent, 800, 200, magnify=1.)
    close(zoomed, (12.5, 62.5))
    close(view(zoomed, extent, 800, 200, magnify=-.5), extent)
    close(view(zoomed, extent, 800, 200, dx=80, dy=1), (7.5,57.5))
    close(view(zoomed, extent, 800, 200, dx=-3000), (50,100))
    for delta in (0., float("nan"), -1., float("inf")):
        close(view(zoomed, extent, 800, 200, magnify=delta), zoomed)
    many = extent
    for _ in range(60):
        many = view(many, extent, 800, 200, dy=1)
    close(many, view(extent, extent, 800, 200, dy=60))
    assert 80 < many[1] - many[0] < 100
    close(view(many, extent, 800, 200, dy=-60), extent)
    print("trackpad model OK")


def qt():
    from laicp import qt_plugin as q
    ep = q.entry_point(q.bundled_pin())
    app = ep.application()
    print("Qt platform", app.platformName())
    from PySide6.QtCore import QPointF, QPoint, Qt
    from PySide6.QtGui import QNativeGestureEvent, QPointingDevice, QWheelEvent
    ui = ep.__package__.rsplit(".", 1)[0] + ".ui."
    w = importlib.import_module(ui+"plot").Plot()
    w.resize(880, 480)
    w.set_data(x, {"A": x}, {"A":"#333333"}, "Time", "Counts")
    w.show()
    app.processEvents()
    area = w._area
    pos = QPointF(area.left()+area.width()*.25, area.center().y())
    types = Qt.NativeGestureType
    phases = Qt.ScrollPhase

    def send(kind, value=0., at=pos):
        event = QNativeGestureEvent(kind, QPointingDevice.primaryPointingDevice(), 2,
                                    at, at, w.mapToGlobal(at), value, QPointF())
        app.sendEvent(w, event)
        return event.isAccepted()

    def scroll(dx, dy, angle=0, phase=phases.ScrollUpdate):
        event = QWheelEvent(pos, w.mapToGlobal(pos), QPoint(dx, dy), QPoint(0, angle),
                            Qt.NoButton, Qt.NoModifier, phase, False)
        app.sendEvent(w, event)

    assert send(types.BeginNativeGesture)
    assert send(types.ZoomNativeGesture, .25)
    send(types.ZoomNativeGesture, .6)
    send(types.EndNativeGesture)
    close(w._limits, (12.5,62.5))
    assert isclose(w._at(pos), 25.)
    send(types.ZoomNativeGesture, .4, QPointF(1,1))
    close(w._limits, (12.5,62.5))
    w.lock_axes(True, False)
    send(types.ZoomNativeGesture, .4)
    scroll(-80, 1)
    close(w._limits, (12.5,62.5))
    w.lock_axes(False, False)
    scroll(-80, 1)
    assert w._limits[0] > 12.5 and isclose(w._limits[1]-w._limits[0], 50.)
    w.reset_zoom()
    scroll(0, 3, 120)
    assert 98 < w._limits[1]-w._limits[0] < 100
    prior = w._limits
    scroll(0, 30, 120, phases.ScrollMomentum)
    scroll(0, 0, 0, phases.ScrollEnd)
    close(w._limits, prior)
    send(types.SmartZoomNativeGesture, 0)
    close(w._limits, extent)
    scroll(0, 0, 120, phases.NoScrollPhase)
    assert isclose(w._limits[1]-w._limits[0], 100/navigation.ZOOM_STEP)
    w.reset_zoom()
    segment = dict(name="A", index=1, start=0., end=100., offset=0, windows={})
    w.set_data(x, {"A": x}, {"A":"#333333"}, "Time", "Counts", segments=[segment])
    app.processEvents()
    scroll(0, 25)
    assert w._fast and w._gesture_end.isActive()
    scroll(0, 0, phase=phases.ScrollEnd)
    assert not w._fast and not w._gesture_end.isActive()
    send(types.ZoomNativeGesture, .2)
    assert w._fast and w._gesture_end.isActive()
    scroll(0, 0, 120, phases.NoScrollPhase)
    assert not w._gesture_end.isActive()
    scroll(0, 0, phase=phases.ScrollEnd)
    assert w._transition is not None
    w.close()
    print("Qt native gestures OK")


def tk():
    import tkinter
    from laicp.display.series import Chart
    from laicp.tk_chart import ChartTools, LEFT, TOP
    from laicp.tk_shell import Desktop
    root = tkinter.Tk()
    w = ChartTools()
    w.canvas = tkinter.Canvas(root, width=940, height=360)
    w.canvas.pack()
    w.drag = w.bounds = None
    w.chart = SimpleNamespace(x=x, joined=False)
    w.plan = SimpleNamespace(width=800, height=250, xlim=extent)
    w.redraw = lambda: None
    w.bind_zoom()
    root.update()
    px, py = LEFT+200, TOP+100
    assert w.trackpad(px, py, magnify=1.)
    close(w.bounds, (12.5,62.5))
    assert not w.trackpad(2, 1, magnify=.1)
    w.drag = ("pan",)
    assert not w.trackpad(px, py, magnify=.1)
    w.drag = None
    if tkinter.TkVersion >= 9:
        w.canvas.event_generate("<TouchpadScroll>", x=px, y=py, delta=(80<<16)|1)
        close(w.bounds, (7.5,57.5))
        w.canvas.event_generate("<TouchpadScroll>", x=px, y=py, delta=65533)
        assert 50 < w.bounds[1]-w.bounds[0] < 52
    w.reset_zoom()
    w.canvas.event_generate("<MouseWheel>", x=px, y=py, delta=120)
    assert 0 < w.bounds[1]-w.bounds[0] < 100
    # Even sparse data must move continuously between two readings.
    sparse = [0., 20., 60., 100.]
    w.chart = Chart("Sparse", sparse, {"A": sparse}, {"A":"#333333"}, {}, "Time", "Counts")
    w.bounds = (12.5, 62.5)
    plan = w.screen_plan(w.chart, 800, 250)
    close(plan.xlim, w.bounds)
    assert isclose(plan.x(20.), 120.)
    paths = []
    painter = SimpleNamespace(_path=lambda key, path, color: paths.append(path.copy()))
    Desktop._curves(painter, plan, TOP)
    path, = paths
    close(path[:2], (LEFT, TOP + plan.y(12.5)))
    close(path[-2:], (LEFT + 800, TOP + plan.y(62.5)))
    w.chart = SimpleNamespace(x=x, joined=False)
    if len(sys.argv) > 2:
        import ctypes as ct
        from laicp.tk_trackpad import attach
        if sys.argv[2] != "bundle":
            assert attach(w.canvas, w.trackpad, sys.argv[2])
        driver = ct.CDLL(sys.argv[3])
        driver.sendPinch.argtypes = [ct.c_double] * 3
        driver.sendPinch.restype = ct.c_int
        driver.sendScroll.argtypes = [ct.c_double] * 4 + [ct.c_int]
        driver.sendScroll.restype = ct.c_int
        w.reset_zoom()
        root.lift()
        root.focus_force()
        root.update()
        loc = w.canvas.winfo_rootx()+px, w.canvas.winfo_rooty()+py
        assert driver.sendPinch(*loc, .25)
        close(w.bounds, (5.,85.))
        assert driver.sendScroll(*loc, 10., 0., 0)
        close(w.bounds, (4.,84.))
        assert driver.sendScroll(*loc, 0., 40., 1)
        close(w.bounds, (4.,84.))
        assert driver.sendPinch(*loc, -.2)
        close(w.bounds or extent, extent)
        print("AppKit to Tk pinch, pan and inertia OK")
    root.destroy()
    print("Tk gestures OK")


if __name__ == "__main__":
    {"model":model, "tk":tk, "qt":qt}[sys.argv[1]]()
