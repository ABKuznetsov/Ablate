"""Restore build inputs for a source checkout. Runtime Sci is managed separately."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def core():
    sys.path.insert(0, str(ROOT))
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


def prepare():
    core()
    for module in ("locale_pack", "periodic_pack"):
        subprocess.run([sys.executable, "-IBS", str(ROOT / "installer" / (module + ".py"))],
                       cwd=ROOT, check=True)
    if os.name == "nt":
        from installer.build import compile_helper
        compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        subprocess.run([str(compiler), "/nologo", "/target:winexe", "/optimize+", "/codepage:65001",
                        "/reference:System.Windows.Forms.dll", f"/win32icon:{ROOT / 'icon.ico'}",
                        f"/out:{ROOT / 'Ablate.exe'}", str(ROOT / "tools/Launcher.cs")], cwd=ROOT, check=True)
        compile_helper(ROOT / "SciSetup.exe")


if __name__ == "__main__":
    prepare()
