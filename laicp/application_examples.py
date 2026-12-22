"""Executable examples for the public application contract."""
from dataclasses import asdict
import json
from math import isclose

from .frontend import ActionRequest, FrontendCapabilities, validate_parameters


MEMBER = "application-examples.json"
FORMAT = "ablate.application-examples/1"
_FIXTURE = "demo-missing-background"
_MEDIAN = "sdk-demo-median"


def capabilities(commands):
    return FrontendCapabilities(commands["signal_data"]["result"] == "plot",
                                commands["preview_method"]["result"] == "table")


def validate(document, contract):
    """Inspect the examples using the SDK alone, without loading Ablate or running commands."""
    if (document.get("format") != FORMAT or document.get("fixture") != _FIXTURE
            or document.get("language") not in ("en", "ru")
            or document.get("application_version") != contract["application_version"]
            or document.get("api") != contract["api"] or document.get("read_only") is not False):
        raise ValueError("Application example version, fixture or access mode differs from the contract.")
    commands = contract["commands"]
    initial = document["initial"]
    actions = dict(initial["actions"])
    changes = dict(initial["changes"])
    version = initial["version"]
    if (type(version) is not int or version < 1 or not commands.keys() <= actions.keys()
            or changes["capabilities"] != asdict(capabilities(commands)) or type(document["steps"]) is not list):
        raise ValueError("Invalid starting state in the application examples.")

    remaining = set(commands)
    for step in document["steps"]:
        key = step["request"]["command"]
        if key not in remaining:
            raise ValueError(f"Unexpected or repeated example command {key}.")
        remaining.remove(key)
        spec = commands[key]
        request = step["request"]
        response = step["response"]
        if (request.keys() != {"command", "params", "expected_version"} or request["expected_version"] != version
                or not actions[key]["enabled"] or (step["when"], step["permission"]) != (spec["when"], spec["permission"])):
            raise ValueError(f"Example {key} does not satisfy the command's access or starting state.")
        validate_parameters(spec, request["params"], command=key)
        if type(step["events"]) is not list:
            raise ValueError(f"Invalid state events for example {key}.")
        for event in step["events"]:
            version += 1
            if (event["version"] != version or event["changes"].keys() - changes.keys()
                    or event["actions"].keys() - actions.keys()):
                raise ValueError(f"Invalid state transition for example {key}.")
            changes.update(event["changes"])
            actions.update(event["actions"])
        if response.keys() != {"command", "version", "result"} or (response["command"], response["version"]) != (key, version):
            raise ValueError(f"Invalid response for example {key}.")
    if remaining:
        raise ValueError("Missing application examples: " + ", ".join(sorted(remaining)))
    return len(commands)


def _requests(run):
    yield "list_methods", {}
    median = run.last_response["result"][0]["plugin"]
    yield "help_catalog", {"query": "RSD"}
    yield "help_topic", {"target": "uncertainty"}
    yield "select_measurement", {"index": 1}
    yield "create_interval", {"key": "bg", "begin": 0.8, "end": 5.6}
    yield "explain_result", {"target": {"index": 1, "channel": "Sr88", "metric": "rsd"}}
    # Use the actual revision-bound descriptor returned by the preceding request.
    source = run.last_response["result"]["sources"][0]
    yield "result_readings", {"source": source, "offset": 0}
    yield "window_info", {}
    yield "results", {}
    yield "signal_data", {}
    yield "preview_method", {"plugin": median, "method": "background", "channels": ["Sr88"]}
    for key, action in run.application.ui["actions"].items():
        if "report" in action:
            yield key, {}
    yield "copy_intervals", {}
    yield "set_intervals", {"bg": [25, 135], "signal": [210, 800]}
    yield "create_measurement_window", {"index": 7, "key": "signal", "begin": 8.4, "end": 32.0}
    yield "paste_intervals", {}
    yield "change_interval", {"key": "bg", "field": "end", "value": 5.2}
    yield "apply_processing", {"background": "median", "despike": False, "periods": 0}
    yield "set_downhole", {"enabled": True}
    yield "rename_series", {"name": "SDK demo series"}
    yield "rename_measurement", {"name": "SDK demo profile"}
    yield "duplicate_region", {}
    yield "remove_region", {"confirm_links": False}
    yield "undo", {}
    yield "redo", {}
    yield "measurement_info", {"index": 1}
    yield "list_regions", {}
    yield "removal_changes_bindings", {"index": 0}
    yield "configure_measurement", {"index": 1, "kind": "profile", "role": "sample",
                                    "laser": 5.0, "speed": 10.0, "same_kind": False,
                                    "gases": {"plasma": "Ar", "carrier": "He"}}
    yield "set_averaging", {"index": 1, "periods": 3}
    yield "set_exclusions", {"index": 1, "exclusions": [
        {"start": 300, "end": 301, "channels": ["Sr88"], "note": "SDK demo range"}]}
    yield "edit_exclusion", {"index": 1, "position": 0, "span": [303, 305]}
    yield "confirm_intervals", {"indices": [1]}
    yield "set_included", {"indices": [7], "enabled": False}
    yield "move_measurements", {"indices": [8], "destination": "blank"}
    yield "set_blank_window", {"index": 8, "begin": 0.8, "end": 5.6, "anchor": True, "clear_exclusions": True}
    integration = {"groups": {"all": {"bg": [0.8, 5.6], "signal": [8.0, 32.8]}}, "kind": "all"}
    yield "preview_integration", integration
    yield "integrate_measurements", dict(integration, indices=[1])
    yield "preview_drift", {"config": {"background": "robust"}}
    yield "drift_detail", {"config": {"background": "robust"}, "index": 1, "channel": "Sr88"}
    yield "drift_configuration", {}
    yield "apply_drift", {"config": {"background": "robust"}}
    laser = {"log": "name;start_s;end_s\nRM-01;9.0;31.0\n"}
    yield "preview_laser_log", laser
    yield "apply_laser_log", laser
    yield "set_required_analytes", {"channels": ["Sr88"]}
    yield "keep_standard_bindings", {"indices": [1]}
    yield "processing_history", {}
    previous = run.last_response["result"]["selected"]
    yield "name_revision", {"name": "Reviewed SDK series"}
    yield "compare_processing_revisions", {"previous": previous, "unit": "ppm"}
    yield "restore_revision", {"number": previous}
    yield "set_interval_policy", {"protect": True, "limit_spots": True}


class _ExamplePackages:
    """An isolated provider for a data-only recipe and the snapshot's declarative reports."""

    def __init__(self, layouts):
        from hashlib import sha256
        from . import recipes
        from .core_loader import Pin

        self.scientific = {}
        self.details = {key: {"layout": layout} for key, layout in layouts.items()}
        median = _MEDIAN
        for i in range(1, len(layouts)+1):
            if median not in layouts:
                break
            median = f"{_MEDIAN}-{i}"
        self.details[median] = recipes.parse(
            b'{"title":"SDK median background","description":"Demonstration on synthetic traces.",'
            b'"methods":{"background":{"op":"median"}}}')
        self.pins = {key: Pin("1.0.0", sha256(json.dumps(value, sort_keys=True).encode()).hexdigest())
                     for key, value in self.details.items()}

    def ids(self):
        return sorted(self.details)

    def describe(self, key):
        grants = ["ui.layout"] if "layout" in self.details[key] else ["data.background", "method.background", "export.csv"]
        pin = self.pins[key]
        return dict(version=pin.version, api=1, features=grants, default_grants=grants, fingerprint=pin.sha256)

    def verify(self, key):
        return self.pins[key]

    def invoke(self, key, method, _settings, values):
        from .recipes import calculate
        pin = self.verify(key)
        return dict(id=key, version=pin.version, sha256=pin.sha256,
                    value=calculate(self.details[key], method, values)), {}


def _demo(ui, path, language):
    from . import ui_schema
    from .application import Application
    from .extensions import SCHEMA
    from .history import History
    from .plugin_host.controller import Controller
    from .sci_package import valid_id
    from .series import demo_project
    from .session import Session

    layouts = {}
    for key, action in ui["actions"].items():
        report = action.get("report", {})
        if "plugin" not in report or key == ui_schema.SERIES_SUMMARY:
            continue
        name, report_key = report["plugin"], report["key"]
        if not valid_id(name) or key != f"report.{name}.{report_key}":
            raise ValueError(f"Invalid example report action {key}.")
        layout = layouts.setdefault(name, {"version": 1, "reports": {}})
        layout["reports"][report_key] = {"title": action["label"], "columns": report["columns"], "menu": "view"}
    for layout in layouts.values():
        ui_schema.validate_layout(layout)

    demo = demo_project()
    settings = demo.settings
    settings["items"][1].update(bg=[], unmarked=True, included=False, auto=True)
    settings["items"][7].update(signal=[], unmarked=True, included=False, auto=True)
    session = Session(History(demo.raw, settings))
    manager = Controller(SCHEMA, path, _ExamplePackages(layouts))
    with ui_schema.use_layouts(layouts.items()):
        return Application(session=session, language=language, capabilities=capabilities(ui["commands"]),
                           extension_manager=manager)


def _wire(data):
    return json.loads(json.dumps(data, allow_nan=False, ensure_ascii=False))


class _Run:
    def __init__(self, application):
        self.application = application
        self.events = []
        self.last_response = None
        application.subscribe(lambda change: self.events.append(asdict(change)), initial=False)

    def execute(self, request):
        self.events.clear()
        result = self.application.dispatch(ActionRequest(**request))
        self.last_response = _wire(dict(command=request["command"], version=self.application.version, result=result))
        return self.last_response, _wire(self.events)


def create(ui, contract, language):
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from .language import use_builtin

    with TemporaryDirectory(prefix="AblateExamples-") as tmp, use_builtin(language):
        app = _demo(ui, Path(tmp) / "policy.json", language)
        run = _Run(app)
        initial = _wire(asdict(app.snapshot()))
        steps = []
        for key, params in _requests(run):
            spec = contract["commands"][key]
            request = dict(command=key, params=params, expected_version=app.version)
            response, events = run.execute(request)
            steps.append(dict(when=spec["when"], permission=spec["permission"], request=request,
                              response=response, events=events))
    document = dict(format=FORMAT, fixture=_FIXTURE, application_version=contract["application_version"],
                    api=contract["api"], language=language, read_only=False, initial=initial, steps=steps)
    validate(document, contract)
    return document


def _difference(expected, actual):
    """Return the first differing wire path. Allow rounding across CPython versions."""
    if type(expected) is not type(actual):
        return ()
    if type(expected) is dict:
        if expected.keys() != actual.keys():
            return (sorted(expected.keys() ^ actual.keys())[0],)
        for key, value in expected.items():
            other = actual[key]
            if key == "text" and expected.get("kind") == "text" and _same_text_rows(value, other):
                continue
            difference = _difference(value, other)
            if difference is not None:
                return (key, *difference)
        return None
    if type(expected) is list:
        if len(expected) != len(actual):
            return ()
        for i, (value, other) in enumerate(zip(expected, actual)):
            difference = _difference(value, other)
            if difference is not None:
                return (i, *difference)
        return None
    if type(expected) is float:
        return None if isclose(expected, actual, rel_tol=1e-10, abs_tol=1e-9) else ()
    return None if expected == actual else ()


def _same_text_rows(expected, actual):
    # A text frontend retains the same table, serialized as tab-delimited rows.
    if type(expected) is not str or type(actual) is not str:
        return False
    if expected == actual:
        return True
    left, right = expected.splitlines(), actual.splitlines()
    if len(left) != len(right):
        return False
    for expected_row, actual_row in zip(left, right):
        values, others = expected_row.split("\t"), actual_row.split("\t")
        if len(values) != len(others):
            return False
        for value, other in zip(values, others):
            if value != other:
                try:
                    if not isclose(float(value), float(other), rel_tol=1e-10, abs_tol=1e-9):
                        return False
                except ValueError:
                    return False
    return True


def replay(ui, contract, document, *, command=None):
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from . import components
    from .language import use_builtin

    validate(document, contract)
    release = components.RUNNING.get("shell") or components.APP["version"]
    if release != document["application_version"]:
        raise ValueError(f"Examples use Ablate {document['application_version']}. Running {release}.")
    if command is not None and command not in contract["commands"]:
        raise ValueError(f"No application example for {command}.")
    language = document["language"]
    with TemporaryDirectory(prefix="AblateExamples-") as tmp, use_builtin(language):
        app = _demo(ui, Path(tmp) / "policy.json", language)
        run = _Run(app)
        actual = _wire(asdict(app.snapshot()))
        if (difference := _difference(document["initial"], actual)) is not None:
            raise ValueError(f"Initial demo state differs at {list(difference)}.")
        for index, step in enumerate(document["steps"], 1):
            key = step["request"]["command"]
            response, events = run.execute(step["request"])
            for field, actual in (("response", response), ("events", events)):
                if (difference := _difference(step[field], actual)) is not None:
                    raise ValueError(f"Example {key} differs at {field} {list(difference)}.")
            if key == command:
                return dict(ok=True, checked=index, example=dict(step, response=response, events=events))
    return dict(ok=True, checked=len(document["steps"]))

