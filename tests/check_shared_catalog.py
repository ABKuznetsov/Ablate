"""Both GeoReM views use the same search, cache verification and local import."""
from pathlib import Path
import os
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name, QT_QPA_PLATFORM="offscreen")
from laicp import georem_cache as geo, georem_online
from laicp.georem_preferred import _ORIGIN

cache = geo.GeoCache(Path(tmp.name))
kind = "preferred"
names = {str(i): f"NIST SRM {i}" for i in range(600, 733)}
docs = [dict(name=name, origin=_ORIGIN + k, values={"Ca": 123.}, source="local test")
        for k, name in names.items()]
cache.save_catalog(kind, names)
cache.save_previews(kind, names, docs, [])
cached = cache.available(kind)
saved = {"600": [docs[0]]}
_, rows = geo.catalog_rows(names, saved)
filtered, active = geo.matches(rows, "NIST-612", True, cached, saved, "")
assert len(filtered) == 1 and active == 0 and filtered[0][0] == "612"
assert geo.matches(rows, "", True, set(), saved, "612")[0] == rows[:1]
assert geo.coverage(docs[0], ["Ca44", "Sr88"]) == "1/2"

queries = []
connect = sqlite3.connect
def trace(*a, **kw):
    db = connect(*a, **kw)
    db.set_trace_callback(lambda sql: queries.append(sql) if sql.startswith("SELECT") else None)
    return db

with patch.object(sqlite3, "connect", side_effect=trace) as connections:
    result = cache.pending_records(kind, names, cached, saved)
    assert connections.call_count == 1 and len(queries) == 3
assert [r["name"] for r in result] == list(names.values())[1:]
with patch.object(georem_online, "fetch_catalog", return_value=names):
    assert georem_online.start(kind).get(timeout=3) == (names, "")
with patch.object(georem_online, "fetch_records", side_effect=OSError("test")):
    assert georem_online.start(kind, names).get(timeout=3) == (None, "test")

if len(sys.argv) > 1:
    lib = SimpleNamespace(georem_dir=Path(tmp.name), georem_library=lambda: None)
    if sys.argv[1] == "qt":
        import importlib
        from laicp import qt_plugin as q
        ep = q.entry_point(q.bundled_pin())
        app = ep.application()
        from PySide6.QtWidgets import QWidget
        owner = QWidget()
        owner.lib, owner.entries, owner.channels = lib, [], ["Ca44"]
        dialog = importlib.import_module(ep.__package__.rsplit(".",1)[0]+".ui.georem_dialog").GeoDialog(owner, False)
        dialog.show()
        dialog.query.setText("nist612")
        app.processEvents()
        assert dialog._selected_key == "612" and len(dialog.docs) == 1
        dialog.reject()
    else:
        import tkinter as tk
        from laicp.tk_georem import GeoDialog
        owner = tk.Tk()
        owner.d = SimpleNamespace(root=owner, text=lambda ru,en: ru, session=SimpleNamespace(raw={}))
        owner.store, owner.entries = lib, []
        dialog = GeoDialog(owner)
        dialog.query.set("nist612")
        owner.update()
        assert dialog.key == "612" and len(dialog.docs) == 1
        dialog.destroy()
        owner.destroy()

with sqlite3.connect(cache.path) as db:
    db.execute("UPDATE cache SET payload=(SELECT payload FROM cache WHERE sample='610') WHERE sample='612'")
try:
    cache.pending_records(kind, names, cached, saved)
except ValueError:
    pass
else:
    raise AssertionError("Mismatched cached record accepted")
print("GeoReM search, offline cache, 132 records in three queries OK")
