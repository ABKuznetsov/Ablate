"""Direct data and indexed ACF exports must agree, including exact raw sample types."""
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name)
from laicp.session import Session
from laicp.file_io import write_file
from laicp import origin_export

original = Session.demo()
path = Path(tmp.name) / "export.acf"
original.save_project(path, write_file)
indexed = Session()
indexed.load_path(path)
columns = indexed.history.columns
assert columns is not None
i, channel = 1, "Sr88"
raw = dict(channels=[channel], modes=["raw"], label="demo", unit="ppm")
spec = dict(panels=["raw"], channels=[channel], colors={channel:"#0072b2"}, title="demo",
            lang="en", width=120, log=False, unit="ppm")
with patch.object(columns, "payload", side_effect=AssertionError("full acquisition read")):
    def compare(op, **params):
        expected = original.analysis.batch(op, i, channel, 0, **params)[0]
        actual = indexed.analysis.batch(op, i, channel, 0, **params)[0]
        assert actual == expected, op
        print(op, len(actual))

    before = columns.reads
    compare("origin_sheets", **raw)
    assert columns.reads - before == 2
    compare("origin_sheets", **dict(raw, all_measurements=True, modes=list(origin_export.MODES)))
    compare("figure", figure=spec)
    for op in ("profile_csv", "fft_csv", "csv", "drift_csv", "pairs_csv"):
        compare(op)

# A bad block must not be silently treated as a missing worksheet on bulk export.
from laicp.project_store import database
key = indexed.analysis.trace(i)["channels"][channel].parts[0][0]
with database(path, update=True) as db:
    db.execute("UPDATE blocks SET payload=zeroblob(length(payload)) WHERE digest=?", (bytes.fromhex(key),))
broken = Session()
broken.load_path(path)
try:
    broken.analysis.batch("origin_sheets", i, channel, 0, **raw, all_measurements=True)
except ValueError as exc:
    assert "блок" in str(exc), exc
else:
    raise AssertionError("Corrupt block turned into a skipped worksheet")
