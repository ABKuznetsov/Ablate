"""Both toolkits select the same measurements for spike review."""
import importlib
import os
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name, QT_QPA_PLATFORM="offscreen")
from laicp.application import Application
from laicp.session import Session
from laicp.ui_auto import AutoIntervals

session = Session.demo()
if sys.argv[1] == "qt":
    from laicp import qt_plugin as q
    ep = q.entry_point(q.bundled_pin())
    app = ep.application()
    ui = ep.__package__.rsplit(".", 1)[0]+".ui."
    window = importlib.import_module(ui+"window").Workbench()
    window.session = window.contract.use_project(session)
    window.shell = window.contract.shell
    window.changed_series()
    dialog = importlib.import_module(ui+"auto_dialog").AutoDialog(window, "all", "review")
    assert dialog.run.isEnabled()
    with patch.object(AutoIntervals, "save", return_value=False):
        dialog.submit(True)
    op, scope, indices = dialog.request
    assert (op, scope) == ("review", "all")
    contract, run_job = window.contract, window._run_job
    from PySide6.QtCore import QTimer
    def cancel_job(job):
        from PySide6.QtWidgets import QPushButton
        QTimer.singleShot(10, lambda: app.activeModalWidget().findChild(QPushButton).click())
        return run_job(job)
else:
    import tkinter as tk
    from tkinter import ttk
    from laicp.tk_auto import AutoDialog
    root = tk.Tk()
    contract = Application()
    contract.use_project(session)
    received = []
    desktop = SimpleNamespace(root=root, contract=contract, index=0, samples=ttk.Treeview(root),
                              text=lambda ru, en: ru, review_spikes=received.append)
    dialog = AutoDialog(desktop, "all", "review")
    assert not dialog.run.instate(["disabled"])
    with patch.object(AutoIntervals, "save", return_value=False):
        dialog.submit(True)
    indices, = received
    from laicp.tk_shell import Desktop
    run_job = lambda job: Desktop._run_job(desktop, job)
    def cancel_job(job):
        root.after(10, lambda: root.grab_current().destroy())
        return run_job(job)
assert indices == tuple(range(len(session.analysis.items)))
print(sys.argv[1], "review", indices)
contract.dispatch("set_interval_policy", protect=False, limit_spots=False)
before = session.history.settings
from threading import Event
gate = Event()
def slow(chunk, **opts):
    gate.wait(5)
    return [None] * len(chunk)
with patch("laicp.session.automatic_many", slow):
    try:
        cancelled = contract.auto_intervals(indices, run_job=cancel_job)
    finally:
        gate.set()
assert cancelled is None, cancelled
assert session.history.settings == before
result = contract.auto_intervals(indices, run_job=run_job)
assert result["applied"]
session.undo()
assert session.history.settings == before
if sys.argv[1] == "tk":
    root.destroy()
print("Batch dialog, cancellation and undo OK")
