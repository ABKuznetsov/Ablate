"""Portable requests and events. No dependencies on a renderer or an event loop."""
from copy import deepcopy
from dataclasses import dataclass, field
from sys import float_info


API_VERSION = 1
ACTION_ERRORS = {
    "invalid_request": "The action request has an invalid shape.",
    "unknown_command": "The command is not registered in this application.",
    "version_conflict": "The expected state version differs from the current version.",
    "command_unavailable": "Project state or read-only mode prevents this action.",
    "invalid_parameters": "The argument names or values violate the command contract.",
    "operation_failed": "Domain validation rejected the operation.",
    "publishing_state": "The application is already publishing a state change.",
}


class ActionError(ValueError):
    """Keep ValueError compatibility while exposing a stable diagnostic."""
    def __init__(self, code, message, *, command=None, path=()):
        super().__init__(message)
        self.code, self.command, self.path = code, command, tuple(path)

    def as_dict(self):
        return dict(code=self.code, message=str(self), command=self.command, path=list(self.path))


PARAMETER_TYPES = {
    "id": dict(type="string", minLength=1, maxLength=128),
    "name": dict(type="string", minLength=1, maxLength=160),
    "channels": dict(type="array", items=dict(type="string", minLength=1), minItems=1, uniqueItems=True),
    "index": dict(type="integer", minimum=0),
    "background": dict(type="string", enum=["mean", "median", "off"]),
    "periods": dict(type="integer", enum=[0, 1, 3, 5, 10]),
    "boolean": dict(type="boolean"),
    "seconds": dict(type="number", minimum=-float_info.max, maximum=float_info.max, unit="s"),
    "window": dict(type="string", enum=["bg", "signal"]),
    "field": dict(type="string", enum=["start", "end", "duration"]),
    "bounds": dict(type="array", items=dict(type="integer", minimum=0), maxItems=2,
                   anyOf=[dict(maxItems=0), dict(minItems=2)],
                   description="Empty or two strictly increasing zero-based inclusive sample indices."),
    "help_text": dict(type="string", maxLength=256),
    "result_cell": dict(type="object", required=["index", "channel", "metric"], additionalProperties=False,
                        properties={"index": {"type": "integer", "minimum": 0}, "channel": {"type": "string"},
                                    "metric": {"type": "string"}, "reference": {"type": ["integer", "null"], "minimum": 0},
                                    "internal": {"type": "string"}, "unit": {"enum": ["ppm", "ppb", "wt", "gt"]}}),
    "reading_source": dict(
        type="object", required=["index", "channel", "region", "project", "revision"],
        properties=dict(index={"type": "integer", "minimum": 0}, channel={"type": "string"},
                        region={"enum": ["bg", "signal", "blank"]}, project={"type": "integer", "minimum": 1},
                        revision={"type": "string", "minLength": 1}),
        description="A source returned by explain_result for this project and revision.",
    ),
}


@dataclass(frozen=True)
class FrontendCapabilities:
    plots: bool = True
    tables: bool = True

    def __post_init__(self):
        if type(self.plots) is not bool or type(self.tables) is not bool:
            raise ValueError("Признаки возможностей должны быть логическими значениями.")

    def presentation(self, preferred):
        if preferred == "plot" and self.plots:
            return "plot"
        return "table" if self.tables else "text"

    def adapt_commands(self, commands):
        result = deepcopy(commands)
        for spec in result.values():
            if spec["result"] in ("plot", "table"):
                spec["result"] = self.presentation(spec["result"])
        return result

    def adapt(self, tree):
        """Preserve logical IDs and bindings when an alternative presentation is needed."""
        plan = deepcopy(tree)
        def visit(node):
            kind = node["type"]
            if kind in ("plot", "table"):
                node["type"] = self.presentation(kind)
                if kind == "plot":
                    node["source"] = "signal_data"
                if node["type"] != kind:
                    node["fallback_for"] = kind
            for child in node.get("children", ()):
                visit(child)
        visit(plan)
        return plan


@dataclass(frozen=True)
class ActionRequest:
    command: str
    params: dict = field(default_factory=dict)
    expected_version: int | None = None


@dataclass(frozen=True)
class StatePatch:
    version: int
    changes: dict
    actions: dict


# Public command names and parameter types. No callback names or expressions
# are accepted from a plugin. File access stays with the invoking client.
def catalogue(actions):
    def command(result, when="data", *, edit=False, **params):
        return dict(result=result, when=when, permission="edit" if edit else "read", parameters=params)
    result = {
        "list_methods": command("methods", "always"),
        "help_catalog": command("help_topics", "always", query="help_text"),
        "help_topic": command("help_article", "always", target="help_text"),
        "explain_result": command("calculation_explanation", target="result_cell"),
        "result_readings": command("calculation_readings", source="reading_source", offset="index"),
        "set_downhole": command("revision", edit=True, enabled="boolean"),
        "preview_method": command("table", plugin="id", method="id", channels="channels"),
        "apply_processing": command("results", "marked_sample", edit=True, background="background",
                                    despike="boolean", periods="periods"),
        "select_measurement": command("selection", index="index"),
        "rename_series": command("name", edit=True, name="name"),
        "rename_measurement": command("name", edit=True, name="name"),
        "duplicate_region": command("selection", "marked_sample", edit=True),
        "remove_region": command("selection", "multiple", edit=True, confirm_links="boolean"),
        "results": command("results", "marked"),
        "signal_data": command("plot"),
        "window_info": command("windows"),
        "copy_intervals": command("intervals", "marked_sample"),
        "paste_intervals": command("windows", "paste", edit=True),
        "set_intervals": command("windows", "editable", edit=True, bg="bounds", signal="bounds"),
        "create_interval": command("windows", "missing_interval", edit=True, key="window", begin="seconds", end="seconds"),
        "change_interval": command("windows", "editable", edit=True, key="window", field="field", value="seconds"),
        "undo": command("revision", "undo", edit=True),
        "redo": command("revision", "redo", edit=True),
    }
    for key, action in actions.items():
        if "report" in action:
            result[key] = command("table")
        action["execution"] = "application" if key in result else "frontend"
        if key in result:
            action["command"] = key
            action["when"] = result[key]["when"]
    return result


def validate_parameters(spec, params, *, command=None):
    if type(params) is not dict or params.keys() != spec["parameters"].keys():
        raise ActionError("invalid_parameters", "Проверьте состав параметров команды.",
                          command=command, path=("params",))
    for key, kind in spec["parameters"].items():
        value = params[key]
        constraint = PARAMETER_TYPES[kind]
        if "enum" in constraint:
            expected = int if constraint["type"] == "integer" else str
            ok = type(value) is expected and value in constraint["enum"]
        elif kind in ("id", "name"):
            ok = type(value) is str and 0 < len(value.strip()) <= constraint["maxLength"] and value.strip().isprintable()
        elif kind == "help_text":
            ok = type(value) is str and len(value) <= constraint["maxLength"]
        elif kind in ("result_cell", "reading_source"):
            ok = type(value) is dict
        elif kind == "channels":
            ok = (type(value) is list and bool(value) and all(type(c) is str and c for c in value)
                  and len(set(value)) == len(value))
        elif kind == "boolean":
            ok = type(value) is bool
        elif kind == "seconds":
            ok = type(value) in (float, int) and abs(value) <= float_info.max
        elif kind == "index":
            ok = type(value) is int and value >= 0
        elif kind == "bounds":
            ok = (type(value) in (list, tuple) and (not value or
                  (len(value) == 2 and all(type(i) is int for i in value) and 0 <= value[0] < value[1])))
        else:
            ok = False
        if not ok:
            raise ActionError("invalid_parameters", f"Недопустимое значение параметра «{key}».",
                              command=command, path=("params", key))


def present(capabilities, title, header, rows):
    if capabilities.tables:
        return dict(kind="table", title=title, columns=header, rows=rows)
    return dict(kind="text", title=title, text="\n".join("\t".join(map(str, row)) for row in [header, *rows]))

