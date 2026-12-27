"""Measure the additional Python allocation peak of the same interval edit."""
import gc
import os
import sys
import tempfile
import tracemalloc
from time import perf_counter

sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name)
from laicp.session import Session
from laicp.shell import Shell

s = Session.demo()
cfg = s.history.settings
items = cfg["items"]
items.extend(dict(items[1], name=f"Sample {i}") for i in range(len(items), 10000))
s.edit(cfg)
del cfg, items
shell = Shell(s)
for method in ("copy", "owned"):
    gc.collect()
    tracemalloc.start()
    start = perf_counter()
    if method == "copy":
        draft = s.history.settings
        draft["items"][2]["signal"] = [200, 812]
        s.edit(draft)
        del draft
    else:
        shell.intervals(2, [20, 140], [200, 812])
    print(method, round(perf_counter()-start, 3), round(tracemalloc.get_traced_memory()[1]/2**20, 2))
    tracemalloc.stop()
    assert s.analysis.items[2]["signal"] == [200, 812]
    s.undo()
    assert s.analysis.items[2]["signal"] == [200, 820]
