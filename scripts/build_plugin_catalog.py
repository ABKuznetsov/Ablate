"""Build the public GitHub index offline. Inspect package data without importing plugins."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from zipfile import ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from laicp import components, plugin_repositories as repos, qt_plugin, recipe_wheel, recipes, sci_package, sci_store


def encode(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()


def inspect(folder, source):
    path = folder / "update.json"
    if folder.is_symlink() or path.is_symlink() or path.stat().st_size > 8192:
        raise ValueError(f"Invalid metadata path or size: {path}")
    info = sci_package.decode(path.read_bytes())
    if not isinstance(info, dict) or set(info) - {"id", "version", "name", "summary", "host", "catalog"}:
        raise ValueError(f"Invalid metadata: {path}")
    ident = info["id"]
    if not sci_package.valid_id(ident) or folder.name != ident:
        raise ValueError(f"Wrong plugin directory: {folder}")
    files = [p for p in folder.iterdir() if p.suffix in (".whl", ".sciplugin") or p.name == "plugin.json"]
    if len(files) != 1 or files[0].is_symlink() or not files[0].is_file():
        raise ValueError(f"Expected one plugin.json, .whl or .sciplugin in {folder}")
    package, = files
    maximum = {".sciplugin": sci_package.MAX_PACKAGE, ".whl": components.MAX_BYTES, ".json": recipes.MAX_LANGUAGE_BYTES}
    if package.stat().st_size > maximum[package.suffix]:
        raise ValueError(f"Package too large: {package}")
    data = package.read_bytes()
    info["catalog"] = source
    row = dict(info, host_api=1, plugin_api=1,
               url=source.removesuffix("catalog.json") + ident + "/" + package.name)
    filename = package.name
    if package.name == "plugin.json":
        row["recipe_size"] = len(data)
        filename, data, _ = recipe_wheel.build("plugin:" + ident, info["version"], data)
    elif package.suffix == ".sciplugin":
        obj = sci_package.parse(data)
        if (obj.manifest["id"], obj.version) != (ident, info["version"]):
            raise ValueError(f"Wrong package identity: {package}")
        row["signer_sha256"] = obj.fingerprint
    else:
        components.inspect("plugin:" + ident, package, sha256(data).hexdigest())
    row.update(format=Path(filename).suffix[1:], file=filename, size=len(data), sha256=sha256(data).hexdigest())
    repos.release(row, source)
    return info, row


def qt_archive(folder, info):
    """Only the official Qt tree is executable. Ignore caches and development files."""
    if folder.is_symlink() or info.get("host") != qt_plugin.host_version():
        raise ValueError("Qt must target the current Ablate host.")
    files = {"update.json": encode(info)}
    for path in [folder / "plugin.json", *sorted(folder.glob("apps/**/*.py")), *sorted(folder.glob("ui/**/*.py"))]:
        name = path.relative_to(folder).as_posix()
        if path.resolve() != folder.resolve() / name or not path.is_file():
            raise ValueError(f"Unexpected Qt file: {name}")
        files[name] = path.read_bytes()
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for name, data in sorted(files.items()):
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)
    blob = output.getvalue()
    qt_plugin.validate(blob, info["version"], info["host"])
    return blob


def build(root=ROOT, repository=repos.OFFICIAL, *, check=False, qt_version=None):
    source = repos.catalog_url(repository)
    base = Path(root) / "desktop_plugins"
    if base.is_symlink() or not base.is_dir():
        raise ValueError(f"Expected a desktop_plugins directory: {base}")
    if qt_version is not None and (check or source != repos.OFFICIAL or not (base / "qt").is_dir()):
        raise ValueError("--qt-version requires the official Qt source tree and cannot be combined with --check.")
    target = base / "catalog.json"
    old = {}
    if target.is_file() and not target.is_symlink():
        previous = json.loads(target.read_bytes())
        if previous.get("catalog") == source:
            old = {item["id"]: item for item in previous["releases"]}
            if "bundled_qt" in previous:
                old[qt_plugin.ID] = previous["bundled_qt"]
    rows, output = [], {}
    for folder in sorted(base.iterdir()):
        if not folder.is_dir() or folder.name.startswith((".", "_")):
            continue
        if folder.name == "qt":
            if source != repos.OFFICIAL:
                raise ValueError("The Qt desktop can only be released by the official repository.")
            info = sci_package.decode((folder / "update.json").read_bytes())
            if qt_version is not None:
                if components.version_key(qt_version) <= components.version_key(info["version"]):
                    raise ValueError("Increase the Qt plugin version.")
                info["version"] = qt_version
            prior = old.get(qt_plugin.ID)
            if prior and components.version_key(prior["version"]) < components.version_key(info["version"]):
                asset, _ = repos.release(prior, source)
                history = dict(qt_plugin.approval_history(info, info["version"]))
                history[asset.version] = asset.sha256
                info["approval_history"] = history
            package = qt_archive(folder, info)
            row = dict({key: value for key, value in info.items() if key != "approval_history"},
                       format="qt", file="plugin.zip", host_api=1, plugin_api=1,
                       url=source.removesuffix("catalog.json") + "qt/plugin.zip",
                       size=len(package), sha256=sha256(package).hexdigest())
            repos.release(row, source)
            output[folder / "plugin.zip"] = package
        else:
            info, row = inspect(folder, source)
        prior = old.get(row["id"])
        if prior and (components.version_key(row["version"]) < components.version_key(prior["version"])
                      or (row["version"] == prior["version"] and row["sha256"] != prior["sha256"])):
            raise ValueError(f"Increase the version before replacing {row['id']}.")
        rows.append(row)
        output[folder / "update.json"] = encode(info)
    catalog = dict(schema=1, app_id="ablate", catalog=source, releases=[])
    for row in rows:
        # Original 0.8.5 hosts only check the version string and lack the
        # shared services required by the new desktop. Ship it with the host.
        if row["id"] == qt_plugin.ID and row["host"] == "0.8.5":
            catalog["bundled_qt"] = row
        else:
            catalog["releases"].append(row)
    output[target] = encode(catalog)
    repos.parse_catalog(output[target], source, include_bundled_qt=True)
    for path, data in output.items():
        if path.is_file() and path.read_bytes() == data:
            continue
        if check:
            raise ValueError(f"Out of date: {path}")
        sci_store._write(path, data)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--repository", default=repos.OFFICIAL)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--qt-version", help="Publish a new executable Qt plugin for the current host.")
    args = parser.parse_args()
    print(f"{len(build(args.root, args.repository, check=args.check, qt_version=args.qt_version))} plugins")
