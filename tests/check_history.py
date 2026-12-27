"""Portable checkpoints, sparse replay and incremental saves across large edits."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

with tempfile.TemporaryDirectory() as tmp:
    os.environ["ABLATE_SCI_ROOT"] = os.environ["ABLATE_LOCAL_DATA_DIR"] = tmp
    from laicp.history import History
    from laicp.session import Session
    from laicp.file_io import write_file

    for size in (1, 100000):
        initial = {"value": 0, "text": "a" * size}
        h = History({}, initial)
        h.commit(dict(initial, value=1))
        h.commit(h.settings)
        assert h.revision == "2"
        h.commit(dict(initial, value=2))
        h.undo()
        h.commit(dict(initial, value=3))
        h.undo()
        assert h.can_redo and h.settings["value"] == 1
        data = h.dump()
        restored = History.load(data)
        replay = History({}, initial)
        for event in h.changes_since(1):
            replay.replay(*event)
        for copy in (restored, replay):
            assert copy.dump() == data
            copy.settings_at(3).clear()
            assert copy.settings_at(3)["value"] == 2
            copy.redo()
            assert copy.settings["value"] == 3
        try:
            History.load(data[:-10])
        except ValueError:
            pass
        else:
            raise AssertionError("Truncated checkpoint accepted")

    path = Path(tmp) / "history.acf"
    s = Session.demo()
    settings = s.analysis.settings
    items = list(settings["items"])
    items.extend(dict(items[1], name=f"Sample {i}") for i in range(500))
    s.edit(dict(settings, items=items))
    s.save_project(path, write_file)
    s = Session()
    s.load_path(path)
    settings = s.history.settings
    settings["items"][-1]["name"] = "Updated"
    s.edit(settings)
    s.save_project(path, write_file)
    restored = Session()
    restored.load_path(path)
    assert restored.history.settings == s.history.settings
    restored.history.undo()
    assert restored.history.settings["items"][-1]["name"] == "Sample 499"

    # Variable-length UTF-8 edits on either side of the eighth-edit checkpoint.
    from laicp.history import _settings_ref
    original = {"left": "а" * 40000, "name": "", "right": "b" * 70000}
    h = History({}, original)
    for i in range(1, 21):
        expected = dict(original, name="я" * i)
        h.commit(expected)
        stored = h._app.store.revisions.get(_settings_ref(i + 1)).snapshot.payload
        assert stored.startswith(b"D") == (i % 8 != 0)
        assert h.settings == expected
    for _ in range(6):
        h.undo()
    h.commit(dict(original, name="branch"))
    replay = History({}, original)
    for event in h.changes_since(1):
        replay.replay(*event)
    assert replay.dump() == h.dump() == History.load(h.dump()).dump()
