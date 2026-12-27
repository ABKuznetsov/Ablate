"""One channel of one trace. Each cold read starts with a new ACF block cache."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile
from time import perf_counter

sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name)
from laicp.session import Session
from laicp.file_io import write_file
from laicp import origin_export

s = Session.demo()
path = Path(tmp.name) / "data.acf"
s.save_project(path, write_file)
i = 1
channel = next(iter(s.analysis.trace(i)["channels"]))
params = dict(channels=[channel], modes=["raw"], unit="ppm", label="test", all_measurements=False)
expected = s.analysis.batch("origin_sheets", i, None, 0, **params)[0]
for _ in range(3):
    s = Session()
    s.load_path(path)
    columns = s.history.columns
    start = columns.reads
    worker = s.analysis.fork(s.analysis.settings)
    t = perf_counter()
    actual, _ = origin_export.exports.submit(worker.batch, "origin_sheets", i, None, 0, **params).result(timeout=60)
    elapsed = perf_counter() - t
    assert actual == expected
    print(json.dumps(dict(ms=round(1000*elapsed, 2), reads=columns.reads-start,
                          digest=sha256(actual).hexdigest())))
