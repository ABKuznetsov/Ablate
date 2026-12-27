"""Regression tests for the Core plotting bridge and desktop adapters."""
from dataclasses import replace
import importlib
from math import isclose, log10
import os
import sys
import tempfile
from xml.etree import ElementTree

sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name, QT_QPA_PLATFORM="offscreen")
from laicp.display.series import Chart, prepare_curves
from laicp.display.web.svg import SvgRenderer
from laicp.navigation import axis, pan, zoom_x
from scientific_core.ui_model import PlotFrame


def verify(plan):
    for key, curve in plan.curves.items():
        for pt, pixel in zip(curve, plan.projected(key), strict=True):
            if pt is None:
                assert pixel is None
            else:
                assert isclose(plan.x(pt[0]), pixel[0], abs_tol=1e-8)
                assert isclose(plan.y(pt[1]), pixel[1], abs_tol=1e-8)


assert zoom_x((0, 100), 2, .25) == (12.5, 62.5)
assert pan((10, 30), (-1, 1), (0, 100), 10, 10, 100, 100) == ((8, 28), (-.8, 1.2))
assert axis(2**54, 2**54 + 10, 100).time_at(10) == 2**54 + 1
x = list(range(5000))
y = [5.] * len(x)
y[200], y[300], y[320], y[328], y[333] = None, 10000., -100., 0., 0.1
colors = {"Ca43": "#0072b2", "Sr88": "#119955"}
rows = {"Ca43": y, "Sr88": [2.] * len(x)}
for log in (False, True):
    chart = Chart("Series", x, rows, colors, {}, "Time", "Counts", log, True)
    preview = chart.plan(200, 320)
    export = chart.plan(200, 320, full=True)
    for plan in (preview, export):
        assert isinstance(plan.frame, PlotFrame)
        verify(plan)
        verify(replace(plan, xlim=(-12, 5500), ylim=(-4, 500)))
        assert None in plan.curves["Ca43"]
        assert (300, 4. if log else 10000.) in plan.curves["Ca43"]
        ElementTree.fromstring(SvgRenderer().render(plan, chart))
    assert len(preview.curves["Ca43"]) < 1000
    assert len(export.curves["Sr88"]) == len(x)
    assert export.ylim == preview.ylim

assert prepare_curves([0, 1, 1, 3], {"A": [1, 2, 3, 4]}, 100, 100, False, full=True)[1]["A"][1][2] == (1, 3)
frame, data = prepare_curves(range(100001), {"A": [2.] * 100001}, 200, 300, False, full=True)
assert len(data["A"][1]) == 100001
print("Core frame, full resolution, gaps, SVG, navigation OK")

if "qt" in sys.argv:
    from laicp import qt_plugin as q
    ep = q.entry_point(q.bundled_pin())
    app = ep.application()
    Plot = importlib.import_module(ep.__package__.rsplit(".", 1)[0]+".ui.plot").Plot
    w = Plot()
    w.resize(880, 480)
    for mode in ({}, {"separate": True}, {"heatmap": True}, {"log": True}):
        w.set_data(x, rows, colors, "Time", "Counts", **mode)
        w.show()
        app.processEvents()
        assert not w.snapshot("Series").isNull()
        assert isinstance(w._core_frame, PlotFrame)
        w.zoom(2)
        assert not w.snapshot("Zoom").isNull()
        w.reset_zoom()
    y[300] = 100000.
    w.snapshot("Edited")
    assert (300, 5.) in w._prepared["Ca43"][1]
    w.close()
    print("Qt OK")

if "tk" in sys.argv:
    import tkinter as tk
    from laicp.tk_shell import Desktop
    root = tk.Tk()
    root.withdraw()
    canvas = tk.Canvas(root)
    class Painter:
        def _path(self, key, path, color):
            canvas.create_line(path, fill=color)
    Desktop._curves(Painter(), export, 10)
    assert len(canvas.find_all()) >= 3
    root.destroy()
    print("Tk OK")

from laicp.figure import figure
from laicp.element_patterns import Line, Spec
from laicp.pattern_figure import draw

ElementTree.fromstring(figure([dict(x=[0, 1, 2, 3], series={"Ca43": [1., 2., None, 4.]})]))
channels = ("Ca43", "Sr88", "La139")
spec = Spec((Line(0, "Sample", "#008855", 0),), channels, "net", "", None,
            "CPS", True, True, "none", "Elements", "en")
pattern = draw(spec, channels, [[3., None, 1.]], "", False)
ElementTree.fromstring(pattern.svg())
print("Publication plots OK")
