"""Exercise tree reconciliation and explicit protocol confirmation with a temporary profile."""
import importlib
import os
import sys
import tempfile
from time import monotonic, sleep
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name, QT_QPA_PLATFORM="offscreen")
from laicp.session import Session
from laicp import groups, update_sources


def offline(sources, queue, active):
    for key in sources:
        release = SimpleNamespace(version="1.0.0") if key == "core" else None
        queue.put((key, release, "Release notes", True))


def wait(pump, done):
    deadline = monotonic() + 15
    while not done():
        pump()
        sleep(.005)
        assert monotonic() < deadline

s = Session.demo()
initial = s.history.settings
if sys.argv[1] == "qt":
    from laicp import qt_plugin as q
    ep = q.entry_point(q.bundled_pin())
    app = ep.application()
    ui = ep.__package__.rsplit(".", 1)[0] + ".ui."
    w = importlib.import_module(ui+"window").Workbench()
    w.session = w.contract.use_project(s)
    w.shell = w.contract.shell
    w.changed_series()
    w.index = 1
    w.refresh()
    w.grouping.setCurrentIndex(w.grouping.findData("kind"))
    w._nodes[2].setSelected(True)
    old = dict(w._nodes)
    for query, n in [("AP-02",1), ("zzzzz",0), ("",9)]:
        w.search.setText(query)
        w.filter()
        assert sum(not node.isHidden() for node in w._nodes.values()) == n
    assert {1, 2} <= set(w.selected_indices())
    editor = importlib.import_module(ui+"protocol_dialog").ProtocolDialog(w, [1])
    editor.background.setCurrentIndex(editor.background.findData("median"))
    editor.start()
    wait(app.processEvents, lambda: editor.job is None)
    assert editor.result and editor.result.indices == (1,), editor.note.text()
    assert s.history.settings == initial
    editor.commit()
    assert s.analysis.items[1]["background"] == "median", editor.note.text()
    assert all(w._nodes[i] is node for i, node in old.items())
    assert {1, 2} <= set(w.selected_indices())
    with patch.object(update_sources, "start", offline), patch.object(update_sources, "install") as install:
        w.check_updates()
        notice = w._update_notice
        wait(app.processEvents, lambda: notice.release is not None)
        assert notice.source == "core" and notice.notes.toPlainText() == "Release notes"
        notice.reject()
        install.assert_not_called()
    w.hide()
else:
    import tkinter as tk
    from laicp import tk_layout, tk_protocol
    from laicp.shell_plugins import _BUILTIN
    from laicp.tk_shell import Desktop
    root = tk.Tk()
    root.withdraw()
    w = Desktop(root, _BUILTIN, lambda: None, "ru")
    w.session = w.contract.use_project(s)
    w.rebuild()
    w.index = 1
    w.refresh()
    w.samples.selection_set("1", "2")
    with patch.object(w.samples, "insert", side_effect=AssertionError("row recreated")):
        tk_layout.samples(w, True)
        assert set(w.samples.selection()) == {"1","2"}
    for mode in groups.GROUPS:
        w.grouping.current(list(groups.GROUPS).index(mode))
        for query, n in [("AP-02",1), ("zzzzz",0), ("",9)]:
            w.filter.set(query)
            tk_layout.samples(w, True)
            ids = [int(i) for k in w.samples.get_children() for i in w.samples.get_children(k)]
            assert ids == w.visible_ids and len(ids) == n, (mode, ids)
    editor = tk_protocol.protocol(w)
    with patch.object(w, "_run_job", return_value=None):
        assert editor.preview() is None
    assert initial == s.history.settings
    view = editor.preview()
    assert view and initial == s.history.settings
    next(b for b in view.tools.winfo_children() if b.cget("text") == "Применить").invoke()
    assert s.analysis.settings["protocol"]["scope"] == "series"
    from laicp import tk_updates
    with patch.object(update_sources, "start", offline), patch.object(update_sources, "install") as install:
        notice = tk_updates.check_updates(root, "ru")
        wait(root.update, lambda: notice.offer is not None)
        assert notice.offer[0] == "core" and notice.offer[2] == "Release notes"
        notice.close()
        install.assert_not_called()
    root.destroy()

s.undo()
assert s.history.settings == initial
print(sys.argv[1], "tree, preview, confirm, undo OK")
