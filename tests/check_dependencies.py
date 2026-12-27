"""Check byte-compatible row keys and count actual hashes after one edit."""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name)
from laicp import incremental as inc
from laicp.session import Session

cfg = Session.demo().history.settings
cfg["items"] = [cfg["items"][0]] + [dict(cfg["items"][1], name=str(i)) for i in range(9999)]
a = inc.Analysis(None, cfg)
cache = []
start = perf_counter()
keys = list(inc.dependencies(a, (), cache))
cold = perf_counter() - start
assert len(cache) == len(keys)
# Original per-row format used by persisted ACF results.
common = {k: v for k, v in cfg.items() if k != "items"}
common["cal"] = {k: v for k, v in a.cal.items() if k != "ppm"}
base = inc._digest(common)
refs = {i: inc._digest([a.items[i], ppm, None]) for i, ppm in a.references.items()}
def original():
    for i, item in enumerate(a.items):
        ids = [] if i in refs else inc.calibration.assigned(a, i)
        yield inc._digest([base, item, None, refs.get(i), [(j, refs[j]) for j in sorted(ids)]])

start = perf_counter()
assert keys == list(original())
baseline = perf_counter() - start
a.items[440]["name"] = "Edited"
updated = []
start = perf_counter()
new = list(inc.dependencies(a, cache, updated))
warm = perf_counter() - start
with patch.object(inc, "sha256", wraps=inc.sha256) as hashes:
    assert new == list(inc.dependencies(a, cache))
    assert hashes.call_count == len(a.references) + 2, hashes.call_count
assert new == list(inc.dependencies(a))
assert [i for i, pair in enumerate(zip(keys, new)) if pair[0] != pair[1]] == [440]
print("10k keys, original, cold and one edit (ms)", round(1000*baseline, 1), round(1000*cold, 1), round(1000*warm, 1))
