"""Build the SDK's own Windows console example locally and sign an offline trial."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import os
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
if __package__:
    from laicp import sci_package as pkg
else:
    SDK = HERE.parent if (HERE.parent / "sci_package.py").is_file() else HERE.parents[1] / "laicp"
    sys.path.insert(0, str(SDK))
    import sci_package as pkg


def build(dest):
    compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    package = dest / "mean-trial.sciplugin"
    license_file = dest / "mean-trial.license"
    if package.exists() or license_file.exists():
        raise FileExistsError("Use a new folder for the demo.")
    with tempfile.TemporaryDirectory() as temp:
        key = Path(temp) / "demo.key"
        pkg.trust.generate(key)
        plugin = Path(temp) / "sample"
        (plugin / "runtime").mkdir(parents=True)
        (plugin / "validation").mkdir()
        subprocess.run([str(compiler), "/nologo", "/target:exe", "/platform:x64", "/optimize+",
                        "/reference:System.Web.Extensions.dll", "/out:runtime/main.exe", str(HERE / "Mean.cs")],
                       check=True, cwd=plugin, timeout=60)
        passport = dict(author="Ablate SDK", organization="Ablate", algorithm_version="1.0.0",
                        purpose="Demonstrate signed licensing with a compiled method.",
                        inputs="Only background samples and their times", outputs="A constant arithmetic mean",
                        units="Time in seconds, intensity in CPS", applicability="Stable background",
                        limitations="Sensitive to outliers and drift. Demonstration only.")
        manifest = dict(format="ablate.scientific/1", id="mean-trial", version="1.0.0",
                        title="Mean background · SDK trial", execution="native", platform="win-x64",
                        distribution="protected", license="trial", requires_license=True, method="background",
                        scope="background", passport=passport, permissions=["data.background",
                        "method.background", "project.apply", "export.csv", "ui.menu"])
        case = dict(name="Three samples", parameters={}, expected=4, atol=1e-9,
                    input=dict(time_s=[0, 0.5, 1], cps=[0, 3, 9], background=[0, 2]))
        for name, data in {"manifest.json":manifest, "parameters.json":{}, "ui.json":{},
                           "validation/examples.json":[case]}.items():
            (plugin / name).write_bytes(pkg.encode(data))
        (plugin / "LICENSE").write_text("Free 30-day demonstration. No warranty.", encoding="utf-8")
        (plugin / "README.md").write_text("Arithmetic mean of background samples in CPS. Requires Windows x64 "
                                           "and .NET Framework 4. For testing the SDK only.", encoding="utf-8")
        blob = pkg.build(plugin, key)
        obj = pkg.parse(blob)
        expires = (datetime.now(timezone.utc).date() + timedelta(days=29)).isoformat()
        license_blob = pkg.trust.issue_license(key, "mean-trial", "trial", "SDK example", expires)
        with package.open("xb") as f:
            f.write(blob)
        with license_file.open("xb") as f:
            f.write(license_blob)
        return obj, expires


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("python build.py NEW_OUTPUT_DIRECTORY")
    obj, expires = build(sys.argv[1])
    print("Fingerprint", obj.fingerprint)
    print("Valid through", expires, "UTC")
