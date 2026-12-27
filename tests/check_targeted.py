"""Cross-kind calibration, gain controls, detached edits, and Core chart bounds."""
import os
import sys
import tempfile
from unittest.mock import patch
from copy import deepcopy

sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name)
from laicp.session import Session
from laicp.display.series import Chart
from laicp import project_actions
from laicp.shell import Shell


def results(session):
    return session.analysis.batch("series_results", 0, None, 0)[0]


def check(session, settings, expected):
    session.edit(settings)
    actual = results(session)
    executed = set(session.analysis.graph.executed)
    fresh = Session.demo()
    fresh.edit(settings)
    assert actual == results(fresh)
    assert executed == expected, executed
    print("Recomputed", sorted(executed))


s = Session.demo()
cfg = s.history.settings
items, cal = cfg["items"], cfg["cal"]
items[4].update(role="reference", internal_ppm=None)
cal["references"] = [dict(index=4, ppm=deepcopy(cal["ppm"]))]
for i, item in enumerate(items):
    if i not in (0, 4):
        item["reference_ids"] = [4 if i == 1 else 0]
s.edit(cfg)
results(s)
cal["references"][0]["ppm"]["Sr88"] += 1
assert s.analysis.cal != cal
check(s, cfg, {1, 4})
cal["material"] = cal["references"][0]["material"] = "RM"
cal["references"][0]["ppm"] = deepcopy(cal["ppm"])
cfg["drift"] = {"spot": "RM"}
s.edit(cfg)
results(s)
items[4]["signal"][1] -= 2
check(s, cfg, set(range(9)))
for i in (2, 3):
    items[i]["reference_ids"] = []
s.edit(cfg)
results(s)
items[4]["signal"][1] -= 1
check(s, cfg, {0, 1, 4, 5, 6, 7, 8})
original = s.history.settings
project_actions.averaging(Shell(s), 1, 5)
assert s.history.settings != original
assert original == cfg

x = list(range(10000))
y = [5.] * len(x)
y[111], y[333], y[5000] = 1000., 0.1, None
for log in (True, False):
    chart = Chart("test", x, {"Ca": y}, {"Ca": "red"}, {}, "", "", log, True)
    plan = chart.plan(100, 200)
    assert plan.ylim == chart.plan(100, 200, full=True).ylim
    assert len(plan.curves["Ca"]) < 500 and None in plan.curves["Ca"]

from laicp.drift import Drift

for include in (True, False):
    s = Session.demo()
    def report(session):
        return session.analysis.batch("drift", 0, None, 0, include_results=include)[0]
    report(s)
    cfg = s.history.settings
    cfg["items"][2]["signal"][1] -= 2
    s.edit(cfg)
    seen = []
    original_records = Drift._records
    def track(self, i, item):
        seen.append(i)
        yield from original_records(self, i, item)
    with patch.object(Drift, "_records", track):
        updated = report(s)
    assert seen == [2], seen
    fresh = Session.demo()
    fresh.edit(cfg)
    assert updated == report(fresh)
    print("Drift rows", seen)

s = Session.demo()
shell = Shell(s)
original = s.history.settings
signal = [200, 812]
shell.intervals(2, [20, 140], signal)
signal[-1] = 500
assert s.analysis.items[2]["signal"] == [200, 812]
assert s.history.settings == s.analysis.settings
assert original["items"][2]["signal"] == [200, 820]
