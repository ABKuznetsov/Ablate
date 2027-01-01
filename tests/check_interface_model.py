"""Cross-frontend behavior without importing Tk or Qt or contacting a registry."""
from contextlib import redirect_stdout
from concurrent.futures import CancelledError
from io import StringIO
from pathlib import Path
from threading import Event
from types import SimpleNamespace as NS
from unittest.mock import patch
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name)
from laicp import cli, groups, protocol, ui_review, update_sources, plugin_ui, plugin_install
from laicp.application import Application
from laicp.session import Session
from laicp.file_io import write_file


class Interface(unittest.TestCase):
    def test_tree(self):
        a = Session.demo().analysis
        marks = {str(a.items[1]["trace"]): {"favorite":True, "tags":["Ok"]}}
        states = ("unchecked",) * len(a.items)
        rows = groups.group_rows(a, "kind", marks, states)
        def tip(i):
            return a.items[i]["name"]
        shown, counts = ui_review.visible_rows(a, rows, marks, states, {1}, "#ok", True, "warnings", tip)
        self.assertEqual([i for g in shown for i in g], [1])
        self.assertEqual((counts["all"], counts["unchecked"], counts["warnings"]), (1,1,1))
        shown, counts = ui_review.visible_rows(a, rows, marks, states, set(), "", False, "all",
                                              lambda i: self.fail("needless tooltip"))
        self.assertEqual([list(g) for g in shown], [r[2] for r in rows])
        self.assertEqual(counts["all"], 9)

    def test_cli(self):
        output = StringIO()
        with redirect_stdout(output):
            cli.main(["--demo", "--group-by", "kind"])
        report = json.loads(output.getvalue())
        members = [i for g in report["groups"] for i in g["indices"]]
        self.assertEqual(sorted(members), list(range(1, 10)))
        self.assertEqual(report["count"], 9)
        self.assertNotIn("PySide6", sys.modules)
        self.assertNotIn("tkinter", sys.modules)

    def test_protocol(self):
        path = Path(tmp.name)/"series.acf"
        Session.demo().save_project(path, write_file)
        s = Session()
        s.load_path(path)
        app = Application(session=s)
        a = s.analysis
        before = s.history.settings
        a.batch("series_results", 0, None, 0)
        doc = protocol.template()
        doc["background"] = {"mode":"median"}
        file = Path(tmp.name)/"method.json"
        write_file(file, protocol.dumps(doc))
        with patch.object(s.history.columns, "payload", side_effect=AssertionError("full ACF read")), \
                patch.object(a.graph, "_rows", wraps=a.graph._rows) as rows:
            job = app.preview_protocol(a, protocol.read(file), [1,1])
            try:
                result = job.future.result(timeout=30)
                self.assertEqual(job.progress()[0], len(a.trace(1)["channels"]))
                self.assertEqual(job.total, job.progress()[0])
            finally:
                job.close()
        self.assertEqual(result.indices, (1,))
        self.assertEqual([set(call.args[1]) for call in rows.call_args_list], [{1}, {1}])
        self.assertEqual(set(a.graph.executed), {1})
        self.assertEqual(s.history.settings, before)
        app.apply_protocol(result, None)
        self.assertEqual(s.analysis.items[1]["background"], "median")
        with self.assertRaises(ValueError):
            app.apply_protocol(result, None)
        s.undo()
        self.assertEqual(s.history.settings, before)
        file.write_bytes(b'{"version":1,"version":2}')
        with self.assertRaises(ValueError):
            protocol.read(file)

    def test_science_without_session(self):
        from laicp.analysis import Analysis
        from laicp.series import demo_project
        from laicp import refinement, sci_analysis
        data = demo_project()
        a = Analysis(data.raw, data.settings)
        doc = dict(protocol.template(), background={"mode":"median"})
        full = protocol.preview(a, doc, [0])
        self.assertTrue(any(i != 0 for i, *_ in full.rows))
        app = Application(session=Session.demo())
        job = app.preview_protocol(app.shell.session.analysis, doc, [0])
        cached = job.present(lambda j: j.future.result(timeout=30))
        self.assertEqual(full.rows, cached.rows)
        proposed = refinement.Preview(a, [{"index":1, "change":{"signal":[310, 340]}}])
        self.assertEqual(refinement.proposed_settings(proposed, [1])["items"][1]["signal"], [310, 340])
        interval = NS(original=a, method="intervals", index=1, result=dict(background=[0, 100], signal=[310, 340]),
                      meta=dict(id="demo", version="1", sha256="0"*64, input_sha256="1"*64,
                                algorithm_version="1", parameters={}))
        self.assertEqual(sci_analysis.interval_settings(interval)["items"][1]["signal"], [310, 340])
        self.assertEqual(a.settings, data.settings)

    def test_cancel_protocol(self):
        s = Session.demo()
        a = s.analysis
        entered, resume = Event(), Event()
        compare = a.graph.compare

        def delayed(*args):
            entered.set()
            self.assertTrue(resume.wait(10))
            return compare(*args)

        with patch.object(a.graph, "compare", delayed):
            job = Application(session=s).preview_protocol(a, protocol.template(), [1])
            try:
                self.assertTrue(entered.wait(10))
                job.close()
            finally:
                resume.set()
            with self.assertRaises(CancelledError):
                job.future.result(timeout=10)
        self.assertIs(s.analysis, a)
        self.assertNotIn("protocol", a.settings)

    def test_offers(self):
        core = NS(version="0.2.1b8")
        app = NS(version="1.0", summary="install")
        plugins = NS(summary="new plugins")
        offers = update_sources.offers(None, core, "notes", app, plugins)
        self.assertEqual(offers, [("core",core,"notes"), ("plugins",plugins,"new plugins"), ("app",app,"install")])
        with self.assertRaises(ValueError):
            update_sources.install("shell", NS(component="app"))
        with self.assertRaises(ValueError):
            update_sources.install("plugins", NS(component="plugins"))

    def test_update_check(self):
        requests = []
        def fake(sources, queue, active):
            requests.append(sources)
            for name in sources:
                if name != "plugins":
                    queue.put((name, None, "", name != "shell"))
        windows = update_sources.sources("nt", "win32")
        with patch.object(update_sources, "sources", return_value=windows), \
                patch.object(update_sources, "start", fake), patch.object(update_sources, "time", return_value=100):
            check = update_sources.Check(lambda k: "92|1.0" if k.endswith("/shell") else None)
            self.assertNotIn("shell", requests[0])
            self.assertFalse(check.ready())
            check.manual()
            self.assertEqual(requests[1], {"shell"})
            check.deadline = 0
            self.assertTrue(check.ready())
            releases, failed, stamps = check.finish()
            self.assertFalse(any(releases))
            self.assertEqual(failed, {"plugins", "shell"})
            self.assertTrue(any(k.endswith("/core") for k in stamps))
            self.assertFalse(any(k.endswith("/shell") for k in stamps))

    def test_mac_installer_check(self):
        from queue import Queue
        self.assertEqual(update_sources.sources("posix", "darwin"), {"app", "core", "plugins"})
        queue = Queue()
        pkg = NS(component="app", version="0.8.12")
        with patch.object(update_sources.sys, "platform", "darwin"), \
                patch.object(update_sources.component_updates, "check_app", return_value=pkg), \
                patch.object(update_sources, "check_shell", side_effect=AssertionError("Windows only")):
            update_sources.start({"app"}, queue)
            self.assertEqual(queue.get(timeout=5), ("app", pkg, "", True))

    def test_update_install(self):
        package = NS(component="app", sha256="d"*64)
        path = Path(tmp.name) / "download"
        with patch.object(update_sources.component_updates, "download", return_value=path) as fetch, \
                patch.object(update_sources.components, "change") as change:
            self.assertEqual(update_sources.install("app", package), path)
            change.assert_not_called()
            fetch.assert_called_once_with(package, update_sources.cache_dir() / package.sha256)
            package.component = "shell"
            update_sources.install("shell", package)
            change.assert_called_once_with("shell", "install", path, package.sha256)

    def test_methods(self):
        rights = {"data.read", "ui.menu"}
        manager = NS(schema={"methods":{"intervals":{"requires":["data.read"],"label":"Intervals"}},
                             "scientific":{}},
                     host=NS(scientific={}, details={"method":{"title":"Demo","methods":{"intervals":{}}}}),
                     center=NS(inventory=lambda: {"method":{"version":"1.0.0"}},
                               allowed=lambda name, feature: feature in rights))
        self.assertEqual([m["method"] for m in plugin_ui.methods(manager, desktop=True) if m["enabled"]], ["intervals"])
        self.assertFalse(next(plugin_ui.methods(manager))["enabled"])
        rights.remove("ui.menu")
        rights.add("export.csv")
        self.assertFalse(next(plugin_ui.methods(manager, desktop=True))["enabled"])
        self.assertTrue(next(plugin_ui.methods(manager))["enabled"])
        manager.host.scientific["method"] = NS(url="https://example.invalid",manifest={"permissions":["data.read"]})
        self.assertEqual(list(plugin_ui.methods(manager)), [])

    def test_packages(self):
        invalid = Path(tmp.name) / "broken.sciplugin"
        invalid.write_bytes(b"bad")
        with self.assertRaises(ValueError):
            plugin_install.scientific(invalid)
        with self.assertRaises(ValueError):
            plugin_install.wheel(invalid)

    def test_qt_matches_new_host_and_protects_085(self):
        from laicp import plugin_repositories as repos, qt_plugin
        data = Path("desktop_plugins/catalog.json").read_bytes()
        assets = [a for a, _ in repos.parse_catalog(data, repos.OFFICIAL) if a.id == qt_plugin.ID]
        self.assertEqual(len(assets), 1)
        self.assertTrue(qt_plugin.compatible(assets[0]))
        with patch.object(qt_plugin, "host_version", return_value="0.8.5"):
            self.assertFalse(qt_plugin.compatible(assets[0]))
        pin = qt_plugin.bundled_pin()
        self.assertEqual(pin.version, assets[0].version)
        self.assertEqual(pin.version, json.loads(Path("desktop_plugins/qt/update.json").read_bytes())["version"])
        self.assertTrue(qt_plugin.verified_path(pin).is_file())

    def test_plugin_preview_rechecks_access(self):
        from laicp import pipeline
        a = Session.demo().analysis
        channel = next(iter(a.trace(1)["channels"]))
        rights = {"ui.menu", "data.read"}

        def require(name, *features):
            if not set(features) <= rights:
                raise ValueError("Access denied")

        manager = NS(schema={"methods":{"background":{"requires":["data.read"]}}},
                     host=NS(scientific={}, details={"local":{"methods":{"background":{}}}}, verify=lambda n: None),
                     require=require)
        args = (manager, a, 1, "local", "background", [channel])
        with patch.object(pipeline, "preview", return_value="result") as run:
            job = plugin_ui.worker.submit(plugin_ui.preview, *args)
            self.assertEqual(job.result(timeout=15), "result")
            run.assert_called_once_with(manager, a, 1, channel, {"background":"local"}, consent=None)
            rights.remove("ui.menu")
            with self.assertRaises(ValueError):
                plugin_ui.preview(*args)
            self.assertEqual(run.call_count, 1)

    def test_periodic(self):
        self.assertEqual(len({plugin_ui.position(i) for i in range(1,119)}), 118)
        self.assertEqual(plugin_ui.percent("0.052(3)"), "5.2 ± 0.3")


if __name__ == "__main__":
    unittest.main()
