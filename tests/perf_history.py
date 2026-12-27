"""Measure resident revision payloads, portable save and undo on a synthetic series."""
import os, sys, json, time, tempfile, hashlib
from pathlib import Path
sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name)
from laicp.history import History, _settings_ref
from laicp.session import Session
settings = Session.demo().history.settings
settings["items"] = [dict(settings["items"][1], name=f"Sample {i}", trace=i) for i in range(10000)]
if "--local" in sys.argv:
    for item in settings["items"]:
        item["signal"] = item["signal"].copy()
if "--full" in sys.argv:
    import zlib
    from laicp import history
    history._pack = lambda previous, current, depth: zlib.compress(current, 1)
h = History({}, settings)
def timed(f):
    t = time.perf_counter()
    f()
    return round(1000*(time.perf_counter()-t), 2)
def edit():
    for i in range(20):
        settings["items"][i]["signal"][1] -= 1
        h.commit(settings)
elapsed = timed(edit)
size = sum(len(h._app.store.revisions.get(_settings_ref(i)).snapshot.payload) for i in h.processing_points())
undo = timed(lambda: [(h.undo(), h.settings) for _ in range(5)])
save = timed(lambda: globals().update(data=h.with_raw({"test": True})))
print(json.dumps(dict(edit_ms=elapsed, bytes=size, undo_ms=undo, save_ms=save, digest=hashlib.sha256(data).hexdigest())))
