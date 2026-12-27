"""Measure time from interpreter entry to the first painted empty Qt window."""
import time
start = time.perf_counter()
import os, sys, tempfile, importlib, json
from pathlib import Path
sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name, QT_QPA_PLATFORM="offscreen")
from laicp import qt_plugin as q
ep = q.entry_point(q.bundled_pin())
ui = ep.__package__.rsplit(".", 1)[0]+".ui"
W = importlib.import_module(ui+".window").Workbench
qt = ep.application()
ready = time.perf_counter()
w = W()
w.show()
qt.processEvents()
print(json.dumps(dict(import_ms=round((ready-start)*1000,1), first_ms=round((time.perf_counter()-start)*1000,1),
                      modules=len(sys.modules), ui=sorted(m[len(ui)+1:] for m in sys.modules if m.startswith(ui+".")))))
