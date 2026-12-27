"""Regression checks with an isolated profile, no network and synthetic data."""
from pathlib import Path
import copy
import os
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory() as tmp:
    os.environ["ABLATE_LOCAL_DATA_DIR"] = os.environ["ABLATE_SCI_ROOT"] = tmp
    from laicp import file_io, first_run, shell_plugins, pattern_style, folders, sci_store
    from laicp.session import Session
    from laicp.project_results import ResultCache
    from scientific_core import platform_storage

    dest = Path(tmp)/"проба.txt"
    sci_store._write(dest, b"previous")
    with patch.object(platform_storage, "replace", side_effect=OSError("test")):
        try:
            file_io.write_file(dest, b"new")
        except OSError:
            pass
        else:
            raise AssertionError("Replacement failure was swallowed")
    assert dest.read_bytes() == b"previous"
    assert not list(Path(tmp).glob(".sc-tmp-*"))
    folders.remember("project", dest)
    assert folders.last("project") == dest.parent
    first_run._remember({"a", "b"})
    assert first_run._seen() == {"a", "b"}
    shell_plugins.select("tk")
    assert shell_plugins.preference()=="tk"
    assert pattern_style.save(pattern_style.DEFAULTS) == pattern_style.load()
    cache = ResultCache("test", None)
    cache.remember("current", b"v")
    assert cache.load(iter(["old","current"])) == {"current":b"v"}
    s = Session.demo()
    def series(session):
        return session.analysis.batch("series_results",0,None,0)[0]
    reference = series(Session.demo())
    for i in range(len(s.analysis.items)):
        s.analysis.results(i)
    assert series(s) == reference
    for i in [1, 0, 3]:
        settings = copy.deepcopy(s.analysis.settings)
        settings["items"][i]["signal"][1] -= 1
        s.edit(settings)
        cold = Session.demo()
        cold.edit(settings)
        assert series(s) == series(cold)
    f = dest.with_suffix(".acf")
    s.save_project(f, file_io.write_file)
    reopened = Session()
    reopened.load_path(f)
    assert series(reopened) == series(s)
    print("Atomic writes, mixed row/series cache, references, ACF OK")
