"""Package all scientific logic and UIs in one pure Python Ablate Shell wheel."""
from base64 import urlsafe_b64encode
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import re
import stat
from zipfile import ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
HOST = frozenset("""__init__ core_loader core_updates core_probe core_manager
                    components component_updates""".split())


def _wheel(version, files):
    base = f"ablate_shell-{version}"
    info = base + ".dist-info/"
    metadata = (f"Metadata-Version: 2.4\nName: ablate-shell\nVersion: {version}\n"
                "Requires-Python: >=3.15,<3.16\nX-Ablate-API: 1\nX-Scientific-Core-API: 1\n"
                "X-Ablate-Qt: 6.12.1\n\n")
    members = files.copy()
    # Shell updates must also work on API 1 hosts predating the Sci RAR helper.
    if "laicp/archive.py" in members:
        members["laicp/rar_support.py"] = (ROOT / "launcher/rar_support.py").read_bytes()
    # Embed trusted SDK sources and recipe examples as data. The installed Shell has
    # neither a checkout nor a separate examples directory.
    sdk = "laicp/plugin_sdk.py"
    if sdk in members:
        import runpy
        scientific_files = runpy.run_path(str(ROOT / sdk))["scientific_files"]
        members[sdk] += b"\n_SCIENTIFIC = " + ascii(scientific_files()).encode("ascii") + b"\n"
        paths = ("laicp/recipes.py", "examples/median_background/build.py",
                 "examples/periodic_table/ablate_plugin_periodic_table.json",
                 "examples/median_background/ablate_plugin_median_bg.json",
                 "examples/hampel_filter/ablate_plugin_hampel_filter.json")
        templates = {Path(path).name: (ROOT / path).read_text(encoding="utf-8") for path in paths}
        members[sdk] += b"\n_EXAMPLES = " + ascii(templates).encode("ascii") + b"\n"
    members[info + "METADATA"] = metadata.encode("ascii")
    members[info + "WHEEL"] = (b"Wheel-Version: 1.0\nGenerator: Ablate\nRoot-Is-Purelib: true\n"
                                b"Tag: py3-none-any\n\n")
    # All path components come from validated identifiers, without CSV metacharacters.
    rows = []
    for path, data in sorted(members.items()):
        digest = urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode("ascii")
        rows.append(f"{path},sha256={digest},{len(data)}\n")
    record = info + "RECORD"
    members[record] = ("".join(rows) + record + ",,\n").encode("ascii")
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        # Fixed permissions, epoch and uncompressed bytes also avoid zlib variability.
        for path, data in members.items():
            entry = ZipInfo(path, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(entry, data)
    return base + "-py3-none-any.whl", output.getvalue()


def _staging_root(folder):
    folder = folder.resolve(strict=True)
    excluded = ("installer", ".git", "tests", "tools", "pyproject.toml")
    flag = folder / "launcher" / "programdata.flag"
    if (folder == ROOT or any(os.path.lexists(folder / path) for path in excluded)
            or not flag.is_file() or flag.resolve() != flag):
        raise ValueError("Expected an isolated installer staging directory.")
    for directory in ("laicp", "Shell"):
        path = folder / directory
        if os.path.lexists(path) and (not path.is_dir() or path.resolve() != path):
            raise ValueError(f"Invalid staged directory: {directory}")
    return folder


def stage_layers(folder: Path, version: str, modules: list[str]) -> list[str]:
    """Return only the relative host and wheel paths for the installer manifest."""
    folder = _staging_root(folder)
    if not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", version):
        raise ValueError("Invalid component version.")
    if (not modules or len(modules) != len(set(modules))
            or any(not re.fullmatch(r"[a-z][a-z0-9_]*|__init__", name) for name in modules)):
        raise ValueError("Expected distinct, flat Python module names.")
    host = [f"laicp/{module}.py" for module in modules if module in HOST]
    sources = ["app.py", *(f"laicp/{module}.py" for module in sorted(modules) if module not in HOST)]
    for name in [*host, *sources]:
        path = folder / name
        if not path.is_file() or path.resolve() != path or path.stat().st_nlink != 1:
            raise ValueError(f"Expected a staged file copy: {name}")

    filename, payload = _wheel(version, {path: (folder / path).read_bytes() for path in sources})
    products = {f"Shell/{filename}": payload,
                "Shell/bundled.txt": f"{version} {sha256(payload).hexdigest()}\n".encode("ascii")}
    if any(os.path.lexists(folder / path) for path in products):
        raise FileExistsError("Staged component output already exists.")
    for path, data in products.items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(data)
    # Only the named staging copies are removed, after the wheel and its pin exist.
    for path in sources:
        (folder / path).unlink()
    return sorted([*host, *products])
