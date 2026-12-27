"""One receipt per revision, editing isolation and collection of retired graphs."""
import gc
import os
from pathlib import Path
import sys
import tempfile
import weakref
from unittest.mock import patch

sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name)
from laicp.session import Session
from laicp.shell import Shell
from laicp.file_io import write_file
from laicp.project_results import ResultCache


def batch(s):
    return s.analysis.batch("series_results", 0, None, 0)


def exercise(s):
    graph = weakref.ref(s.analysis.graph)
    old = s.analysis
    first = batch(s)
    with patch("laicp.adapter.execute", side_effect=AssertionError("Unexpected replay")):
        assert batch(s) == first
    assert not old.graph.executed
    Shell(s).intervals(2, [20, 140], [200, 812])
    assert old.items[2]["signal"] == [200, 820]
    assert old._series_receipt is None
    changed = batch(s)
    assert changed[0] != first[0]
    assert s.analysis.graph.executed == (2,)
    s.undo()
    assert batch(s)[0] == first[0]
    s.redo()
    assert batch(s)[0] == changed[0]
    return graph


def check(indexed):
    s = Session.demo()
    if indexed:
        path = Path(tmp.name) / "test.acf"
        s.save_project(path, write_file)
        s = Session()
        s.load_path(path)
    graph = exercise(s)
    del s
    gc.collect()
    assert graph() is None, "Retired graph still held"


check(False)
check(True)
cache = ResultCache("test", None)
cache.remember("row", b"{}", encoded_row=True)
trusted = set()
cache.load(["row"], trusted=trusted)
assert trusted == {"row"}
cache.remember("row", b"invalid")
trusted.clear()
cache.load(["row"], trusted=trusted)
assert not trusted
print("Receipt reuse, undo, redo, row trust, graph release OK")
