"""Exercise the actual Qt tree, filtering, grouping and multi-selection."""
import importlib
import os
import sys
import tempfile
sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name, QT_QPA_PLATFORM="offscreen")
from laicp import qt_plugin as q, groups
from laicp.session import Session
ep = q.entry_point(q.bundled_pin())
qt = ep.application()
w = importlib.import_module(ep.__package__.rsplit(".", 1)[0]+".ui.window").Workbench()
w.show()
w.session = w.contract.use_project(Session.demo())
w.shell = w.contract.shell
w.changed_series()
for mode in groups.GROUPS:
    w.grouping.setCurrentIndex(w.grouping.findData(mode))
    for query in ("", "AP-02", "zzzzzz", ""):
        w.search.setText(query)
        w.filter()
        for i in [1, 2, 4, 0]:
            w.index = i
            w.refresh()
            qt.processEvents()
            expected = groups.targets(w.a, i, w._marks, w.selected_indices(), w.group_indices())
            assert w.processor.targets == expected, (mode, query, i)
            box = w.processor.destination
            assert box.count() == len(groups.SCOPES)
            for pos, name in enumerate(groups.SCOPES):
                assert box.itemData(pos) == name
                assert box.model().item(pos).isEnabled() == (i in expected[name])
    w._nodes[1].setSelected(True)
    w._nodes[2].setSelected(True)
    assert w.processor.targets["selected"] == sorted(w.selected_indices())
print("All group modes, filters and multi-selection OK")

assert groups.trace_regions(w.a.items) is None
new_index = w.shell.duplicate_region(1)
w.index = new_index
w.refresh()
assert w.window_list.count() == 2
assert w.window_list.currentData() == new_index
assert w._areas_by_trace[w.item["trace"]] == [1, new_index]
print("Duplicate intervals OK")
