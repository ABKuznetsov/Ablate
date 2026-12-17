"""Build the Windows installer with an explicit runtime-only file list."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUTPUT = HERE / "output"
ISCC = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Inno Setup 6" / "ISCC.exe"
MODULES = """__init__ adapter analysis analysis_dialog analytics analytics_dialog archive background
appearance display_options toolbar language qt_language english_preferences english_science english_io english_workbench
groups groups_ui english_groups inspection_ui inspection_data result_tools english_inspection plot_workspace signal_gallery plot_reference english_plots command_palette workspaces english_workspace
review review_ui routine inspection inspection_dialog masks units shortcut_dialog panels columns dialogs internal_import reporting
protocol protocol_dialog compare_dialog laser_dialog series_results results_panel refinement refine_dialog element_dialog
english_review english_protocol english_results english_stages
limits limits_editor english_limits qa_overview qa_dialog english_qa reduction english_reduction
method method_editor english_method origin_data origin_dialog origin_export origin_bridge origin_figures
binding_dialog calibration cli component_updates components composition controls core_dialog core_loader core_manager core_probe core_updates update_dialog
dependencies libraries_dialog detection draft folders drift drift_dialog drift_plot execution export extensions pipeline plugin_dialog recipes startup_updates update_notice
figure filenames history igor integration integration_dialog iolite library_dialog local_drift_plot longerich measurement_dialog
navigation nist nist_online nist_pdf plot plugin_api plugin_sdk processing_panel public publication quality reader regions runs
sci_contracts sci_analysis sci_analysis_dialog sci_paste sci_paste_dialog english_paste english_masks
notation notation_qt periodic_dialog english_periodic overlap overlap_dialog english_overlap required_editor english_required language_builder english_language_builder plugin_commands english_contracts
sci_dialog sci_package sci_trust sci_runtime sci_store sci_isolation
series session shell spectrum spectrum_picker stability standard_editor standard_import standard_library
standard_xlsx standards style table_dialog timeline trend_figure trend_metrics trends
uncertainty uncertainty_dialog window workbook""".split()
PIN = "Scientific Core/core-bundled.txt"
CORE_VERSION, CORE_HASH = (ROOT / "vendor/core-bundled.txt").read_text(encoding="ascii").split()
if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:(?:a|b|rc|\.post)[0-9]+)?", CORE_VERSION):
    raise ValueError("Invalid SDK pin")
CORE = f"Scientific Core/scientific_core-{CORE_VERSION}-py3-none-any.whl"
FILES = ["SciSetup.exe", "requirements.txt", "Ablate.exe", "CoreUpdater.exe", "app.py", "app.json",
         "icon.ico", "launcher/sci.py", "launcher/fast_start.py", "launcher/rar_support.py", PIN, CORE,
         "pcc/__init__.py", "pcc/controller.py", "pcc/qt.py",
         "Plugins/periodic-table/bundled.txt", "Plugins/periodic-table/ablate_plugin_periodic_table-1.0.0-py3-none-any.whl",
         "Plugins/scientific/isotope-overlap-1.0.0.sciplugin",
         "Plugins/lang-ru/bundled.txt", "Plugins/lang-ru/ablate_plugin_lang_ru-1.5.0-py3-none-any.whl",
         "docs/methods.md", "docs/standards.md", "laicp/data/microanalysis.json",
         *["laicp/"+name+".py" for name in MODULES]]
MICROANALYSIS = {"BHVO-2g", "BIR-1g", "BCR-2g", "GSC-2g", "GSD-2g", "GSE-2g",
                 "LBS13-04", "LBS13-06", "LBS13-13", "16SW2-6", "UQAC-FeS-5", "NIM-RM2720"}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compile_helper(target):
    compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    refs = {"CoreUpdater": ["System.Web.Extensions"], "SciSetup": ["System.Drawing", "System.IO.Compression"]}
    subprocess.run([str(compiler), "/nologo", "/optimize+", "/codepage:65001", "/target:winexe",
                    "/platform:x64", "/reference:System.Windows.Forms.dll",
                    *[f"/reference:{ref}.dll" for ref in refs[target.stem]],
                    f"/win32icon:{ROOT / 'icon.ico'}", f"/out:{target}", str(ROOT / "tools" / (target.stem + ".cs"))],
                   check=True, timeout=60)


def public_help(name, private):
    """Keep links to bundled files and public sources. Remove local examples."""
    text = (ROOT / name).read_text(encoding="utf-8-sig")

    def link(match):
        image, label, dest = match.groups()
        path = posixpath.normpath(posixpath.join(posixpath.dirname(name), dest.split("#")[0]))
        if dest.startswith(("https://", "http://", "#")) or path in FILES:
            return match.group()
        return "" if image else label

    text = re.sub(r"(!?)\[([^]\n]*)\]\(([^)\n]+)\)", link, text)
    return re.sub(r"\n{3,}", "\n\n", text)


def stage(folder):
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise RuntimeError("Stage must be empty")
    catalogue = json.loads((ROOT / "laicp/data/standards.json").read_bytes())
    public = [r for r in catalogue["records"] if r["source"].startswith("NIST ·")]
    private = {r["name"] for r in catalogue["records"] if r not in public}
    if sorted(r["name"] for r in public) != ["NIST SRM 610", "NIST SRM 612"]:
        raise RuntimeError("Unexpected NIST catalogue")
    micro = json.loads((ROOT / "laicp/data/microanalysis.json").read_bytes())
    if sorted(r["name"] for r in micro["records"]) != sorted(MICROANALYSIS):
        raise RuntimeError("Unexpected microanalysis catalogue")
    for name in FILES:
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if name in ("CoreUpdater.exe", "SciSetup.exe"):
            compile_helper(target)
        elif name in (PIN, CORE):
            shutil.copyfile(ROOT / "vendor" / target.name, target)
        elif target.suffix == ".md":
            target.write_text(public_help(name, private), encoding="utf-8")
        else:
            shutil.copyfile(ROOT / name, target)
    if sha(folder / CORE) != CORE_HASH:
        raise RuntimeError("Bundled Core does not match the SHA-256 pin")
    with ZipFile(folder / CORE) as wheel:
        if any("/tests/" in member or "__pycache__" in member or
               not member.startswith(("scientific_core/", f"scientific_core-{CORE_VERSION}.dist-info/"))
               for member in wheel.namelist()):
            raise RuntimeError("Unexpected Core wheel contents")
    # Keep personal Iolite materials alongside the user's local archive, outside Setup.
    name = "laicp/data/standards.json"
    records = {"format": catalogue["format"], "records": public}
    (folder / name).write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
    (folder / "launcher/programdata.flag").write_bytes(b"1")
    if __package__:
        from .layers import stage_layers
    else:
        from layers import stage_layers
    layers = stage_layers(folder, json.loads((folder / "app.json").read_bytes())["version"], MODULES)
    names = sorted([*(f for f in FILES if not f.endswith(".py") or f.startswith(("launcher/", "pcc/"))),
                    *layers, name, "launcher/programdata.flag"])
    if sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()) != names:
        raise RuntimeError("Unexpected file in staged payload")
    return {f: sha(folder / f) for f in names}


def verify(folder):
    options = dict(cwd=folder, check=True, timeout=90,
                   env={**os.environ, "QT_QPA_PLATFORM":"offscreen", "PYTHONUTF8":"1"})
    # The private build interpreter may be in a redirected Windows profile.
    if Path(sys.prefix).name == "env315":
        options["env"]["ABLATE_SCI_ROOT"] = str(Path(sys.prefix).parent)
    subprocess.run([str(folder / 'SciSetup.exe'), '--check'], **options)
    subprocess.run([str(folder / 'Ablate.exe'), '--probe'], **options)
    subprocess.run([sys.executable, "-I", "-B", "launcher/fast_start.py", "--probe"], **options)


def release_files(folder, setup, version):
    """Produce local GitHub release assets. Never contact or modify the repository."""
    catalog = OUTPUT / "launcher" / "updates"
    catalog.mkdir(exist_ok=True, parents=True)
    shell, = (folder / "Shell").glob("ablate_shell-*.whl")
    shutil.copyfile(shell, OUTPUT / shell.name)
    lang, = (folder / "Plugins/lang-ru").glob("ablate_plugin_lang_ru-*.whl")
    shutil.copyfile(lang, OUTPUT / lang.name)
    periodic, = (folder / "Plugins/periodic-table").glob("ablate_plugin_periodic_table-*.whl")
    shutil.copyfile(periodic, OUTPUT / periodic.name)
    base = f"https://github.com/ABKuznetsov/Ablate/releases/download/v{version}/"

    def asset(file):
        return dict(name=file.name, url=base + file.name, size_bytes=file.stat().st_size, sha256=sha(file))

    stamps = dict(app_id="ablate", manifest_version=1,
                  published_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    notes = ["Тепловая карта в меню «Вид», поиск и закрепление команд по Ctrl+Shift+F.",
             "Галерея серии, закрепление сигнала, общая шкала времени для двух или четырёх графиков.",
             "Группы каналов, метки, избранное и выбор измерений для обработки.",
             "Матрица качества, анализ по элементу, проверка расчётов и сравнение ревизий.",
             "Фоновая проверка обновлений с GitHub. Все плагины включены в установщик."]
    app = dict(**stamps, version=version, channel="stable", platform_versions={"windows": version}, summary=notes,
               assets=[dict(platform="windows", type="installer", **asset(setup))])
    layers = dict(**stamps, layers={"shell": dict(version=version, host_api=1, sdk_api=1, summary=notes,
                                                  **asset(shell))})
    layers["layers"]["plugin:periodic-table"] = dict(version=periodic.name.split("-")[1], host_api=1,
            plugin_api=1, summary=["Таблица Менделеева и изотопы CIAAW 2024."], **asset(periodic))
    layers["layers"]["plugin:lang-ru"] = dict(version=lang.name.split("-")[1], host_api=1, plugin_api=1,
                                             summary=["Русский язык интерфейса Ablate."], **asset(lang))
    for name, data in [("ablate_windows.json", app), ("layers.json", layers)]:
        (catalog / name).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Verify without compiling the installer")
    args = parser.parse_args()
    version = json.loads((ROOT / "app.json").read_bytes())["version"]
    if f'#define AppVersion "{version}"' not in (HERE / "Ablate.iss").read_text(encoding="utf-8-sig"):
        raise RuntimeError("Installer version does not match app.json")
    OUTPUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="Ablate files ", dir=OUTPUT) as tmp:
        folder = Path(tmp)
        manifest = stage(folder)
        verify(folder)
        print(f"Allowlist: {len(manifest)} files, {sum((folder / f).stat().st_size for f in manifest)} bytes")
        if args.check:
            return
        sources = []
        # ExtractTemporaryFile reads these before copying the payload.
        bootstrap = {"SciSetup.exe", "requirements.txt", "app.json", "launcher/sci.py", "launcher/fast_start.py", "launcher/rar_support.py"}
        for f in sorted(manifest, key=lambda n: n not in bootstrap):
            rel = Path(f)
            dest = r"{app}" + ("\\" + str(rel.parent) if rel.parent != Path(".") else "")
            sources.append(f'Source: "{{#Payload}}\\{rel}"; DestDir: "{dest}"; Flags: ignoreversion')
        (folder / "payload.iss").write_text("\n".join(sources), encoding="utf-8-sig")
        subprocess.run([str(ISCC), "/Qp", f"/DPayload={folder}", str(HERE / "Ablate.iss")],
                       cwd=HERE, check=True, timeout=120)
        setup = OUTPUT / f"Ablate_Setup_{version}_x64.exe"
        if setup.read_bytes()[:2] != b"MZ" or setup.stat().st_size < 200_000:
            raise RuntimeError("Invalid installer")
        audit = {"installer":setup.name, "sha256":sha(setup), "files":manifest}
        setup.with_suffix(".manifest.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
        archive = setup.with_suffix(".zip")
        with ZipFile(archive, "w", ZIP_DEFLATED, compresslevel=9) as package:
            package.write(setup, setup.name)
        with ZipFile(archive) as package:
            if package.namelist() != [setup.name] or hashlib.sha256(package.read(setup.name)).hexdigest() != audit["sha256"]:
                raise RuntimeError("Installer ZIP verification failed")
        release_files(folder, setup, version)
        print(setup, setup.stat().st_size, audit["sha256"])
        print(archive, archive.stat().st_size, sha(archive))


if __name__ == "__main__":
    main()
