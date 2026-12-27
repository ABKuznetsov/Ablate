"""One undo step, bounded Core payloads, stale results and cooperative cancellation."""
from pathlib import Path
from unittest.mock import patch
from threading import get_ident
from types import SimpleNamespace
import os
import tempfile
import sys
sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name)
from laicp.application import Application
from laicp import ui_auto
from laicp.session import Session, _interval_reports
from laicp.file_io import write_file
from concurrent.futures import CancelledError

main = get_ident()
def wait(job):
    result = job.future.result(timeout=90)
    assert job.completed == job.total
    return result

def ask(rows):
    assert get_ident() == main
    return "keep", False

a = Application()
s = Session.demo()
path = Path(tmp.name) / "demo.acf"
s.save_project(path, write_file)
s = Session()
s.load_path(path)
a.use_project(s)
before = s.history.settings
ids = list(range(len(s.analysis.items)))
assert a.auto_intervals(ids, ask_spikes=ask, run_job=lambda job: None) is None
assert s.history.settings == before
expected = Session.demo()
expected.auto_many(ids, ask_spikes=ask)
result = a.auto_intervals(ids, ask_spikes=ask, run_job=wait)
assert s.history.settings == expected.history.settings
assert result["applied"], result
s.undo()
assert s.history.settings == before
a.auto_intervals(ids, ask_spikes=ask, review=True, run_job=wait)

events = []
owner = SimpleNamespace(contract=a, ask_spikes=ask, _run_job=lambda job: None,
                        refresh=lambda: events.append("refresh"), error=events.append)
def run_ui(review=False):
    ui_auto.run_batch(owner, ids, review=review, notify=events.append, text=lambda ru, en: en)

run_ui()
assert not events and s.history.settings == before
owner._run_job = wait
run_ui()
assert events[0] == "refresh" and "Suggested intervals" in events[1] and "Undo" in events[1], events
assert s.history.settings == expected.history.settings
s.undo()
events.clear()
run_ui(review=True)
assert len(events) == 1 and "Suspect ranges" in events[0] and "Undo" not in events[0], events
assert s.history.settings == before

def conflict(job):
    reports = wait(job)
    a.use_project(Session.demo())
    return reports

try:
    a.auto_intervals(ids, run_job=conflict)
except ValueError as exc:
    assert "version_conflict" in str(getattr(exc, "code", ""))
else:
    raise AssertionError("obsolete result accepted")
assert s.history.settings == before
trace = s.raw["traces"][1]
traces = [trace] * 67
seen = []
def fake(chunk, **opts):
    seen.append((len(chunk), opts["limit_spots"]))
    return [None] * len(chunk)

def stop_at_boundary(total, work):
    progress = []
    def check():
        if progress:
            raise CancelledError()
    return work(progress=progress.append, checkpoint=check)

with patch("laicp.session.automatic_many", fake):
    try:
        _interval_reports(s.history.columns, traces, {1}, [], "normal", batch=stop_at_boundary)
    except CancelledError:
        assert len(seen) == 1
    else:
        raise AssertionError("cancelled work continued")
    seen.clear()
    _interval_reports(s.history.columns, traces, {1, 32, 66}, [], "normal")
    assert len(seen) >= 3 and sum(n for n, _ in seen) == len(traces)
    restored = []
    offset = 0
    for n, limits in seen:
        restored.extend(offset + j for j in limits)
        offset += n
    assert restored == [1, 32, 66]
print("ACF, undo, cancellation, stale results, split", seen)

# Compare real SDK results with a single unsplit request on the same ACF.
from laicp.adapter import automatic_many, inspect_intervals
from laicp.project_io import BatchJob
limits = {1, 32, 66}
item = s.analysis.items[1]
records = [(trace, [item["bg"], item["signal"]])] * 33
with s.history.columns.reader():
    expected = automatic_many(traces, limit_spots=sorted(limits), inspect_spikes=True)
    expected_hits = inspect_intervals(records, "normal")
def background(total, work):
    job = BatchJob(total, work)
    try:
        return wait(job)
    finally:
        job.close()
assert _interval_reports(s.history.columns, traces, limits, records, "normal",
                         inspect=True, batch=background) == (expected, expected_hits)
print("Core batch reports identical to unsplit computation")
