"""Indexed inspection must preserve reports and summaries must reuse exact Core rows."""
from pathlib import Path
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name)
from laicp import inspection_data, series_results
from laicp.analysis import Analysis
from laicp.file_io import write_file
from laicp.session import Session


def sheet(s, view, **options):
    return json.loads(s.analysis.batch("series_sheet", 0, None, 0, view=view, options=options)[0])


class Reports(unittest.TestCase):
    def setUp(self):
        self.plain = Session.demo()
        path = Path(tmp.name) / (self._testMethodName + ".acf")
        self.plain.save_project(path, write_file)
        self.s = Session()
        self.s.load_path(path)

    def test_indexed(self):
        def inspect(s, mode, **kwargs):
            h = s.history
            return inspection_data.run(h, mode, h.selected_settings, **kwargs)
        cols = self.s.history.columns
        start = cols.reads
        with patch.object(cols, "payload", side_effect=AssertionError("full ACF serialization")):
            for mode, args in [("calculation", dict(index=1, channel="Sr88")), ("overview", {})]:
                report, audit = inspect(self.s, mode, **args)
                self.assertEqual(report, inspect(self.plain, mode, **args)[0])
                self.assertTrue(audit)
                if mode == "calculation":
                    self.assertLess(cols.reads - start, 55)
                print(mode, "total reads", cols.reads - start)
            revisions = []
            for s in (self.s, self.plain):
                prev = s.history.selected_settings
                cfg = s.history.settings
                cfg["items"][1]["signal"][1] -= 40
                s.edit(cfg)
                revisions.append(inspect(s, "history", previous=prev)[0])
            self.assertEqual(*revisions)

    def test_reuse(self):
        sheet(self.s, "ppm")
        with patch.object(Analysis, "results", side_effect=AssertionError("row recomputed")):
            for options in ({}, {"indices": [3, 1, 2]}):
                actual = sheet(self.s, "summary", **options)
                self.assertTrue(actual["ids"])
                self.assertEqual(set(sum(actual["ids"], [])), set(options.get("indices", range(1, 9))))
        self.assertEqual(sheet(self.s, "summary"), sheet(self.plain, "summary"))
        with self.assertRaises(ValueError):
            sheet(self.s, "summary", indices=[1, 1])

    def test_partial(self):
        first = sheet(self.s, "summary", indices=[3, 1, 2])
        self.assertEqual(set(self.s.analysis.graph.executed), {1, 2, 3})
        cfg = self.s.history.settings
        cfg["items"][2]["signal"][1] -= 100
        self.s.edit(cfg)
        actual = sheet(self.s, "summary", indices=[3, 1, 2])
        self.assertEqual(set(self.s.analysis.graph.executed), {2})
        direct = series_results.sheet(Analysis(self.plain.raw, cfg), "summary", {"indices": [3, 1, 2]})
        self.assertEqual(actual, json.loads(json.dumps(direct)))
        self.assertNotEqual(first, actual)


if __name__ == "__main__":
    unittest.main()
