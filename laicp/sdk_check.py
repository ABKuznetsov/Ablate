"""Verify an unpacked Ablate SDK with the Python standard library."""
import argparse
import ast
import csv
from email.parser import BytesParser
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re
import sys
import tomllib
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED
import zlib

if __package__:
    from . import application_contract, application_examples, frontend, recipes, wheel_record
else:
    # Resolve bundled validators beside this trusted entry point, never from the target kit.
    sys.path.append(str(Path(__file__).resolve().parent))
    from _ablate_sdk import application_contract, application_examples, frontend, recipes, wheel_record


FORMAT = "ablate.sdk-verification/1"
INVENTORY = "sdk-files.json"
_LIMIT = 8 * 1024**2
_JSON = ("project.json", "environment.json", "interface.json", "application-contract.json", "state-schema.json")
_COMMON = ("README.md", "AI_PROMPT.md", "verify_sdk.py", "_ablate_sdk/__init__.py", application_examples.MEMBER,
           *("_ablate_sdk/" + name + ".py" for name in
             ("application_contract", "application_examples", "frontend", "recipes", "ui_schema", "wheel_record")))
_SCI_TOOLS = tuple("Scientific/" + name + ".py" for name in
                   ("__init__", "sci_builder", "sci_contracts", "sci_package", "sci_trust"))
_DATA_KINDS = {"processing", "guide", "layout", "shell"}
_IDENTIFIER = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
_VERSION = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")


class _Issue(ValueError):
    def __init__(self, code, message, path=()):
        super().__init__(message)
        self.code, self.path = code, tuple(path)


def _require(condition, message, *path, code="invalid_document"):
    if not condition:
        raise _Issue(code, message, path)


def _names(values):
    return type(values) is list and all(type(value) is str and value for value in values) and len(values) == len(set(values))


def _identifier(name):
    return type(name) is str and len(name) <= 48 and _IDENTIFIER.fullmatch(name)


def _version(version):
    return type(version) is str and len(version) <= 24 and _VERSION.fullmatch(version)


def _relative(name):
    if (type(name) is not str or not re.fullmatch(r"[a-zA-Z0-9_./-]{1,250}", name)
            or any(part in ("", ".", "..") for part in name.split("/"))):
        raise _Issue("invalid_path", "Expected a relative SDK member path.")
    relative = PurePosixPath(name)
    if relative.is_absolute():
        raise _Issue("invalid_path", "Expected a relative SDK member path.")
    return relative


def _mismatch(expected, actual):
    """Return one differing JSON path, or None for a type-exact match."""
    if type(expected) is not type(actual):
        return ()
    if isinstance(expected, dict):
        if missing := expected.keys() ^ actual.keys():
            return (sorted(missing)[0],)
        for key in expected:
            difference = _mismatch(expected[key], actual[key])
            if difference is not None:
                return (key, *difference)
        return None
    if isinstance(expected, list):
        if len(expected) != len(actual):
            return ()
        for index, (left, right) in enumerate(zip(expected, actual)):
            difference = _mismatch(left, right)
            if difference is not None:
                return (index, *difference)
        return None
    return None if expected == actual else ()


def _same(expected, actual, message, *, code="contract_mismatch"):
    difference = _mismatch(expected, actual)
    if difference is not None:
        raise _Issue(code, message, difference)


class _Check:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.issues = []
        self.checked = dict(files=0, packages=0, application_examples=0, scientific_examples=0, recipe_examples=0, wheels=0)
        self.files = None
        self.edition = None
        self.release = None

    def step(self, path, operation, *args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except _Issue as exc:
            self.issues.append(dict(severity="error", code=exc.code, path=[path, *exc.path], message=str(exc)))
        except (ValueError, TypeError, KeyError, IndexError, OSError, BadZipFile, EOFError,
                csv.Error, zlib.error, NotImplementedError, RecursionError, OverflowError, ImportError) as exc:
            self.issues.append(dict(severity="error", code="validation_failed", path=[path], message=str(exc)))
        return None

    def member(self, name):
        target = self.root.joinpath(*_relative(name).parts)
        _require(target == target.resolve(), "The member resolves outside its declared location.",
                 code="invalid_path")
        _require(target.is_file(), "Required SDK file is missing.", code="missing_file")
        return target

    def read(self, name):
        if self.files is not None:
            _require(name in self.files, "Required file is absent from the SDK inventory.", name, code="missing_file")
        target = self.member(name)
        with target.open("rb") as stream:
            data = stream.read(_LIMIT+1)
        _require(0 < len(data) <= _LIMIT, "SDK member is empty or exceeds the size limit.", code="invalid_size")
        return data

    def json(self, name):
        data = recipes._decode(self.read(name), _LIMIT)
        json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
        _require(type(data) is dict, "Expected a JSON object.", code="invalid_document")
        return data

    def inventory(self):
        doc = self.json(INVENTORY)
        _require(doc.get("format") == "ablate.sdk-files/1", "Unknown SDK inventory format.", "format")
        edition, names = doc.get("edition"), doc.get("files")
        _require(edition in ("zip", "txt"), "Unknown SDK edition.", "edition")
        _require(_names(names) and 1 <= len(names) <= 512 and INVENTORY not in names,
                 "Expected unique SDK member names.", "files")
        for name in names:
            _relative(name)
        self.edition, self.files = edition, set(names)
        for name in sorted(self.files | set(_JSON) | set(_COMMON)):
            if self.step(name, self.read, name) is not None:
                self.checked["files"] += 1

    def environment(self, project, env, ui):
        _require(project.get("format") == "ablate.plugin-authoring/1", "Unknown project format.", "project.json", "format")
        _require(env.get("format") == "ablate.authoring-environment/1",
                 "Unknown environment format.", "environment.json", "format")
        release = env.get("ablate")
        _require(_version(release) and project.get("ablate") == release,
                 "Ablate version differs between project and environment.", "ablate", code="version_mismatch")
        self.release = release
        for key, value in (("application_api", frontend.API_VERSION), ("plugin_api", 1)):
            _require(all(type(d.get(key)) is int and d[key] == value for d in (project, env)),
                     "Unsupported or inconsistent API version.", key, code="version_mismatch")
        _require(_names(env.get("layout_plugins")) and env["layout_plugins"] == ui["layouts"],
                 "Active layouts differ between environment and interface.", "layout_plugins", code="contract_mismatch")

    def registry(self, ui):
        kinds = ui["commands"]
        _require(type(kinds) is dict and type(ui["actions"]) is dict,
                 "Expected the active action and command registries.")
        _same(frontend.PARAMETER_TYPES, ui["types"], "Parameter types differ from the shipped Application API.")
        caps = frontend.FrontendCapabilities(kinds["signal_data"]["result"] == "plot",
                                             kinds["preview_method"]["result"] == "table")
        from copy import deepcopy
        actions = deepcopy(ui["actions"])
        commands = caps.adapt_commands(frontend.catalogue(actions))
        _same(commands, kinds, "Commands differ from the shipped Application API.")
        _same(actions, ui["actions"], "Action bindings differ from the registered commands.")

    def packages(self, project, env):
        packages = project.get("packages")
        _require(type(packages) is list and bool(packages), "No package descriptions found.", "packages")
        seen = set()
        for i, package in enumerate(packages):
            path = f"project.json#/packages/{i}"
            identifier = package.get("id") if type(package) is dict else None
            if (not _identifier(identifier) or identifier in seen or not _names(package.get("features"))
                    or not package["features"] or not _names(package.get("permissions"))
                    or type(package.get("kind")) is not str):
                self.step(path, _require, False, "Invalid or duplicate package description.", code="invalid_package")
                continue
            seen.add(identifier)
            scientific = package["kind"] not in _DATA_KINDS
            folder = ("Scientific/" if scientific else "desktop_plugins/") + identifier
            if package.get("folder") != folder:
                self.step(path, _require, False, "Package path does not match the identifier.", code="invalid_path")
                continue
            before = len(self.issues)
            if scientific:
                self.step(folder, self.scientific, package, folder)
            else:
                self.step(folder, self.data_package, package, folder, env)
            if before == len(self.issues):
                self.checked["packages"] += 1

    def scientific(self, package, folder):
        for tool in _SCI_TOOLS:
            self.read(tool)
        if __package__:
            from . import sci_package as science
        else:
            from Scientific import sci_package as science

        names = {name: self.read(folder + "/" + name) for name in science.FILES}
        manifest = science.validate_manifest(science.decode(names["manifest.json"]))
        _require(manifest["id"] == package["id"] and manifest["method"] == package["kind"]
                 and sorted(manifest["permissions"]) == sorted(package["permissions"])
                 and package["features"] == [manifest["method"]],
                 "Scientific manifest differs from the selected package.", "manifest.json", code="contract_mismatch")
        entry = science.ENTRY[manifest["execution"]]
        names[entry] = self.read(folder + "/" + entry)
        _, _, _, examples, runtime = science.validate_files(names)
        if manifest["execution"] == "python":
            try:
                ast.parse(runtime, filename=folder + "/" + entry)
            except SyntaxError as exc:
                raise _Issue("invalid_source", exc.msg, (entry, exc.lineno or 0)) from exc
        self.checked["scientific_examples"] += len(examples)

    def data_package(self, package, folder, env):
        kind = package["kind"]
        raw = self.read(folder + "/plugin.json")
        recipe = recipes.parse(raw)
        recipes.validate_shell_id(package["id"], recipe)
        operation = "methods" if kind == "processing" else kind
        _require(operation in recipe, "Recipe type differs from the selected package.", "plugin.json", code="contract_mismatch")
        release = self.json(folder + "/update.json")
        _require(release.get("id") == package["id"] and release.get("name") == recipe["title"]
                 and _version(release.get("version")) and release.get("host") == env.get("ablate"),
                 "Recipe version, host or identity does not match the SDK.", "update.json", code="version_mismatch")
        if kind == "processing":
            self.processing(package, recipe, folder)
        elif kind == "layout":
            self.json(folder + "/layout-contract.json")
        elif kind == "guide":
            _same(sorted(recipes.GUIDE_STEPS), recipes._decode(self.read(folder + "/guide-steps.json"), _LIMIT),
                  "Guide step identifiers differ from the shipped validator.")
        elif kind == "shell":
            self.renderer(package["id"])
        if self.edition == "zip":
            self.wheel(package["id"], release["version"], raw, kind if kind != "processing" else ",".join(recipe["methods"]))

    def processing(self, package, recipe, folder):
        cases = recipes._decode(self.read(folder + "/examples.json"), _LIMIT)
        expected = set(recipe["methods"])
        _require(expected == set(package["features"]) and type(cases) is list and len(cases) == len(expected),
                 "Expected a fixture for each selected processing method.", "examples.json")
        for index, case in enumerate(cases):
            _require(type(case) is dict and case.keys() == {"method", "values", "expected"}
                     and type(case["method"]) is str and case["method"] in expected,
                     "Unknown or duplicate processing fixture.", "examples.json", index)
            expected.remove(case["method"])
            result = recipes.calculate(recipe, case["method"], case["values"])
            value = case["expected"]
            if type(result) is list:
                matches = type(value) is list and all(type(v) in (int, float) for v in value) and result == value
            else:
                matches = type(value) in (int, float) and result == value
            _require(matches, "Expected result differs from the declarative recipe.",
                     "examples.json", index, "expected", code="example_mismatch")
        self.checked["recipe_examples"] += len(cases)

    def renderer(self, identifier):
        meta = tomllib.loads(self.read("renderer/pyproject.toml").decode("utf-8"))
        module = identifier.replace("-", "_") + "_renderer"
        entries = meta.get("project", {}).get("entry-points", {}).get("ablate.desktop.v1", {})
        _require(entries == {identifier: module + ":launch"}, "Frontend entry point differs from the package ID.",
                 "renderer/pyproject.toml", code="contract_mismatch")
        path = f"renderer/{module}.py"
        try:
            ast.parse(self.read(path), filename=path)
        except SyntaxError as exc:
            raise _Issue("invalid_source", exc.msg, (path, exc.lineno or 0)) from exc

    def wheel(self, identifier, version, raw, operation):
        module = "ablate_plugin_" + identifier.replace("-", "_")
        prefix = f"{module}-{version}"
        file = "dist/" + prefix + "-py3-none-any.whl"
        with ZipFile(BytesIO(self.read(file))) as archive:
            entries = archive.infolist()
            info = prefix + ".dist-info/"
            recipe = module + ".json"
            record = info + "RECORD"
            members = {entry.filename: entry for entry in entries}
            _require(len(entries) == len(members) == 4 and sum(e.file_size for e in entries) <= _LIMIT
                     and all(e.filename == e.orig_filename and not e.flag_bits & 1
                             and e.compress_type in (ZIP_STORED, ZIP_DEFLATED) for e in entries)
                     and members.keys() == {recipe, info+"METADATA", info+"WHEEL", record},
                     "Unexpected files or unsupported ZIP entries in a data wheel.", file, code="invalid_wheel")
            wheel_record.verify_record(archive, members, record)
            meta = BytesParser().parsebytes(archive.read(info + "METADATA"), headersonly=True)
            tags = BytesParser().parsebytes(archive.read(info + "WHEEL"), headersonly=True)
            expected = {"Name": module.replace("_", "-"), "Version": version, "X-Ablate-API": "1",
                        "X-Ablate-Plugin-API": "1", "X-Ablate-Operation": operation}
            _require(not meta.defects and not tags.defects and all(meta.get_all(k) == [v] for k, v in expected.items())
                     and tags.get_all("Tag") == ["py3-none-any"] and tags.get_all("Wheel-Version") == ["1.0"]
                     and tags.get_all("Root-Is-Purelib") == ["true"] and "Requires-Dist" not in meta,
                     "Wheel metadata differs from the SDK package.", file, code="version_mismatch")
            _require(archive.read(recipe) == raw, "The packaged recipe differs from its SDK source.",
                     file, code="wheel_recipe_mismatch")
        self.checked["wheels"] += 1

    def run(self):
        self.step(INVENTORY, self.inventory)
        project, env, interface, contract, state = (self.step(name, self.json, name) for name in _JSON)
        if interface is not None:
            ui = self.step("interface.json", lambda: interface["children"][0]["ui"])
            if ui is not None:
                self.step("interface.json", self.registry, ui)
                if project is not None and env is not None:
                    self.step("project.json/environment.json", self.environment, project, env, ui)
                if self.release and contract is not None and state is not None:
                    docs = self.step("interface.json", application_contract.documents, ui, frontend.API_VERSION, self.release)
                    if docs is not None:
                        self.step("application-contract.json", _same, docs[0], contract,
                                  "Application contract differs from the active interface.")
                        self.step("state-schema.json", _same, docs[1], state,
                                  "State schema differs from the active interface.")
                        member = application_examples.MEMBER
                        examples = self.step(member, self.json, member)
                        if examples is not None:
                            count = self.step(member, application_examples.validate, examples, docs[0])
                            if count is not None:
                                self.checked["application_examples"] = count
        if project is not None and env is not None and self.edition is not None:
            self.step("project.json", self.packages, project, env)
        return dict(format=FORMAT, ok=not self.issues, ablate=self.release, checked=self.checked, issues=self.issues)


def verify(directory):
    """Inspect the toolkit, schemas, recipes, wheels and declared scientific fixtures."""
    return _Check(directory).run()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--json", action="store_true", help="Emit a machine-readable validation report.")
    options = parser.parse_args(argv)
    result = verify(options.directory)
    if options.json:
        print(json.dumps(result, indent=2))
    else:
        for issue in result["issues"]:
            path = "/".join(map(str, issue["path"]))
            print(f"{issue['code']} [{path}] {issue['message']}")
        counts = result["checked"]
        print("SDK verified" if result["ok"] else "SDK verification failed")
        print(f"{counts['files']} files, {counts['packages']} packages, "
              f"{counts['application_examples']} command examples, "
              f"{counts['recipe_examples']} recipe examples, "
              f"{counts['scientific_examples']} scientific fixtures, {counts['wheels']} wheels")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

