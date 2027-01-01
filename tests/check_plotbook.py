"""Verify the writer independently and optionally open the result in PlotBook itself."""
from contextlib import closing, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import zlib

sys.path.insert(0, os.getcwd())
tmp = tempfile.TemporaryDirectory()
root = Path(tmp.name)
os.environ.update(ABLATE_SCI_ROOT=tmp.name, ABLATE_LOCAL_DATA_DIR=tmp.name, MPLBACKEND="Agg")
os.environ.setdefault("MPLCONFIGDIR", tmp.name)
from laicp import cli


def read(path):
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        assert db.execute("PRAGMA application_id").fetchone()[0] == 0x50424631
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        digest, raw = db.execute("SELECT digest,data FROM history JOIN book ON history.id=book.position").fetchone()
        assert sha256(raw).hexdigest() == digest
        state = json.loads(raw)
        for sheet in state["sheets"]:
            values = {}
            for key in sheet["cells"]:
                block = zlib.decompress(db.execute("SELECT data FROM blocks WHERE key=?", (key,)).fetchone()[0])
                assert sha256(block).hexdigest() == key
                values.update(json.loads(block))
            sheet["cells"] = values
        return state


def export(path, *args):
    out = StringIO()
    with redirect_stdout(out):
        assert cli.main(["--demo", "--plotbook", str(path), *args]) == 0
    return Path(json.loads(out.getvalue())["plotbook"])


first = root / "Project.pbf"
assert export(first) == first
state = read(first)
info = state["ablate"]
assert info["schema"] == "ablate.plotbook/1" and info["edition"] == 1
assert info["revision"] == "1" and info["settings_revision"] == 1
sheets = {s["name"]: s for s in state["sheets"]}
assert state["sheets"][0]["name"] == "Отчёт"
assert info["scope"] == "report" and info["template"] == "full"
assert info["font"]=="Carlito"
assert info["report_schema"] == "ablate.la-icp-ms/1" and info["template_version"] == "1.4"
assert {"pattern.spot", "pattern.profile"} <= info["tables"].keys()
assert "ree.spot" not in info["tables"]
assert any(g["kind"]=="correlation" for s in state["sheets"] for g in s["charts"])
assert len([g for s in state["sheets"] for g in s["charts"] if g["kind"]=="between"])==2
assert state["notes"][1]["source"]==info["tables"]["results"]
assert "AP-01" in state["notes"][1]["text"]
assert info["sample_count"] == 8 and info["reference_count"] == 1
assert {"Концентрации", "Неопределённости", "Повторности", "Пары", "Пределы", "Составы",
        "Фон", "Разброс", "Измерения", "Версии"} <= sheets.keys()
assert "Апатиты" in state["notes"][0]["text"] and "2u" in state["notes"][0]["text"]
assert not any(k.startswith(("Raw","Net","Ratio","Profile","Concentration","Чувствительность")) for k in sheets)
assert all(len(s["cells"])<1000 for s in sheets.values())
conc = sheets["Концентрации"]
assert conc["cells"]["A1"]=="2" and conc["cells"]["B1"]=="AP-01"
assert all(m["label"]!="Ca43" for m in conc["meta"].values())
assert conc["meta"]["3"]["label"]=="⁸⁸Sr" and conc["meta"]["4"]["role"]=="yEr±"
assert conc["meta"]["3"]["ablate_channel"]=="Sr88" and info["channels"][1]=="Sr88"
assert sheets["Внутренние стандарты"]["cells"]["C1"]=="⁴³Ca"
assert "⁸⁸Sr" in sheets["Составы"]["cells"].values() and "¹⁴⁶Nd" in state["notes"][0]["text"]
assert sheets["Фон"]["meta"]["1"]["label"]=="⁴³Ca"
assert conc["charts"][0]["label_formats"]["title"]==dict(text="88Sr",runs=[[0,2,1,""]])
assert conc["charts"][0]["label_formats"]["y"]==dict(text="CSr, ppm",runs=[[1,3,-1,""]])
assert sheets["Внутренние стандарты"]["cells"]["D1"]=="396000"
assert conc["charts"][0]["xtick"]==1
assert abs(float(conc["cells"]["D1"])-2961.383573045365)<1e-8
assert abs(float(conc["cells"]["E1"])-46.96515051059175)<1e-8
assert abs(float(sheets["Фон"]["cells"]["C2"]) - 198.10528925619835) < 1e-8
assert abs(float(sheets["Разброс"]["cells"]["C2"]) - 13.764265906312836) < 1e-8
panels = [p["source"] for page in state["compositions"] for p in page["panels"]]
assert all(g["appearance"]["font"]=="Carlito" for s in sheets.values() for g in s["charts"])
assert all(p["publication"]["font"]=="Исходный" for p in state["compositions"])
assert len(panels)==info["charts"]==len(set(panels))
assert set(panels)=={g["uid"] for s in sheets.values() for g in s["charts"]}
assert {s["uid"] for s in sheets.values() if s["name"] not in ("Отчёт","Версии")}==set(info["tables"].values())
original = first.read_bytes()
second = export(first, "--plotbook-font", "Liberation Serif")
assert second == root/"Project-v002.pbf" and first.read_bytes() == original
academic = read(second)
updated = academic["ablate"]
assert updated["font"]=="Liberation Serif"
assert all(g["appearance"]["font"]==updated["font"] for s in academic["sheets"] for g in s["charts"])
assert all(p["publication"]["font"]==updated["font"] for p in academic["compositions"])
assert updated["edition"] == 2 and info["data_sha256"] == updated["data_sha256"]
print("Project, native data, checksums and immutable editions OK")

from laicp import plotbook_export as pb
from laicp.plotbook_report import channel_label
from laicp.plotbook_file import _label
assert channel_label("SiO2")=="SiO₂" and channel_label("AP-01")=="AP-01"
assert _label("Al₂O₃")==("Al2O3",[[2,3,-1,""],[4,5,-1,""]])
from laicp.session import Session
from laicp.file_io import write_file
from laicp.origin_data import table_sheet
session = Session.demo()
dest = root/"test-v001.pbf"
header = pb.metadata(session.history, dest, "A/B", "Label")
table = table_sheet([["Name", "Value"], ["=1+1", None], ["001", 0], ["'copy", -2.5]], "Test")
data = pb.document([table], header)
pb.save(dest, data)
cells = read(dest)["sheets"][-1]["cells"]
assert cells == {"A1":"'=1+1", "A2":"'001", "B2":"0", "A3":"''copy", "B3":"-2.5"}, cells
try:
    pb.save(dest, b"replacement")
except FileExistsError:
    pass
else:
    raise AssertionError("Export replaced a PlotBook project")
assert dest.read_bytes() == data
assert pb.destination(dest).name == "test-v002.pbf"
assert pb.destination(second).name == "Project-v003.pbf"
assert pb.suggestion(root, "View").name == "View-Report-v001.pbf"
other = root / "Project-v007.pbf"
other.write_bytes(b"edited")
assert pb.destination(first).name == "Project-v008.pbf" and other.read_bytes() == b"edited"
try:
    pb.document([table], dict(header, schema="ablate.plotbook/99"))
except ValueError:
    pass
else:
    raise AssertionError("An incompatible schema was written")
session.save_project(root/"input.acf", write_file)
session = Session()
session.load_path(root/"input.acf")
from unittest.mock import patch
with patch.object(session.history.columns, "payload", side_effect=AssertionError("ACF fully materialized")):
    body = pb.prepare(session.analysis, 1, header, template="brief", channels=["Sr88"], unit="ppb")
path = root/"selection.pbf"
pb.save(path, body)
selected = {s["name"]:s for s in read(path)["sheets"]}
assert "Фон" not in selected and "Пары" not in selected
assert selected["Концентрации"]["meta"]["3"]["unit"]=="ppb"
assert abs(float(selected["Концентрации"]["cells"]["E1"])-46965.15051059175)<1e-7
assert len(selected["Концентрации"]["charts"])==1
print("Literal text, collisions, indexed ACF and selected channels OK")

view=root/"Profiles.pbf"
pb.save(view,pb.prepare(session.analysis,1,header,template="profiles"))
profiles = [s for s in read(view)["sheets"] if s["name"].startswith("Профиль ")]
assert len(profiles)==3 and profiles[0]["meta"]["0"]["unit"]=="µm"
assert abs(float(profiles[0]["cells"]["A621"]) - 297.6)<1e-8
assert all(m["unit"]=="ppm" for k,m in profiles[0]["meta"].items() if k!="0")
assert not pb.open_saved(root/"missing.pbf")
assert not pb.open_saved(root/"input.acf")
with patch.object(sys, "platform", "darwin"), patch("subprocess.run", side_effect=OSError):
    assert not pb.open_saved(view) and read(view)["ablate"]["template"] == "profiles"
print("Calibrated profiles by distance OK")
profile_state = read(view)
assert all(profile_state["ablate"]["tables"][f"profile.{j}"] in
           [n.get("source") for n in profile_state["notes"]] for j in (2,3,4))
sd = next(t for t in profile_state["sheets"] if t["name"]=="Разброс 2")
assert sd["charts"][0]["kind"]=="ribbon" and sd["meta"]["2"]["role"]=="yEr±"
from statistics import fmean, stdev
from laicp.workbook import _column
letter = next(_column(int(j)+1) for j,m in profiles[0]["meta"].items() if m["label"]==sd["meta"]["1"]["label"])
window = [float(profiles[0]["cells"][letter+str(j)]) for j in range(1,21)]
assert abs(float(sd["cells"]["B1"])-fmean(window))<1e-8
assert abs(float(sd["cells"]["C1"])-stdev(window))<1e-8
geo = root/"Geo.pbf"
pb.save(geo, pb.prepare(session.analysis,1,header,template="geochemistry",unit="ppb",font="Liberation Serif"))
geobook=read(geo)
geo_ids=geobook["ablate"]["tables"]
lookup={t["uid"]: t for t in geobook["sheets"]}
assert lookup[geo_ids["ci"]]["cells"]["C1"]=="0.237"
band=lookup[geo_ids["ree.spot"]]
assert [band["cells"][f"B{j}"] for j in range(1,4)]==["La","Ce","Nd"]
assert band["charts"][0]["kind"]=="between" and band["charts"][0]["ylog"]
assert band["charts"][0]["layout"]["layers"][0]["link_y"]
from statistics import median
for j,(letter,ci) in enumerate(zip("HJL", [.237,.613,.457]),1):
    estimates=[float(conc["cells"][letter+str(r)])/ci for r in range(4,9)]
    for col,expected in zip("CDE",(min(estimates),max(estimates),median(estimates))):
        assert abs(float(band["cells"][col+str(j)])-expected)<1e-8
print("CI normalisation, groups, median and range OK")

settings = session.history.settings
settings["items"][1]["name"] = "01/[тест]: очень длинное имя одного образца"
session.edit(settings)
edition = root / "revision-v004.pbf"
make = pb.task(session.analysis, session.history, edition, 1, dict(label="Test", channels=["Sr88"]))
revision, selected_revision = session.history.revision, session.history.selected_settings
session.undo()
pb.save(edition, make())
result = read(edition)
assert result["ablate"]["revision"] == revision and result["ablate"]["settings_revision"] == selected_revision
assert result["ablate"]["settings_sha256"] != read(path)["ablate"]["settings_sha256"]
assert result["ablate"]["data_sha256"] != read(path)["ablate"]["data_sha256"]
assert "тест" in next(s for s in result["sheets"] if s["name"]=="Концентрации")["cells"]["B1"]
assert session.history.selected_settings != selected_revision
wide = table_sheet([list("ABCDEFGHI"), *([j]*9 for j in range(1025))], "Tiling")
with patch.object(os, "link", side_effect=OSError("no hard links")):
    pb.save(root/"wide.pbf", pb.document([wide], header))
wide = read(root/"wide.pbf")["sheets"][-1]["cells"]
assert len(wide) == 1025*9 and wide["I1025"] == "1024" and wide["H1024"] == "1023"
print("Bound revision after undo, sheet names, tiling and external drives OK")

from laicp.analysis import Analysis
demo = Session.demo()
settings = demo.history.settings
settings["cal"]["references"] = [dict(index=5, ppm=settings["cal"]["ppm"])]
settings["items"][5].update(name="RM-01", role="reference", internal_ppm=None)
def diagnostics():
    a = Analysis(demo.raw, settings)
    report = root/"pairs.pbf"
    report.write_bytes(pb.project(a,header,["Ca43","Sr88"],"ppb","full"))
    return {s["name"]:s for s in read(report)["sheets"]}
reports = diagnostics()
assert reports["Чувствительность 1"]["cells"]["A2"] == "6"
assert "E1" not in reports["Концентрации"]["cells"]
assert reports["Пары"]["cells"]["D1"]!=reports["Пары"]["cells"]["D2"]
settings["items"][5]["name"]="Other material"
assert "Чувствительность 1" not in diagnostics()
settings["items"][1]["included"]=False
assert diagnostics()["Концентрации"]["cells"]["A1"]=="3"
settings["limits"]={"Sr88": dict(lod=5000, source="test")}
assert "Ниже LOD" in diagnostics()["Отчёт"]["cells"].values()
print("Reference material groups, paired calibrations, exclusions and units OK")

settings=demo.history.settings
settings["cal"] = dict(standard=None, internal="", ppm={})
for item in settings["items"]:
    item.update(role="sample", internal_ppm=None)
uncalibrated = diagnostics()
assert "Концентрации" not in uncalibrated
assert uncalibrated["Чистый сигнал"]["meta"]["1"]["unit"]=="CPS"
assert "Нет расчётных значений" in str(uncalibrated["Отчёт"]["cells"])
for item in settings["items"]:
    item.update(unmarked=True, included=False)
try:
    diagnostics()
except ValueError as exc:
    assert "Нет обработанных измерений" in str(exc)
else:
    raise AssertionError("Unmarked data cannot produce an analytical report")
print("Uncalibrated and unmarked measurements OK")

for n, source in enumerate(sys.argv[1:]):
    # PlotBook loads a different Scientific Core revision. Keep both SDKs isolated.
    subprocess.run([sys.executable, "-IB", "-c", """
from pathlib import Path
import sys
sys.path.insert(0, sys.argv[1])
from plotbook import __version__
from matplotlib.figure import Figure
from matplotlib.text import Text
from matplotlib.font_manager import fontManager
import warnings
warnings.filterwarnings("error", message="Glyph .* missing from font.*")
for path in Path(sys.argv[5]).glob("*.ttf"):
    fontManager.addfont(str(path))

def check_fonts(fig):
    face = state["ablate"]["font"]
    for sheet in state["sheets"]:
        assert all(g["appearance"]["font"] == face for g in sheet["charts"])
    titles = [ax.pb_title for ax in fig.axes if hasattr(ax, "pb_title")]
    assert titles and all(t.get_fontproperties().get_name()==face for t in titles)
    if face == "Liberation Serif":
        for label in fig.findobj(match=Text):
            if label.get_visible() and label.get_text():
                assert label.get_fontproperties().get_name()==face, label.get_text()
if (Path(sys.argv[1])/"plotbook"/"core").is_dir():
    from plotbook.core.controller import Controller
    from plotbook.core.selection import curves
    from plotbook.render.composition_render import draw_composition
else:
    from plotbook.controller import Controller
    from plotbook.selection import curves
    from plotbook.composition_render import draw_composition

def series():
    s = ctrl.sheets[i]
    items, label = curves(ctrl.engine,s,s['charts'][0],ctrl.sheets)
    assert items[0].x[0]==2 and abs(items[0].yerr[0]-46.96515051059175)<1e-8
    return items[0].y[0]

ctrl = Controller(path=Path(sys.argv[2]))
try:
    state = ctrl.session.state
    count = 0
    for page in state["compositions"]:
        fig=draw_composition(state,ctrl.engine,page)
        check_fonts(fig)
        assert len(fig.axes)>=len(page["panels"]) and all(ax.has_data() for ax in fig.axes)
        if page["title"].startswith("Диапазоны"):
            assert fig.axes[0].collections and fig.axes[1].lines
            assert fig.axes[0].get_ylim()==fig.axes[1].get_ylim()
        if page["title"].startswith("Концентрации образцов"):
            assert fig.axes[0].pb_title.pb_text_runs==[[0,2,1,'']]
            assert fig.axes[0].yaxis.label.pb_text_runs==[[1,3,-1,'']]
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        FigureCanvasAgg(fig).draw()
        count+=len(page["panels"])
    i = next(i for i,s in enumerate(ctrl.sheets) if s["name"]=="Концентрации")
    assert abs(series()-2961.383573045365)<1e-8
    ctrl.commit(dict(op='set',sheet=i,values={'D1':'77.5'}))
    assert series() == 77.5
    ctrl.history()
    assert abs(series()-2961.383573045365)<1e-8
    ctrl.history(redo=True)
    ctrl.session.save(Path(sys.argv[3]))
finally:
    ctrl.close()
ctrl = Controller(path=Path(sys.argv[3]))
try:
    assert series() == 77.5 and ctrl.session.state['ablate']['edition'] == 1
    assert ctrl.session.state['compositions']==state['compositions'] and ctrl.session.state['notes']==state['notes']
    assert ctrl.sheets[i]["charts"][0]["label_formats"]["title"]["runs"]==[[0,2,1,""]]
finally:
    ctrl.close()
ctrl=Controller(path=Path(sys.argv[4]))
try:
    state=ctrl.session.state
    for page in state["compositions"]:
        fig=draw_composition(state,ctrl.engine,page)
        check_fonts(fig)
        FigureCanvasAgg(fig).draw()
        if page["title"].startswith("Разброс вдоль"):
            assert len(fig.axes[0].collections)==3
        assert all(ax.has_data() for ax in fig.axes)
    print('PlotBook',__version__,count,'standard charts,',state['ablate']['charts'],'geochemistry charts, edit and reopen OK')
finally:
    ctrl.close()
""", str(Path(source).resolve()), first, root/f"edited-{n}.pbf", geo, Path("laicp/fonts").resolve()], check=True)
