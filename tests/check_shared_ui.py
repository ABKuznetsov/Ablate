"""Exercise calibration, reports, non-blocking previews and cancellation in real desktops."""
import importlib
import os
import sys
import tempfile
from threading import Event, get_ident
from time import monotonic, sleep
from unittest.mock import patch

sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name, QT_QPA_PLATFORM="offscreen")
from laicp.session import Session
from laicp.shell import ProcessingDraft

s = Session.demo()
initial = s.history.settings
qt = sys.argv[1] == "qt"


def wait(done):
    deadline = monotonic() + 15
    while not done():
        pump()
        sleep(.005)
        assert monotonic() < deadline, ("Preview timeout", panel.view, panel.note.text()) if qt else "Preview timeout"


if qt:
    from laicp import qt_plugin as q
    ep = q.entry_point(q.bundled_pin())
    app = ep.application()
    pump = app.processEvents
    ui = ep.__package__.rsplit(".", 1)[0] + ".ui."
    window = importlib.import_module(ui+"window").Workbench()
    window.session = window.contract.use_project(s)
    window.shell = window.contract.shell
    window.changed_series()
    window.index = 1
    window.refresh()
    editor = importlib.import_module(ui+"controls").Calibration(s, 1, window)
    assert editor.calibration() == initial["cal"]
    editor.apply()
    assert editor.result()
    panel = window.results_panel
    window.show_results()
    panel.set_view("ppm")
    panel.refresh()
    wait(lambda: panel.report is not None)
    assert len(panel.report["ids"]) == 9
    proxy = panel.grid.model()
    proxy.search(">3", 0)
    assert proxy.rowCount() == 6
    proxy.search("", -1)
    assert proxy.rowCount() == 9
    panel.set_view("summary")
    wait(lambda: panel.report is not None)
    assert len(panel.report["ids"]) == 40
    workspace = importlib.import_module(ui+"inspection_ui").InspectionWorkspace(window, "calculation", 1, "Sr88")
    workspace.calculate()
    wait(lambda: workspace.report is not None)
    assert workspace.audit and workspace.report["rows"]
    workspace.reject()
    qa = importlib.import_module(ui+"qa_dialog").QualityDashboard(window)
    qa._calculate()
    wait(lambda: qa.report is not None)
    assert "groups" in qa.report
    qa.reject()
    analytics = importlib.import_module(ui+"analytics_dialog").AnalyticsDialog(window)
    analytics.compute()
    wait(lambda: analytics.report is not None)
    assert analytics.report["sheets"]
    analytics.reject()
    comparison = importlib.import_module(ui+"compare_dialog").CompareDialog(window, [1,2])
    card = comparison.cards[0]
    card.load()
    wait(lambda: card.report is not None)
    assert card.report["series"]
    comparison.reject()
    background = importlib.import_module(ui+"inspection_dialog").BackgroundComparison(window)
    wait(lambda: background.grid.rowCount() > 0)
    background.reject()
    processor = window.processor
    processor.sync()
    preview = processor.changed
    ready = lambda: processor.rows is not None
else:
    import tkinter as tk
    from laicp.shell_plugins import _BUILTIN
    from laicp.tk_shell import Desktop
    from laicp.tk_calibration import _Draft
    from laicp.tk_processing import _Processing
    root = tk.Tk()
    root.withdraw()
    pump = root.update
    window = Desktop(root, _BUILTIN, lambda: None, "ru")
    window.session = window.contract.use_project(s)
    window.rebuild()
    window.index = 1
    window.refresh()
    editor = _Draft(window, prefill=True)
    assert editor.result() == (initial, set())
    from laicp import series_results, tk_results
    reads = []
    read = series_results.read_sheet
    def tracked(*args):
        reads.append(get_ident())
        return read(*args)
    with patch.object(series_results, "read_sheet", tracked):
        table = tk_results.report(window, "series")
        wait(lambda: table.report is not None)
        assert table.report["view"] == "ppm" and get_ident() not in reads
        assert len(table.report["ids"]) == 9
        table.views.select(0)
        wait(lambda: table.report is not None and table.report["view"] == "net")
        table.destroy()
    processor = window.inspector
    processor.book.select(processor.page_ids.index("processing"))
    pump()
    preview = processor.compute
    ready = lambda: bool(processor.rows[1])

assert s.history.settings == initial
started, release = Event(), Event()
threads = []
original = ProcessingDraft.compute
def slow(draft):
    threads.append(get_ident())
    started.set()
    release.wait(2)
    return original(draft)

with patch.object(ProcessingDraft, "compute", slow):
    preview()
    wait(started.is_set)
    assert get_ident() not in threads, "A preview blocked the UI thread"
    for i in range(10):
        preview()
    release.set()
    wait(ready)
    assert len(threads) <= 2, threads
assert s.history.settings == initial
if not qt:
    dialog = _Processing(window)
    dialog.compute("all")
    wait(lambda: "Предпросмотр" in dialog.note.get())
    dialog.compute("bg", True)
    dialog.destroy()
    pump()
    assert s.history.settings == initial
    root.destroy()
else:
    window.processor.stop()
    window.results_dialog.hide()
    window.deleteLater()
    from PySide6.QtCore import QCoreApplication, QEvent, QTimer
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    pump()
    QTimer.singleShot(0, app.quit)
    app.exec()
    app.shutdown()
print(sys.argv[1], "calibration, results, coalesced processing OK")
