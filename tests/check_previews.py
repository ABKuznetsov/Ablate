"""Exercise Qt previews and superseded Core requests."""
import importlib
import os
import sys
import tempfile
sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name, QT_QPA_PLATFORM="offscreen")
from laicp import qt_plugin as q
from laicp.session import Session
ep = q.entry_point(q.bundled_pin())
qt = ep.application()
w = importlib.import_module(ep.__package__.rsplit(".", 1)[0]+".ui.window").Workbench()
w.show()
w.session = w.contract.use_project(Session.demo())
w.shell = w.contract.shell
w.changed_series()
import time
from threading import Event
ui = ep.__package__.rsplit(".", 1)[0]+".ui."
ref = importlib.import_module(ui+"refine_dialog")
bg = importlib.import_module(ui+"local_background_dialog")


def wait(condition):
    end = time.monotonic() + 15
    while not condition():
        qt.processEvents()
        time.sleep(.005)
        assert time.monotonic() < end, "Preview timeout"


w.index = 1
w.refresh()
dialog = ref.RefineDialog(w, [1, 2])
queue = dialog.queue
started, release = Event(), Event()
seen = []
def slow():
    started.set()
    release.wait(5)
    return 0


queue.request(seen.append, slow)
wait(started.is_set)
for i in range(1, 30):
    queue.request(seen.append, int, i)
release.set()
wait(lambda: queue.worker is None)
assert [r.value for r in seen] == [29], seen
queue.request(seen.append, int, 31)
queue.cancel()
wait(lambda: queue.worker is None)
assert len(seen) == 1
dialog.compute()
wait(lambda: queue.worker is None)
assert dialog.preview is not None, dialog.note.text()
dialog.reject()
dialog = ref.FilterDialog(w, [1, 2])
for rule in dialog.conditions:
    rule[2].setText("1")
dialog.compute()
wait(lambda: dialog.queue.worker is None)
assert dialog.preview is not None, dialog.note.text()
dialog.reject()
dialog = bg.LocalBackgroundDialog(w)
bg.select_rows(dialog.grid, [0])
dialog.changed()
wait(lambda: not dialog.delay.isActive() and not dialog.queue.timer.isActive())
assert dialog.draft is not None and dialog.grid.item(0, 2).text(), dialog.note.text()
dialog.reject()
print("Latest request, cancellation, refinement and local background OK")
