"""Prepare an Ablate source checkout using its pinned PyPI and GitHub wheels.

Run python -IBS prepare.py at the root of the checkout. This does not install
the program or Sci. The Shell wheel supplies SDK text templates only.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent


def core():
    from laicp import core_updates
    from laicp.core_loader import read_pins, wheel_name
    vendor = ROOT / "vendor"
    pin, = read_pins(vendor / "core-bundled.txt")
    path = pin.path(vendor)
    if path.exists():
        pin.verify(vendor)
        return
    url = f"https://pypi.org/pypi/scientific-core/{pin.version}/json"
    doc = json.loads(core_updates._get(url, 4 * 1024**2))
    match, = [f for f in doc["urls"] if f["filename"] == wheel_name(pin.version)
              and f["digests"]["sha256"] == pin.sha256 and not f.get("yanked")]
    release = core_updates.Release(pin.version, pin.sha256, match["url"], match["size"])
    payload = core_updates.download(release)
    with tempfile.TemporaryDirectory(dir=vendor) as tmp:
        staged = Path(tmp) / path.name
        staged.write_bytes(payload)
        pin.verify(Path(tmp))
        staged.rename(path)


def layers():
    from laicp import components, component_updates as updates, plugin_sdk
    catalog = json.loads((ROOT / "launcher/updates/layers.json").read_text(encoding="utf-8-sig"))
    if catalog.get("app_id") != "ablate":
        raise ValueError("Invalid Ablate component catalogue")
    asset = updates._layer_asset("shell", updates._layers(catalog)["shell"])
    folder = ROOT / "vendor"
    if folder.resolve() != folder:
        raise ValueError(f"Unexpected component directory: {folder}")
    target = folder / asset.name
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        candidate = target if target.exists() else updates.download(asset, Path(tmp))
        if candidate.stat().st_size != asset.size_bytes:
            raise ValueError(f"Invalid file size: {asset.name}")
        components.inspect("shell", candidate, asset.sha256)
        if candidate != target:
            candidate.rename(target)
        plugin_sdk._release_templates()
    print("Verified", asset.name)
    from scripts.build_plugin_catalog import build
    for row in build(check=True):
        print("Verified", row["file"])


def windows_launchers(destination=ROOT, *, include_updater=False):
    compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    source = ROOT / "launcher/windows"
    environment = (source / "SciEnvironment.cs",)
    launchers = [
        ("Launcher", "Ablate", (), environment),
        ("SciSetup", "SciSetup", ("System.Drawing", "System.IO.Compression"), environment),
    ]
    if include_updater:
        launchers.append(("CoreUpdater", "CoreUpdater", ("System.Web.Extensions",), ()))
    for src, name, extra, shared in launchers:
        with tempfile.TemporaryDirectory(dir=destination) as tmp:
            target = Path(tmp) / (name + ".exe")
            subprocess.run([str(compiler), "/nologo", "/target:winexe", "/platform:x64",
                            "/optimize+", "/codepage:65001", "/reference:System.Windows.Forms.dll",
                            *[f"/reference:{ref}.dll" for ref in extra],
                            f"/win32icon:{ROOT / 'icon.ico'}", f"/out:{target}", str(source / (src + ".cs")),
                            *map(str, shared)],
                           cwd=ROOT, timeout=60, check=True)
            target.replace(destination / target.name)


def prepare():
    if not (ROOT / "app.json").is_file() or (ROOT / "launcher/programdata.flag").exists():
        raise ValueError("Run prepare.py from the root of a source checkout.")
    sys.path.insert(0, str(ROOT))
    core()
    layers()
    if os.name == "nt":
        windows_launchers()
    print("Ablate source checkout ready.")


if __name__ == "__main__":
    prepare()
