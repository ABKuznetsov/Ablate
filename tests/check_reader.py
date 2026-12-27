"""One acquisition reader per batch, including failure recovery and edits."""
from pathlib import Path
import tempfile
import sys
import os
from unittest.mock import patch

sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name)
from laicp import project_store, public
from laicp.execution import execute
from laicp.file_io import write_file
from laicp.session import Session
from laicp.shell import Shell

path = Path(tmp.name) / "batch.acf"
demo = Session.demo()
demo.save_project(path, write_file)
session = Session()
session.load_path(path)
columns = session.history.columns
assert columns is not None


def batch(s):
    return s.analysis.batch("series_results", 0, None, 0)[0]


with patch.object(project_store, "database", wraps=project_store.database) as db:
    assert batch(session) == batch(demo)
    assert db.call_count == 1, db.call_count
assert getattr(columns._local, "db", None) is None
Shell(session).intervals(2, [20, 140], [200, 812])
with patch.object(public, "measurement_result", side_effect=ValueError("test")):
    try:
        batch(session)
    except ValueError:
        pass
    else:
        raise AssertionError("Failure swallowed")
assert getattr(columns._local, "db", None) is None
Shell(demo).intervals(2, [20, 140], [200, 812])
assert batch(session) == batch(demo)


def consume(source, params):
    assert list(params) == ["a", "z"]
    params["z"].append(42)
    return public.encode(params)


original = {"z": [1], "a": 5}
assert execute("laicp.test", b"raw", original, consume)[0] == b'{"a":5,"z":[1,42]}'
assert original == {"z": [1], "a": 5}
for invalid in ({"x": (1,)}, {1: "int"}, {"x": float("nan")}):
    try:
        execute("laicp.test", b"raw", invalid, consume)
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid input accepted")
print("Reader lifetime, failed batch retry and parameter isolation OK")
