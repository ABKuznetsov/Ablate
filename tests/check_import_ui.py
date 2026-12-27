"""Run each desktop separately with the Sci interpreter."""
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, os.getcwd())

with tempfile.TemporaryDirectory() as tmp:
    os.environ.update(ABLATE_SCI_ROOT=tmp, ABLATE_LOCAL_DATA_DIR=tmp, QT_QPA_PLATFORM="offscreen")
    from laicp.application import Application
    from laicp.project_io import project_input
    path = Path(tmp) / "one.csv"
    path.write_text("Time [Sec],Ca43,Sr88\n" + "".join(f"{i},{i+1},{i+2}\n" for i in range(48)))
    request = project_input([path] * 501)
    if sys.argv[1] == "qt":
        import importlib
        from laicp import qt_plugin as q
        ep = q.entry_point(q.bundled_pin())
        app = ep.application()
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QPushButton
        window = importlib.import_module(ep.__package__.rsplit('.', 1)[0]+'.ui.window').Workbench()
        QTimer.singleShot(10, lambda: app.activeModalWidget().findChild(QPushButton).click())
        assert window._import_tables(request, {}) is None
        result = window._import_tables(request, {})
    else:
        import tkinter as tk
        from tkinter import ttk
        from laicp.tk_shell import Desktop
        root = tk.Tk()
        root.withdraw()
        window = SimpleNamespace(root=root, contract=Application(), text=lambda ru,en: ru)
        def cancel():
            for child in root.winfo_children():
                for button in child.winfo_children():
                    if isinstance(button, ttk.Button):
                        button.invoke()
        root.after(10, cancel)
        assert Desktop._import_tables(window, request, {}) is None
        result = Desktop._import_tables(window, request, {})
        root.destroy()
    assert len(result.analysis.items) == 501
    print(sys.argv[1], "cancel and load OK")
