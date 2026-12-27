"""Cross-shell edit, preview and report contracts on a real demo session."""
from copy import deepcopy
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name)
from laicp import standards_workflow as standards, ui_processing, series_results as tables
from laicp.application import Application
from laicp.session import Session


class Models(unittest.TestCase):
    def test_filter(self):
        from laicp.ui_tables import matching_rows
        rows = [["⁸⁸Sr", 1.00000001], ["⁴³Ca", 1.0], ["⁸⁹Y", True]]
        self.assertEqual(matching_rows(rows, "Sr88"), [0])
        self.assertEqual(matching_rows(rows, "88sr"), [0])
        self.assertEqual(matching_rows(rows, ">1,0"), [0])
        self.assertEqual(matching_rows(rows, "=1"), [1])
        self.assertEqual(matching_rows(rows, ""), [0, 1, 2])

    def setUp(self):
        self.app = Application()
        self.s = Session.demo()
        self.app.use_project(self.s)
        self.a = self.s.analysis

    def test_assignment(self):
        doc, group, values, keys = standards.assignment(self.a, {0: "rm"}, [1], {"name":"RM", "values":{"Sr":7}})
        self.assertEqual(group, [1, 0])
        self.assertEqual(values, {"Sr88": 7})
        self.assertEqual(len(keys), 6)
        self.assertEqual(doc["name"], "RM")
        with self.assertRaises(ValueError):
            standards.assignment(self.a, {}, [1], {"name":"RM", "values":{"U":7}})
        self.assertNotIn("material", self.a.cal)

    def test_calibration(self):
        cfg = self.app.calibration_editor_state(self.a)
        refs = {0: self.a.cal["ppm"]}
        with self.assertRaises(ValueError):
            standards.build_calibration({0: {"Sr88": 1}, 2: {"Sr88": 2}}, {0:"RM", 2:"rm"}, [], {})
        cfg["cal"] = standards.build_calibration(refs, {0:"RM"}, ["Sr88", "Ca43"], {"old": {}})
        self.assertNotIn("library", cfg["cal"])
        cfg["items"][1].update(reference_ids=[0,3], element_references={"Y89":[3]}, internal_ids=["Ca43","Y89"])
        def values(i):
            return dict(standards.amounts(self.a.items[i], "Ca43"), Sr88=12.34567890123)
        affected, lost = standards.apply_editor(cfg, {0}, set(), values)
        self.assertEqual(affected, {1})
        self.assertTrue(lost)
        self.assertNotIn("element_references", cfg["items"][1])
        self.assertEqual(cfg["items"][1]["reference_ids"], [0])
        self.assertEqual(cfg["items"][1]["internal_ids"], ["Ca43"])
        self.assertEqual(cfg["items"][1]["internal_values"], {"Ca43":396000})
        self.assertEqual(cfg["items"][1]["internal_ppm"], 12.34567890123)
        self.assertIsNone(cfg["items"][0]["internal_ppm"])
        self.assertEqual(self.a.items[1]["internal_ppm"], 396000)
        self.app.commit_calibration(self.a, cfg)
        self.s.undo()
        self.assertEqual(self.s.analysis.settings, self.a.settings)

    def test_processing(self):
        before = deepcopy(self.a.settings)
        draft = ui_processing.request(self.app, 1, "median", "local", 999, targets=[1, 2],
                                      spikes=True, threshold=7, periods=0)
        draft.compute()
        self.assertEqual(self.a.settings, before)
        self.assertEqual(draft.preview.items[2]["despike_threshold"], 7)
        self.assertNotIn("pool", draft.preview.settings.get("drift", {}))
        bg = ui_processing.request(self.app, 1, "mean", "poisson", 3, background_only=True,
                                   spikes=True, threshold=999, periods=-1)
        bg.compute()
        self.assertEqual(bg.preview.settings["drift"]["pool"], 3)
        self.assertEqual(bg.preview.items[1]["despike"], before["items"][1]["despike"])
        self.app.commit_processing(bg)
        with self.assertRaises(ValueError):
            self.app.commit_processing(draft)

    def test_report(self):
        filters = {"internal_ids":["Ca43"], "reference_ids":[0]}
        self.assertEqual(tables.view_options("normalized", filters, {}), {"internal_ids":["Ca43"]})
        self.assertEqual(tables.view_options("net", filters, {}), {})
        opts = tables.view_options("ppm", filters, {})
        filters["internal_ids"].clear()
        self.assertEqual(opts["internal_ids"], ["Ca43"])
        raw, checkpoint = tables.read_sheet(self.a, "ppm", opts)
        self.assertTrue(checkpoint)
        self.assertIs(tables.in_units(raw, "ppm"), raw)
        shown = tables.in_units(raw, "ppb")
        col = next(i for i, key in enumerate(raw["rows"][0]) if key.endswith(" ppm"))
        row = next(i for i, cells in enumerate(raw["rows"][1:], 1) if isinstance(cells[col], (float, int)))
        self.assertTrue(shown["rows"][0][col].endswith(" ppb"))
        self.assertEqual(shown["rows"][row][col], raw["rows"][row][col]*1000)
        pairs, _ = tables.read_sheet(self.a, "pairs", {})
        self.assertEqual(pairs["view"], "details")


if __name__ == "__main__":
    unittest.main()
