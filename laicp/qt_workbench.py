"""Qt bindings for the application command ids. Placement is read from the layout."""
from PySide6.QtWidgets import QHBoxLayout, QMenu

from . import command_palette, ui_schema
from .controls import button, lay
from .toolbar import ResponsiveToolbar


def bindings(w):
    from .inspection_ui import open_inspection
    from .origin_dialog import open_export

    def patterns():
        from .pattern_dialog import PatternDialog
        dlg = PatternDialog(w)
        try:
            dlg.exec()
        finally:
            dlg.deleteLater()

    def series():
        w.results_panel.set_view("ppm")
        w.show_results()

    commands = {
        "new": w.new_project, "open": w.open_dialog, "save": w.save, "save_as": lambda: w.save(True),
        "optimize_project": w.optimize_project,
        "import": w.import_dialog, "import_iolite": w.iolite_dialog, "exit": w.close,
        "toggle_sidebar": w.toggle_sidebar, "undo": lambda: w.move_history(False),
        "redo": lambda: w.move_history(True), "regions": lambda: w.regions_b.toggle(),
        "calibration": w.calibration, "results": w.show_results, "series_results": series,
        "element_patterns": patterns, "shortcuts": w.change_shortcuts,
        "search": lambda: command_palette.open_palette(w), "periodic": w.open_periodic,
        "plugins": w.open_plugin_center, "settings": w.open_preferences, "panels": w.panel_sizes,
        "help": w.help, "about": lambda: w.open_preferences("about"), "updates": w.check_updates,
        "demo": w.demo, "measurement": w.parameters, "processing": w.processing,
        "protocol": w.open_protocol, "quality": w.open_dashboard,
        "overview": lambda: open_inspection(w, "matrix"), "history": lambda: open_inspection(w, "history"),
        "comparison": lambda: w.analysis_tool("compare"), "profile": lambda: w.inspect("profile"),
        "fft": lambda: w.inspect("fft"), "drift": w.drift, "integrate_series": w.integration,
        "standards_read": w.library, "longerich": lambda: w.analytics("longerich"),
        "detection": lambda: w.analytics("detection"), "stability": lambda: w.analytics("stability"),
        "bind_standards": w.bind_standards, "origin": lambda: open_export(w), "figure": w.publish,
    }
    for key in ("csv", "xlsx", "iolite_xlsx", "fft_csv", "profile_csv", "drift_csv", "pairs_csv"):
        commands[key] = lambda op=key: w.export(op)
    return commands


def create(w, toolbar, layout, spec):
    from .controls import frame
    w.ui = spec
    w.command_handlers = bindings(w)
    w.menus, w.commands = {}, {}
    for group in spec["menus"]:
        menu = w.menus[group["id"]] = w.menuBar().addMenu(ui_schema.label(group, "ru"))
        for key in group["items"]:
            item = spec["actions"][key]
            if key not in w.commands:
                action = w.action(menu, ui_schema.label(item, "ru"), w.command_handlers[key], item["shortcut"])
                action.setProperty("actionId", key)
                w.commands[key] = action
            else:
                menu.addAction(w.commands[key])
    w.commands["toggle_sidebar"].setCheckable(True)
    w.commands["toggle_sidebar"].setChecked(True)
    w.commands["demo"].setCheckable(True)
    groups = []
    bar = QHBoxLayout()
    bar.setSpacing(10)
    layout.addLayout(bar)

    def group(info):
        if info["side"] == "right":
            bar.addStretch(1)
        container = frame("barGroup")
        line = lay(container, 3, 1)
        bar.addWidget(container)
        groups.append([])
        return line

    def render(line, item):
        key = item["id"]
        hint = ui_schema.label(item, "ru").rstrip("…")
        if item["shortcut"]:
            hint += " · " + item["shortcut"]
        title = "" if item["compact"] else ui_schema.label(item, "ru", short=True)
        if item["kind"] == "menu" or key == "regions":
            fn = lambda: None
        elif key in w.commands:
            fn = w.commands[key].trigger
        else:
            fn = w.command_handlers[key]
        widget = button(title, fn, "blue" if item.get("primary") else "bar", item["icon"], hint)
        widget.setProperty("actionId", key)
        if item["kind"] == "menu":
            widget.setMenu(QMenu(widget))
        if key == "regions":
            widget.setCheckable(True)
            widget.toggled.connect(w.show_regions)
        groups[-1].append(widget)
        line.addWidget(widget)
        return widget

    w.buttons = ui_schema.render_groups(spec, group, render)
    w.toolbar_layout = ResponsiveToolbar(toolbar, groups)
