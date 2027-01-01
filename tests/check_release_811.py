"""Regression checks for report export, component updates and publication assets."""
from contextlib import closing
from base64 import urlsafe_b64encode
from concurrent.futures import Future
from types import SimpleNamespace
from hashlib import sha256
import errno
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZIP_DEFLATED
import zlib

sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
root = Path(tmp.name)
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name)
from laicp import components, plotbook_export as pb, qt_plugin, typography
from laicp.session import Session


def contents(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        state = json.loads(db.execute("SELECT data FROM history WHERE id=1").fetchone()[0])
        tables = {}
        for sheet in state["sheets"]:
            cells = tables[sheet["name"]] = {}
            for key in sheet["cells"]:
                blob = db.execute("SELECT data FROM blocks WHERE key=?", (key,)).fetchone()[0]
                cells.update(json.loads(zlib.decompress(blob)))
    return state, tables


class Reports(unittest.TestCase):
    def setUp(self):
        self.dest = root / (self._testMethodName+".pbf")
        self.s = Session.demo()

    def build(self, template="brief", unit="ppm"):
        return pb.task(self.s.analysis, self.s.history, pb.destination(self.dest), 1,
                       dict(label="test", template=template, unit=unit, channels=["Sr88"]))()

    def test_selected(self):
        pb.save(self.dest, self.build())
        state, tables = contents(self.dest)
        self.assertEqual(tables["Полнота расчёта"]["D1"], "⁸⁸Sr")
        self.assertNotIn("Пределы", tables)
        self.assertNotIn("⁸⁹Y", str(tables["Полнота расчёта"]))

    def test_thresholds(self):
        for rule, counter, title in (
            (dict(lod=5000, loq=6000, reporting=7000), "below_lod", "Ниже LOD"),
            (dict(loq=5000), "below_loq", "Ниже LOQ"),
            (dict(lod=100, loq=5000), "between_lod_loq", "От LOD до LOQ"),
            (dict(reporting=5000), "below_reporting", "Ниже порога выдачи"),
        ):
            settings = self.s.history.settings
            settings["limits"] = {"Sr88":dict(rule, source="Synthetic test"), "Y89":dict(lod=5000, source="hidden")}
            self.s.edit(settings)
            for template in pb.TEMPLATES:
                with self.subTest(template=template, counter=counter):
                    dest = pb.destination(self.dest)
                    unit = "ppb" if template in ("brief","geochemistry") else "ppm"
                    pb.save(dest, self.build(template,unit))
                    state, tables = contents(dest)
                    self.assertEqual(state["ablate"].get(counter), 8)
                    if "reporting" in rule:
                        self.assertEqual(state["ablate"]["below_reporting"], 8)
                    self.assertIn(title, tables["Отчёт"].values())
                    self.assertIn(title, state["notes"][0]["text"])
                    self.assertNotIn("⁸⁹Y", tables["Пределы"].values())
                    expected = 2961.383573045365 * (1000 if unit=="ppb" else 1)
                    self.assertAlmostEqual(float(tables["Концентрации"]["D1"]), expected)
                    self.assertAlmostEqual(float(tables["Пределы"]["F1"]), expected)

    def test_file_backed(self):
        original = Path.read_bytes
        def bounded(path):
            if path.suffix==".pbf":
                raise AssertionError("materialised PBF")
            return original(path)
        with patch.object(Path, "read_bytes", bounded):
            staged = self.build("geochemistry")
            self.assertTrue(staged.path.is_file())
            pb.save(self.dest, staged)
            self.assertFalse(staged.path.exists())
        self.assertEqual(contents(self.dest)[0]["ablate"]["font"], "Carlito")

    def test_incomplete(self):
        def partial(source, target, *args, **kwargs):
            target.write(source.read(50))
            raise OSError(errno.ENOSPC, "simulated disk full")
        with patch.object(os, "link", side_effect=OSError(errno.EOPNOTSUPP,"no hardlinks")), \
                patch("shutil.copyfileobj", side_effect=partial), self.assertRaises(OSError):
            pb.save(self.dest, self.build())
        self.assertFalse(self.dest.exists())
        self.assertEqual(pb.destination(self.dest),self.dest)

    def test_race(self):
        self.dest.write_bytes(b"edited")
        with patch.object(os, "link", side_effect=OSError("no hardlinks")), self.assertRaises(FileExistsError):
            pb.save(self.dest, self.build())
        self.assertEqual(self.dest.read_bytes(),b"edited")

    def test_closed_dialog(self):
        future = Future()
        future.add_done_callback(pb.discard_job)
        staged = self.build()
        future.set_result(staged)
        self.assertFalse(staged.path.exists())

    def test_replaced_during_error(self):
        def partial(source, target, *args, **kwargs):
            target.write(source.read(50))
            replacement = self.dest.with_suffix(".other")
            replacement.write_bytes(b"editor")
            replacement.replace(self.dest)
            raise OSError("external drive disconnected")
        if os.name == "nt":
            self.skipTest("Windows does not allow renaming an open output file")
        with patch.object(os, "link", side_effect=OSError("no hardlinks")), \
                patch("shutil.copyfileobj", side_effect=partial), self.assertRaises(OSError):
            pb.save(self.dest, self.build())
        self.assertEqual(self.dest.read_bytes(),b"editor")


class Components(unittest.TestCase):
    def wheel(self, assets):
        version = components.APP["version"]
        path = root / components.filename("shell",version)
        info = f"ablate_shell-{version}.dist-info/"
        names = ["app.py", *("laicp/"+name+".py" for name in (
            "shell", "public", "session", "series", "adapter", "plugin_api", "recipes", "qt_plugin",
            "plugin_host/__init__", "plugin_host/controller", "display/__init__", "display/series",
            "display/axis", "display/web/svg", "display/web/view", "workload", "typography"))]
        entries = {name:Path(name).read_bytes() for name in [*names,*assets]}
        entries[info+"WHEEL"] = b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
        entries[info+"METADATA"] = (f"Name: ablate-shell\nVersion: {version}\nRequires-Python: >=3.11,<3.16\n"
             f"X-Ablate-API: 1\nX-Ablate-Qt: {components.APP['qt']}\nX-Scientific-Core-API: 1\n").encode()
        def record(key, body):
            digest = urlsafe_b64encode(sha256(body).digest()).decode().rstrip("=")
            return f"{key},sha256={digest},{len(body)}\n"
        entries[info+"RECORD"] = ("".join(record(k,v) for k,v in entries.items())+info+"RECORD,,\n").encode()
        with ZipFile(path,"w",compression=ZIP_DEFLATED) as wheel:
            for name, data in entries.items():
                wheel.writestr(name,data)
        components.inspect("shell",path,sha256(path.read_bytes()).hexdigest())
        return path

    def test_verified_shell_fonts(self):
        self.wheel([])
        with self.assertRaisesRegex(ValueError,"Неполный комплект"):
            self.wheel(["laicp/fonts/Carlito-Regular.ttf"])
        path = self.wheel(components.SHELL_FONT_ASSETS)
        typography.font_files.cache_clear()
        try:
            with patch.object(typography, "__file__", str(path/"laicp"/"typography.py")):
                paths = typography.font_files()
                self.assertEqual(len(paths),6)
                for file in paths:
                    self.assertNotEqual(file.parent,Path("laicp/fonts").absolute())
                    self.assertEqual(file.read_bytes(),(Path("laicp/fonts")/file.name).read_bytes())
        finally:
            typography.font_files.cache_clear()

    def test_published_qt_revisions(self):
        from laicp import plugin_policy
        pin = qt_plugin.bundled_pin()
        host = SimpleNamespace(pins={qt_plugin.ID:pin})
        history = qt_plugin.bundled_approval_history(pin)
        approved = {
            "1.2.26":"68407ba165cab107be1f98cf0c1e99d2674a9e2661ce517e6228d13dd2e89308",
            "1.2.27":"354d04219559af7a26c902aae0089dd7b685f9d3e553a2b1a3a6ff61735bfc6f",
            "1.2.28":"185f6bf7a36d1615ca37172aaeb7e50d696035bb37e1270863cb2d7a06b348c3",
        }
        for version, digest in approved.items():
            self.assertEqual(history[version], digest)
            for grants in ([],["ui.shell"]):
                old = dict(version=version, fingerprint=digest, grants=grants)
                state = {"policies":{qt_plugin.ID:old}}
                center = SimpleNamespace(path=root/"state.json",_load=lambda:state,_save=lambda d:None)
                def init(controller,*args):
                    controller.center = center
                with patch.object(plugin_policy.PackageController, "__init__", init):
                    plugin_policy.Controller(None,center.path,host)
                self.assertEqual((old["version"],old["fingerprint"],old["grants"]),
                                 (pin.version,pin.sha256,grants))


if __name__=="__main__":
    unittest.main()
