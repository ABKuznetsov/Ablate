"""Qt bindings for the application command ids. Placement is read from the layout."""
from PySide6.QtWidgets import QHBoxLayout, QMenu

from laicp import desktop_api, ui_schema
from . import command_palette
from .controls import button, lay
from .toolbar import ResponsiveToolbar


def show_report(w, action):
    from PySide6.QtWidgets import QApplication, QAbstractItemView, QLineEdit, QTableWidgetItem
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeySequence, QShortcut
    from .controls import label, row, table
    from .dialogs import Dialog
    from laicp.language import tr
    from laicp import ui_tables
    try:
        result = w.contract.dispatch(action["id"])
        title, rows = result["title"], [result["columns"], *result["rows"]]
    except (OSError, KeyError, ValueError) as exc:
        return w.error(exc)
    dialog = Dialog(w)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.setWindowTitle(title + "  ·  Ablate")
    dialog.resize(1050, 630)
    body = lay(dialog, 10, 8, True)
    search = QLineEdit(placeholderText=tr("Поиск"))
    count = label("", "sub")
    grid = table(rows[0])
    grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    grid.setRowCount(len(rows)-1)
    for r, values in enumerate(rows[1:]):
        for c, value in enumerate(values):
            grid.setItem(r, c, QTableWidgetItem(str(value)))
    grid.resizeColumnsToContents()
    snapshot = w.a

    def select(index, _column):
        if snapshot is w.a:
            w.focus_measurement(index)

    def filter_rows(text):
        visible = ui_tables.matching_rows(rows[1:], text)
        shown = set(visible)
        grid.clearSelection()
        for i in range(len(rows)-1):
            grid.setRowHidden(i, i not in shown)
        count.setText(f"{len(visible)} / {len(rows)-1}")
        if visible:
            grid.setCurrentCell(visible[0], 0)

    def output(copy=False):
        visible = [i for i in range(len(rows)-1) if not grid.isRowHidden(i)]
        selected = sorted({item.row() for item in grid.selectedItems() if not grid.isRowHidden(item.row())})
        data = ui_tables.output(rows, (selected or visible) if copy else visible, copy=copy)
        if copy:
            QApplication.clipboard().setText(data)
        else:
            from .update_dialog import _save
            try:
                _save(dialog, "series-summary.csv", data)
            except OSError as exc:
                w.error(exc)

    def control(key, handler):
        return button(tr(ui_tables.ACTIONS[key][0]), handler)

    body.addWidget(row(search, count, None, control("copy", lambda: output(True)),
                       control("export", output), control("close", dialog.close)))
    body.addWidget(grid, 1)
    copy_key = QShortcut(QKeySequence.StandardKey.Copy, grid)
    copy_key.setContext(Qt.ShortcutContext.WidgetShortcut)
    copy_key.activated.connect(lambda: output(True))
    grid.itemActivated.connect(lambda item: select(item.row(), item.column()))
    search.textChanged.connect(filter_rows)
    filter_rows("")
    dialog.show()
    return dialog


def bindings(w):
    def origin(plotbook=False):
        from .origin_dialog import open_export
        open_export(w, plotbook=plotbook)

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
        "copy_intervals": w.copy_intervals, "paste_intervals": w.paste_intervals,
        "view_series": lambda: w.plots.show_gallery(False), "view_signal": lambda: w.tabs.setCurrentIndex(1),
        "view_trend": lambda: w.tabs.setCurrentIndex(2), "view_gallery": lambda: w.plots.show_gallery(True),
        "heatmap": w.show_heatmap, "split_channels": lambda: w.separate.toggle(), "fit_plot": lambda: w.plot.reset_zoom(),
        "calibration": w.calibration, "results": w.show_results, "series_results": series,
        "element_patterns": patterns, "shortcuts": w.change_shortcuts,
        "search": lambda: command_palette.open_palette(w), "periodic": w.open_periodic,
        "plugins": w.open_plugin_center, "settings": w.open_preferences, "panels": w.panel_sizes,
        "help": w.help, "about": lambda: w.open_preferences("about"), "updates": w.check_updates,
        "demo": w.demo, "measurement": w.parameters, "processing": w.processing,
        "protocol": w.open_protocol, "quality": w.open_dashboard,
        "overview": lambda: w.open_inspection("matrix"), "history": lambda: w.open_inspection("history"),
        "comparison": lambda: w.analysis_tool("compare"), "profile": lambda: w.inspect("profile"),
        "fft": lambda: w.inspect("fft"), "drift": w.drift, "integrate_series": w.integration,
        "standards_read": w.library, "longerich": lambda: w.analytics("longerich"),
        "detection": lambda: w.analytics("detection"), "stability": lambda: w.analytics("stability"),
        "bind_standards": w.bind_standards, "origin": origin, "figure": w.publish,
        "plotbook": lambda: origin(True),
    }
    for key in ("csv", "xlsx", "iolite_xlsx", "fft_csv", "profile_csv", "drift_csv", "pairs_csv"):
        commands[key] = lambda op=key: w.export(op)
    desktop_api.bind_reports(w.ui, commands, lambda action: show_report(w, action))
    return commands


def create(w, toolbar, layout, spec):
    from .controls import frame
    w.ui = spec
    w.command_handlers = bindings(w)
    w.report_commands = [k for k, item in spec["actions"].items() if "report" in item]
    w.menus, w.commands = {}, {}
    for group in spec["menus"]:
        menu = w.menus[group["id"]] = w.menuBar().addMenu(ui_schema.label(group, "ru"))
        for key in group["items"]:
            item = spec["actions"][key]
            if key not in w.commands:
                lang = w.ui_language if "report" in item else "ru"
                action = w.action(menu, ui_schema.label(item, lang), w.command_handlers[key], item["shortcut"])
                action.setProperty("actionId", key)
                w.commands[key] = action
            else:
                menu.addAction(w.commands[key])
    changes = spec["help"].get("release_notes")
    if changes:
        w.action(w.menus["help"], ui_schema.label(changes, w.ui_language), w.show_changes)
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
        lang = w.ui_language if "report" in item else "ru"
        hint = ui_schema.label(item, lang).rstrip("…")
        if item["shortcut"]:
            hint += " · " + item["shortcut"]
        title = "" if item["compact"] else ui_schema.label(item, lang, short=True)
        inspect = spec["help"]["inspect"]
        if key == inspect.get("toolbar_action", "help"):
            hint = ui_schema.label(inspect, lang) + " · " + inspect["shortcut"]
            fn = w.context_help.toggle
        elif item["kind"] == "menu" or key == "regions":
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
