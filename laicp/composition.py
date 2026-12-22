"""Ablate's logical workbench, validated without constructing a GUI or a project."""

from copy import deepcopy
from . import ui_schema
from . import ui_review
from .ui_chart import CHART
from .ui_intervals import INTERVALS
from .ui_processing import PROCESSING
from scientific_core import SchemaRef
from scientific_core.schema import SchemaDescriptor
from scientific_core.sdk import Application
from scientific_core.ui_model import ComponentDescriptor, ComponentPort, PropertySpec


_COMMANDS = ("open", "save", "import", "undo", "redo", "processing", "calibration",
             "xlsx", "csv", "profile_csv", "fft_csv", "figure", "help", "import_iolite",
             "iolite_xlsx", "timeline", "separate", "integrate_series", "save_plot", "article",
             "regions", "include_regions", "toggle_sidebar", "measurement", "change_interval",
             "drift", "drift_csv", "trends", "bind_standards", "pairs_csv",
             "standards_read", "standard_copy", "standard_match", "analytics")


def _host(command_ids) -> Application:
    app = Application()
    selection = SchemaRef("ablate.selection", 1)
    app.schemas.register(SchemaDescriptor(selection, "Selected analysis index", "json"))
    ui = app.composition

    def component(kind, *children, **ports):
        desc = ComponentDescriptor(kind, 1, renderer="none", min_children=len(children),
                                   max_children=len(children),
                                   allowed_children=tuple(child.family for child in children), **ports)
        ui.register(desc)
        return desc

    # Toolbar events are requests. Only an interpreter can dispatch them.
    ids = dict.fromkeys((*_COMMANDS, *command_ids))
    commands = component("commands", events=tuple(ComponentPort(k, "event") for k in ids))
    selected = (ComponentPort("selection", "state", selection),)
    tree = component("tree", outputs=selected)
    plot = component("plot", inputs=selected)
    table = component("table", inputs=selected)
    form = component("form", inputs=selected)
    weights = (PropertySpec("sizes", "weights"),)
    analysis = component("split_vertical", plot, table, properties=weights)
    workspace = component("split_horizontal", tree, analysis, form, properties=weights)
    component("column", commands, workspace)
    return app


def _document(defaults):
    def node(key, kind, **fields):
        return dict(instance_id=key, type_id=kind, version=1, **fields)

    def view(key, kind):
        return node(key, kind, bindings={"selection": {"instance": "project", "port": "selection"}})

    sizes = list(defaults.get("sizes", [210, 900, 292]))
    panels = [
        node("project", "tree"),
        node("analysis", "split_vertical", properties={"sizes": [530, 250]}, children=[
            view("chart", "plot"),
            view("results", "table"),
        ]),
        view("parameters", "form"),
    ]
    if defaults.get("sidebar") == "right":
        panels.reverse()
        sizes.reverse()
    return {"format": 1, "root": node("workbench", "column", children=[
        node("toolbar", "commands"),
        node("workspace", "split_horizontal", properties={"sizes": sizes}, children=panels),
    ])}


def _describe(node, ui):
    """Project the validated, immutable SDK node into portable JSON values."""
    spec = {"id": node.instance_id, "type": node.descriptor.type_id}
    for key, value in node.properties:
        spec[key] = list(value) if isinstance(value, tuple) else value
    if node.descriptor.events:
        spec["commands"] = [port.name for port in node.descriptor.events]
    if spec["type"] == "commands":
        spec["ui"] = ui
    elif spec["type"] == "tree":
        spec["navigation"] = ui_review.navigation()
        spec["navigation"]["group"] = ui["defaults"].get("group", "kind")
    elif spec["type"] == "plot":
        spec["controls"] = deepcopy(CHART)
    elif spec["type"] == "form":
        spec["tabs"] = deepcopy(ui_schema.INSPECTOR)
        spec["intervals"] = deepcopy(INTERVALS)
        spec["processing"] = deepcopy(PROCESSING)
    if node.bindings:
        spec["bindings"] = {b.name: {"instance": b.instance, "port": b.port} for b in node.bindings}
    if node.children:
        spec["children"] = [_describe(child, ui) for child in node.children]
    return spec


def layout_plan() -> dict:
    """Return a fresh checked tree. Clients own rendering and event handling."""
    ui = ui_schema.definition()
    with _host((*ui["actions"], *ui["commands"])) as app:
        plan = app.composition.validate(_document(ui["defaults"]))
        return _describe(plan.root, ui)
