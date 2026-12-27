"""Run numerical services without a session, application, GUI or persisted project."""
import os
import sys
from copy import deepcopy

sys.path.insert(0, os.getcwd())
from laicp import blanks, protocol, refinement, sci_analysis
from laicp.analysis import Analysis
from laicp.series import make_series

traces = [dict(name="A", source="A.csv", time=[i/10 for i in range(100)],
               channels={"Sr88": [2., 2., 20., 2., 2.]*6 + [120.]*70})]
raw, settings = make_series(traces, laser=5, speed=12, auto_mark=False)
item = settings["items"][0]
item.pop("unmarked", None)
item.update(bg=[0, 29], signal=[31, 98], included=True, auto=False)
a = Analysis(raw, settings)
before = deepcopy(settings)
result = protocol.preview(a, dict(protocol.template(), background={"mode":"median"}))
assert result.indices == (0,) and len(result.rows) == 1
assert result.rows[0][3]["bg"] == 2.0
assert result.settings["items"][0]["background"] == "median"
assert settings == before
blank = Analysis(raw, dict(settings, items=[dict(item, role="blank")]))
draft = blanks.window_settings(blank, 0, 0.1, 0.9, True)
assert draft["items"][0]["blank_range"] == [1,9]
assert "blank_anchor" not in blank.items[0]
for module in ("laicp.session", "laicp.application", "tkinter", "PySide6"):
    assert module not in sys.modules, module
print("Standalone science OK")
