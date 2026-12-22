"""Portable JSON Schema generated from the active command catalogue."""
from copy import deepcopy

from .frontend import ACTION_ERRORS, PARAMETER_TYPES

_DRAFT = "https://json-schema.org/draft/2020-12/schema"
_STRING = {"type": "string"}
_NUMBER = {"type": "number"}
_NULL_NUMBER = {"type": ["number", "null"]}
_INDEX = {"type": "integer", "minimum": 0}
_REVISION = {"type": "string", "minLength": 1}
_VERSION = {"type": "integer", "minimum": 1}
_BOOL = {"type": "boolean"}
_SCALAR = {"type": ["string", "number", "boolean", "null"]}

CONDITIONS = {
    "always": "Available with an empty project.",
    "data": "A measurement is selected.",
    "marked": "The selected measurement is marked.",
    "marked_sample": "The selected measurement is marked and is not an instrument blank.",
    "editable": "The selected measurement supports intervals and its boundaries are unlocked.",
    "missing_interval": "The selected measurement is editable, unmarked and missing a window.",
    "paste": "The intervals are editable and the clipboard contains copied intervals.",
    "multiple": "The project has more than one measurement.",
    "undo": "The project has an edit that can be undone.",
    "redo": "The project has an edit that can be redone.",
}


def _array(items, **constraints):
    return {"type": "array", "items": items, **constraints}


def _object(properties, *, required=None, extra=False):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties if required is None else required),
        "additionalProperties": extra,
    }


def _mapping(values):
    return {"type": "object", "additionalProperties": values}


def _ref(name):
    key = name.replace("~", "~0").replace("/", "~1")
    return {"$ref": f"#/$defs/{key}"}


def _windows(window):
    return _object({"bg": window, "signal": window}, required=())


def _window():
    return _object({"start": _NUMBER, "end": _NUMBER, "duration": _NUMBER,
                    "count": {"type": "integer", "minimum": 2}})


def _envelope(changes, actions):
    return _object({"version": _VERSION, "changes": changes, "actions": actions})


def _interval_policy():
    return _object({"protect": _BOOL, "limit_spots": _BOOL})


def _measurement():
    bounds = _array(_INDEX, maxItems=2)
    return _object({
        "index": _INDEX, "name": _STRING, "kind": _STRING, "role": _STRING, "group": _STRING,
        "source": _STRING, "marked": _BOOL, "included": _BOOL, "automatic": _BOOL, "locked": _BOOL,
        "instrument": _STRING, "acquired": _STRING,
        "gases": _object({"plasma": _STRING, "carrier": _STRING}, required=()),
        "periods": _INDEX, "laser": _NULL_NUMBER, "speed": _NULL_NUMBER, "blank_anchor": _BOOL,
        "background": bounds, "signal": bounds, "exclusions": PARAMETER_TYPES["exclusions"],
    })


def _state_definitions(action_ids):
    fields = {
        "project": _VERSION,
        "name": _STRING,
        "revision": _REVISION,
        "count": _INDEX,
        "index": {"type": ["integer", "null"], "minimum": 0},
        "copied": _BOOL,
        "channels": _array(_STRING, uniqueItems=True),
        "windows": _ref("windows"),
        "measurement": {"anyOf": [_ref("measurement"), {"type": "null"}]},
        "interval_policy": _ref("interval_policy"),
        "capabilities": _ref("capabilities"),
    }
    action_map = {**_mapping(_ref("action_availability")), "propertyNames": {"enum": sorted(action_ids)}}
    return {
        "snapshot": _envelope(_ref("state"), _ref("all_actions")),
        "patch": _envelope(_ref("changes"), _ref("changed_actions")),
        "state": _object(fields),
        "changes": _object(fields, required=()),
        "all_actions": {**action_map, "required": sorted(action_ids)},
        "changed_actions": action_map,
        "action_availability": _object({"enabled": _BOOL, "visible": _BOOL}),
        "capabilities": _object({"plots": _BOOL, "tables": _BOOL}),
        "windows": _windows(_ref("window")),
        "window": _window(),
        "measurement": _measurement(),
        "interval_policy": _interval_policy(),
    }


def _reading_descriptor():
    return {
        "title": _STRING, "index": _INDEX, "channel": _STRING, "file": _STRING,
        "region": {"type": "string", "enum": ["bg", "signal", "blank"]},
        "internal": _STRING, "rule": {"type": "string", "enum": ["none", "common", "positive"]},
        "raw": _BOOL, "local": _BOOL, "reference": {"type": ["integer", "null"], "minimum": 0},
        "start": _INDEX, "end": _INDEX, "start_s": _NUMBER, "end_s": _NUMBER, "count": _VERSION,
    }


def _results():
    table = {"kind": {"const": "table"}, "title": _STRING, "columns": _array(_STRING),
             "rows": _array(_array(_SCALAR))}
    text = {"kind": {"const": "text"}, "title": _STRING, "text": _STRING}
    summary = {"bg": _NULL_NUMBER, "mean": _NUMBER, "net": _NULL_NUMBER, "sd": _NUMBER,
               "rsd": _NULL_NUMBER, "n": _VERSION, "two_se": _NUMBER, "ratio": _NULL_NUMBER,
               "mean_ratio": _NULL_NUMBER, "ppm": _NULL_NUMBER, "factor": _NULL_NUMBER}
    term = _object({"name": _STRING, "value": _SCALAR, "unit": _STRING})
    pair = _object({"reference": _INDEX, "internal": _STRING, "title": _STRING,
                    "value": _NULL_NUMBER, "unit": _STRING, "status": _STRING, "inputs": _array(term),
                    "assigned_sources": _array(_STRING)})
    reading = _reading_descriptor()
    timed_pair = {"type": ["array", "null"], "minItems": 2, "maxItems": 2, "items": _NUMBER}
    index_pair = {**timed_pair, "items": _INDEX}
    return {
        "table": _object(table),
        "text": _object(text),
        "plot": _object({"kind": {"const": "plot"}, "title": _STRING, "x": _array(_NUMBER),
                         "series": _mapping(_array(_NUMBER)), "x_unit": _STRING, "y_unit": _STRING}),
        "preview_table": _object({**table, "plugin": _STRING, "method": _STRING,
                                  "version": _STRING, "channels": _array(_STRING)}),
        "preview_text": _object({**text, "plugin": _STRING, "method": _STRING,
                                 "version": _STRING, "channels": _array(_STRING)}),
        "methods": _array(_object({"plugin": _STRING, "version": _STRING, "method": _STRING,
                                   "title": _STRING, "requires": _array(_STRING), "enabled": _BOOL})),
        "help_topics": _array(_object({"id": _STRING, "title": _STRING, "description": _STRING})),
        "help_article": _object({"id": _STRING, "title": _STRING,
                                 "sections": _array(_object({"title": _STRING, "text": _STRING})),
                                 "related": _array(_object({"id": _STRING, "title": _STRING}))}),
        "results": _mapping(_object(summary, required=("mean", "sd", "rsd", "n", "two_se"), extra=True)),
        "selection": _INDEX,
        "name": _STRING,
        "revision": _REVISION,
        "intervals": _object(dict.fromkeys(("bg", "signal"), _array(_NUMBER, maxItems=2))),
        "windows": _windows(_window()),
        "measurement": _measurement(),
        "boolean": _BOOL,
        "regions": _array(_object({
            "index": _INDEX, "trace": _INDEX, "name": _STRING, "source": _STRING,
            "external": _STRING, "internal": _STRING, "kind": _STRING, "role": _STRING, "standard": _BOOL,
            "included": _BOOL, "auto": _BOOL, "bg": timed_pair, "signal": timed_pair,
            "count": _INDEX, "duration": _NULL_NUMBER,
            "marked": _BOOL, "bounds": _object({"bg": _array(_INDEX, maxItems=2), "signal": _array(_INDEX, maxItems=2)}),
            "comparison": _BOOL, "blank_range": _BOOL,
            "internal_values": _array(_object({"channel": _STRING, "ppm": _NULL_NUMBER})),
        })),
        "integration_preview": _array(_object({"index": _INDEX, "bg": index_pair,
                                                "signal": index_pair, "error": _STRING,
                                                "times": _object({"bg": timed_pair, "signal": timed_pair})})),
        "drift_preview": _object({}, extra=True),
        "drift_config": PARAMETER_TYPES["drift_config"],
        "history": _object({"selected": _VERSION, "points": _array(_object({"number": _VERSION, "name": _STRING}))}),
        "history_comparison": _object({"rows": _array(_array(_SCALAR))}, extra=True),
        "interval_policy": _interval_policy(),
        "laser_preview": _array(_object({
            "record": _object({"name": _STRING, "start_s": _STRING, "end_s": _STRING,
                               "laser_hz": _STRING, "speed_um_s": _STRING}, required=("name", "start_s", "end_s")),
            "index": {"type": ["integer", "null"], "minimum": 0}, "old": _STRING, "new": _STRING, "error": _STRING,
        })),
        "calculation_explanation": _object({
            "title": _STRING, "value": _NULL_NUMBER, "unit": _STRING, "formula": _STRING,
            "inputs": _array(term), "notes": _array(_STRING), "pairs": _array(pair),
            "sources": _array(_object({**reading, "revision": _REVISION, "project": _VERSION})),
            "metric": _STRING, "index": _INDEX, "measurement": _STRING, "channel": _STRING,
            "file": _STRING, "revision": _REVISION, "project": _VERSION,
        }),
        "calculation_readings": _object({"source": _object(reading), "columns": _array(_STRING),
                                         "rows": _array(_array(_SCALAR), maxItems=200),
                                         "offset": _INDEX, "total": _INDEX}),
    }


def _command_definitions(commands):
    definitions = {}
    catalogue = {}
    requests, responses = [], []
    for name in sorted(commands):
        command = commands[name]
        tag = {"const": name}
        parameters = command["parameters"]
        result = command["result"]
        if name == "preview_method":
            result = "preview_" + result
        request = "request_" + name
        response = "response_" + name
        definitions[request] = _object({
            "command": tag,
            "params": _object({key: _ref("parameter_" + kind) for key, kind in parameters.items()}),
            "expected_version": {"type": ["integer", "null"], "minimum": 0},
        }, required=("command", "params") if parameters else ("command",))
        result_ref = _ref("result_" + result)
        definitions[response] = _object({"command": tag, "version": _VERSION, "result": result_ref})
        catalogue[name] = {**command, "request_schema": _ref(request), "response_schema": _ref(response),
                           "result_schema": result_ref}
        requests.append(_ref(request))
        responses.append(_ref(response))
    definitions["request"] = {"oneOf": requests}
    definitions["response"] = {"oneOf": responses}
    return catalogue, definitions


def documents(ui, api, release):
    """Describe the effective API of one frontend without including project state."""
    commands, definitions = _command_definitions(ui["commands"])
    types = ui["types"]
    definitions.update({"parameter_" + key: spec for key, spec in types.items()})
    definitions.update({"result_" + key: spec for key, spec in _results().items()})
    definitions["error"] = _object({
        "code": {"type": "string", "enum": list(ACTION_ERRORS)}, "message": _STRING,
        "command": {"type": ["string", "null"]}, "path": _array({"type": ["string", "integer"]}),
    })
    state = {
        "$schema": _DRAFT, "$id": "state-schema.json", "title": "Ablate application state",
        "schema_version": 1, "api": api, "application_version": release,
        "$ref": "#/$defs/snapshot",
        "$defs": _state_definitions(set(ui["actions"]) | ui["commands"].keys()),
        "events": {
            "initial": {"schema": _ref("snapshot"), "description": "Complete state and command availability."},
            "patch": {"schema": _ref("patch"),
                      "description": "Replace the listed state fields and availability entries in version order."},
        },
    }
    contract = {
        "$schema": _DRAFT, "$id": "application-contract.json", "title": "Ablate action request",
        "schema_version": 1, "api": api, "application_version": release,
        "commands": commands, "types": types, "conditions": CONDITIONS, "errors": ACTION_ERRORS,
        "state_schema": "state-schema.json", "request_schema": _ref("request"),
        "response_schema": _ref("response"), "error_schema": _ref("error"),
        "$ref": "#/$defs/request", "$defs": definitions,
    }
    return deepcopy(contract), deepcopy(state)

