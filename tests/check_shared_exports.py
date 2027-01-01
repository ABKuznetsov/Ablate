"""Verify actual Origin ZIP, shared element plot exports and Core file writes."""
import importlib
import os
from pathlib import Path
import sys
import tempfile
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile
from io import BytesIO

sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
root = Path(tmp.name)
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name, QT_QPA_PLATFORM="offscreen")
from laicp import origin_export as origin
from laicp.session import Session
from laicp.file_io import export_stem
from laicp.typography import FONT, font_files, REPORT_FONTS
from scientific_core.persistence import storage

s = Session.demo()
FONT_FILES = font_files()
assert all(path.is_file() for path in FONT_FILES)
assert FONT_FILES[0].with_name("LICENSE_DEJAVU").is_file()
assert tuple(REPORT_FONTS)==("Carlito", "Liberation Serif") and FONT=="Carlito"
assert all(FONT_FILES[0].with_name("OFL-"+name.replace(" ", "")+".txt").is_file() for name in REPORT_FONTS)
a = s.analysis
assert export_stem("A/B:C?", True) == "DEMO-A-B-C-"
fake = SimpleNamespace(items=[dict(kind="profile", speed=100, unmarked=True),
                              dict(kind="spot", role="blank"), dict(kind="profile", speed=1)],
                       references={1: {}}, internals=["Ca43"])
assert origin.enabled_modes(fake, 0, False) == {"raw", "series", "results"}
assert origin.enabled_modes(fake, 0, True) == set(origin.MODES)
assert "ppm" not in origin.enabled_modes(a, 0, False)
data = origin.prepare(None, 0, dict(label="Label"), "ascii", [], [["Column"], [12]])
with ZipFile(BytesIO(data)) as archive:
    assert b"12" in archive.read("Data/Results.txt")


def wait(done):
    deadline = monotonic() + 30
    while not done():
        pump()
        sleep(.01)
        assert monotonic() < deadline, "UI export timeout"


dest = root / "project.zip"
if sys.argv[1] == "qt":
    from laicp import qt_plugin as q
    ep = q.entry_point(q.bundled_pin())
    app = ep.application()
    pump = app.processEvents
    ui = ep.__package__.rsplit(".", 1)[0]+".ui."
    window = importlib.import_module(ui+"window").Workbench()
    from PySide6.QtGui import QFont, QFontInfo
    for family in REPORT_FONTS:
        assert QFontInfo(QFont(family)).family() == family
    graphs = window.findChildren(importlib.import_module(ui+"plot")._Graph)
    assert graphs and all(g.fontInfo().family()==FONT for g in graphs)
    window.session = window.contract.use_project(s)
    window.shell = window.contract.shell
    window.changed_series()
    window.index = 1
    window.refresh()
    window.confirm_export = lambda: True
    window.result_label = lambda: "Label"
    from PySide6.QtWidgets import QFileDialog
    dlg = importlib.import_module(ui+"origin_dialog").OriginDialog(window)
    dlg.channels.setCurrentIndex(1)
    for k, box in dlg.modes.items():
        box.setChecked(k == "raw")
    with patch.object(QFileDialog, "getSaveFileName", return_value=(str(dest), "")):
        dlg.choose()
        wait(lambda: dlg.job is None)
    assert dest.exists(), dlg.note.text()
    pbf = root / "Project-v001.pbf"
    dialog = importlib.import_module(ui+"origin_dialog").OriginDialog(window, plotbook=True)
    assert not dialog.open_after.isChecked()
    assert dialog.report_font.currentData()==FONT
    with patch.object(QFileDialog, "getSaveFileName", return_value=(str(pbf), "")):
        dialog.choose()
        wait(lambda: dialog.job is None)
    assert pbf.is_file(), dialog.note.text()
    dialog = importlib.import_module(ui+"origin_dialog").OriginDialog(window, plotbook=True)
    dialog.template.setCurrentIndex(1)
    dialog.report_font.setCurrentIndex(1)
    with patch.object(QFileDialog, "getSaveFileName", return_value=(str(pbf), "")):
        dialog.choose()
        wait(lambda: dialog.job is None)
    pattern = importlib.import_module(ui+"pattern_dialog").PatternDialog(window)
    pattern.show()
else:
    import tkinter as tk
    from tkinter import filedialog, ttk
    from laicp.tk_publish import _Origin, _PlotBook
    from laicp.tk_patterns import PatternDialog
    from laicp.tk_chart import ChartCanvas
    from laicp.typography import register_tk_fonts
    register_tk_fonts()
    window = tk.Tk()
    canvas = ChartCanvas(window)
    if sys.platform in ("darwin", "win32"):
        assert canvas.chart_font.actual("family")==FONT, canvas.chart_font.actual()
        canvas.chart_font.configure(family="Liberation Serif")
        assert canvas.chart_font.actual("family")=="Liberation Serif"
    canvas.destroy()
    pump = window.update
    desktop = SimpleNamespace(root=window, lang="ru", index=1, session=s, text=lambda ru, en: ru,
                              samples=ttk.Treeview(window), channels=ttk.Treeview(window), stage_key="raw",
                              unit=tk.StringVar(value="ppm"), mode=tk.StringVar(value="signal"),
                              status=tk.StringVar(), result_label=lambda: "Label")
    dlg = _Origin(desktop)
    dlg.channel_scope.current(1)
    def fail(exc):
        raise AssertionError(str(exc))
    dlg.error = fail
    with patch.object(filedialog, "asksaveasfilename", return_value=str(dest)):
        dlg.save()
        wait(lambda: not dlg.winfo_exists())
    pbf = root / "Project-v001.pbf"
    dlg = _PlotBook(desktop)
    assert not dlg.open_after.get()
    assert dlg.fonts[dlg.report_font.current()]==FONT
    dlg.error = fail
    with patch.object(filedialog, "asksaveasfilename", return_value=str(pbf)):
        dlg.save()
        wait(lambda: not dlg.winfo_exists())
    from laicp.tk_publish import plotbook
    dlg = plotbook(desktop)
    dlg.template.current(1)
    dlg.report_font.current(1)
    dlg.error = fail
    with patch.object(filedialog, "asksaveasfilename", return_value=str(pbf)):
        dlg.actions.winfo_children()[0].invoke()
        wait(lambda: not dlg.winfo_exists())
    pattern = PatternDialog(desktop)

import sqlite3
from contextlib import closing
with closing(sqlite3.connect(pbf.as_uri()+"?mode=ro", uri=True)) as db:
    import json
    state = json.loads(db.execute("select data from history where id=1").fetchone()[0])
    assert state["ablate"]["edition"] == 1
    assert state["ablate"]["font"]=="Carlito"
    assert state["ablate"]["template"]=="full" and state["compositions"]
    assert state["sheets"][0]["name"]=="Отчёт"
with closing(sqlite3.connect((root/"Project-v002.pbf").as_uri()+"?mode=ro", uri=True)) as db:
    state = json.loads(db.execute("select data from history where id=1").fetchone()[0])
    assert state["ablate"]["edition"] == 2 and state["ablate"]["template"]=="brief"
    assert state["ablate"]["font"]=="Liberation Serif"
    assert "background" not in state["ablate"]["tables"]
print("PlotBook full and brief reports OK")
with ZipFile(dest) as archive:
    files = [name for name in archive.namelist() if name.startswith("Data/")]
    assert len(files) == 1 and len(archive.read(files[0]).splitlines()) == len(a.trace(1)["time"]) + 3
    from hashlib import sha256
    print("Origin table", files[0], sha256(archive.read(files[0])).hexdigest())
wait(lambda: pattern.fig is not None)
first = pattern.fig
assert first.font == FONT and b'font-family="Carlito"' in first.svg()
pattern.queue()
assert pattern.fig is None, "A stale figure is available for export"
pattern.queue()
wait(lambda: pattern.fig is not None and pattern.fig is not first)
with patch.object(storage, "write_atomic", wraps=storage.write_atomic) as atomic:
    for kind in ("csv", "svg"):
        path = root / ("elements." + kind)
        if sys.argv[1] == "qt":
            pattern.write(path, kind)
        else:
            pattern.fig.write(path, kind)
        assert path.read_bytes() == (pattern.fig.csv if kind == "csv" else pattern.fig.svg())
    assert atomic.call_count == 2

if sys.argv[1] == "qt":
    from PySide6.QtGui import QPixmap
    images = importlib.import_module(ui+"image_io")
    images.save_png(root / "test.png", QPixmap(32,32))
    assert (root / "test.png").read_bytes().startswith(b"\x89PNG")
    for kind, prefix in [("png", b"\x89PNG"), ("pdf", b"%PDF")]:
        path = root / ("elements." + kind)
        pattern.write(path, kind)
        assert path.read_bytes().startswith(prefix)
    try:
        with images.image_device(dest) as file:
            file.write(b"incomplete")
            raise ValueError("cancel")
    except ValueError:
        pass
    with ZipFile(dest) as archive:
        assert archive.testzip() is None
    pattern.reject()
else:
    pattern.destroy()
    window.destroy()
print(sys.argv[1], "shared exports OK")
