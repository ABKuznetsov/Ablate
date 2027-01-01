"""Native menus. Resolve tools on demand so the base interpreter stays lightweight."""
from importlib import import_module
import tkinter as tk

from pathlib import Path
from tkinter import ttk, filedialog
from .file_io import write_file
from . import desktop_api, ui_schema, units

# Aliases for the command names used internally by the Tk dialogs.
_ALIASES = dict(measurement="parameters", bind_standards="bindings", standards_read="library",
                integrate_series="regions", series_results="series", figure="publication")


def _help(d):
    return d.context_help.show("methods")


def _search(d):
    win = tk.Toplevel(d.root)
    win.title(d.text("Поиск команд", "Find command"))
    entry = ttk.Entry(win)
    entry.pack(fill="x", padx=9, pady=8)
    entries = tk.Listbox(win, width=52, height=15, exportselection=False)
    entries.pack(fill="both", expand=True, padx=9, pady=(0, 9))
    ids = []
    def populate(*_):
        ids.clear()
        entries.delete(0, "end")
        state = d.contract.availability()
        for key, command in d.ui["actions"].items():
            if key == "search" or key not in d.actions or not state[key]["enabled"]:
                continue
            title = ui_schema.label(command, d.lang)
            if entry.get().strip().casefold() in title.casefold():
                ids.append(key)
                entries.insert("end", title + "   " + command["shortcut"])
        if ids:
            entries.selection_set(0)
    def accept(*_):
        if entries.curselection():
            key = ids[entries.curselection()[0]]
            win.destroy()
            d.actions[key]()
    entry.bind("<KeyRelease>", populate)
    entries.bind("<Double-1>", accept)
    entry.bind("<Down>", lambda _: entries.focus_set())
    win.bind("<Return>", accept)
    win.bind("<Escape>", lambda _: win.destroy())
    populate()
    entry.focus_set()
    return win


def _elements(d):
    from .tk_science import open_plugin
    from .extensions import controller
    manager = controller()
    for key, spec in manager.host.details.items():
        if "periodic" in spec and manager.center.allowed(key, "ui.periodic"):
            return open_plugin(d, manager, key, "periodic")
    d.open_tool("plugins")


def _open(d):
    name = filedialog.askopenfilename(parent=d.root, filetypes=[("Ablate", "*.acf")])
    if name:
        d.open_paths([Path(name)])


def invoke(d, key):
    try:
        if key == "demo":
            if d.can_leave():
                from .session import Session
                d.session, d.path, d.index = d.contract.use_project(Session.demo()), None, 0
                d.saved = d.session.history.revision
                d.rebuild()
            return
        if key != "library" and not d.session.analysis.items:
            raise ValueError(d.text("Откройте измерения или демопроект из меню «Справка».",
                                    "Open a measurement or the demo project in Help."))
        if key in ("profile", "fft"):
            return d.show_mode(key)
        if key == "element_patterns":
            from .tk_patterns import PatternDialog
            return PatternDialog(d)
        if key == "comparison":
            return d.compare()
        if key.endswith(("_csv", "_xlsx")):
            data = d.session.export(key, d.index, next(iter(d.channels.selection()), ""), unit=d.unit.get())
            path = d.target("." + key.split("_")[-1])
            if path:
                write_file(path, data)
                d.status.set(str(path))
            return
        if key in ("library", "calibration", "bindings"):
            module = "tk_calibration"
        elif key in ("parameters", "regions", "exclusions", "processing", "drift"):
            module = "tk_processing"
        elif key in ("origin", "plotbook", "publication"):
            module = "tk_publish"
        elif key in ("protocol", "history"):
            module = "tk_protocol"
        else:
            from .tk_results import report
            return report(d, key)
        return getattr(import_module("." + module, __package__), key)(d)
    except (ValueError, KeyError, OSError, RuntimeError, ArithmeticError, IndexError) as exc:
        return d.error(exc)


def _shortcut(shortcut):
    if shortcut == "F1":
        return "<F1>"
    prefix, key = shortcut.rsplit("+", 1)
    key = "comma" if key == "," else (key if "Shift" in prefix else key.lower())
    return "<" + prefix.replace("Ctrl", "Control").replace("+", "-") + "-" + key + ">"


def show_report(d, action):
    from .tk_processing import select_measurement
    from .tk_results import table
    try:
        result = d.contract.dispatch(action["id"])
        title, rows = result["title"], [result["columns"], *result["rows"]]
    except (OSError, KeyError, ValueError) as exc:
        return d.error(exc)
    snapshot = d.session.analysis
    return table(d, title, rows, activate=lambda i: select_measurement(d, i)
                 if snapshot is d.session.analysis else None)


def attach(d):
    from . import tk_layout, tk_preferences, tk_science, tk_shortcuts
    from .tk_help import ContextHelp
    from .tk_updates import show_changes
    root, t = d.root, d.text
    d.context_help = ContextHelp(d)
    menu = tk.Menu(root)
    root.configure(menu=menu)
    d.actions = {k: (lambda key=k: invoke(d, _ALIASES.get(key, key))) for k in d.ui["actions"]}
    d.actions.update({
        "open": lambda: _open(d), "save": d.save, "save_as": lambda: d.save(True),
        "optimize_project": d.optimize_project,
        "new": lambda: d.open_paths([]), "import": d.open_dialog, "import_iolite": d.open_dialog,
        "exit": d.close, "plugins": lambda: d.open_tool("plugins"), "periodic": lambda: _elements(d),
        "shortcuts": lambda: tk_shortcuts.edit(d),
        "copy_intervals": lambda: tk_shortcuts.dispatch(d, "copy"),
        "paste_intervals": lambda: tk_shortcuts.dispatch(d, "paste"),
        "view_series": lambda: d.show_mode("series"), "view_signal": lambda: d.show_mode("signal"),
        "view_trend": lambda: d.show_mode("trend"), "view_gallery": lambda: d.show_mode("gallery"),
        "heatmap": lambda: tk_shortcuts.dispatch(d, "heat"), "split_channels": d.split_channels,
        "fit_plot": d.reset_zoom,
        "search": lambda: _search(d), "settings": lambda: tk_preferences.settings(d),
        "updates": lambda: d.open_tool("updates"), "about": d.about, "help": lambda: d.context_help.show(),
        "toggle_sidebar": lambda: tk_layout.toggle(d), "panels": lambda: tk_layout.restore(d),
        "undo": lambda: d.edit("undo"), "redo": lambda: d.edit("redo"),
        "csv": lambda: d.export("csv"), "xlsx": lambda: d.export("xlsx"),
    })
    d.actions.pop("export")
    desktop_api.bind_reports(d.ui, d.actions, lambda action: show_report(d, action))
    d.actions = {key: d.context_help.intercept(key, action) for key, action in d.actions.items()}
    d.menus = {}
    d.menu_links = {}
    for group in d.ui["menus"]:
        key = group["id"]
        target = d.menus[key] = tk.Menu(menu, tearoff=False)
        menu.add_cascade(label=ui_schema.label(group, d.lang), menu=target)
        for action in group["items"]:
            spec = d.ui["actions"][action]
            shortcut = spec["shortcut"]
            callback = d.actions[action]
            target.add_command(label=ui_schema.label(spec, d.lang), accelerator=shortcut, command=callback)
            d.menu_links[action] = (target, target.index("end"))
            if shortcut:
                def run(event, key=action):
                    if event.widget.winfo_toplevel() != d.root:
                        return
                    if key in ("undo", "redo") and isinstance(event.widget, (tk.Text, ttk.Entry)):
                        return
                    if d.contract.enabled(key):
                        d.actions[key]()
                    return "break"
                root.bind(_shortcut(shortcut), run)
    d.plugins, d.help = d.menus["plugins"], d.menus["help"]
    d.context_help.attach(d.help)
    d.help.add_command(label=ui_schema.label(d.ui["help"]["release_notes"], d.lang),
                       command=lambda: show_changes(root, d.lang))
    from .plugin_authoring import TITLE
    d.plugins.add_command(label=d.text(*TITLE) + "…", command=d.context_help.intercept("plugins", lambda: d.open_tool("plugin_author")))
    d.menus["process"].add_command(label=t("Исключённые участки…", "Excluded ranges…"),
                                   command=d.context_help.intercept("masks", lambda: invoke(d, "exclusions")))
    def inspect_series():
        if d.session.analysis.items:
            from .tk_inspection import InspectionDialog
            return InspectionDialog(d)
    from .ui_inspection import TITLE as INSPECTION_TITLE
    d.menus["process"].add_command(label=t(*INSPECTION_TITLE) + "…", command=d.context_help.intercept("quality", inspect_series))
    for caption, op in ((t("График", "Chart") + " · SVG", "svg"),
                        (t("Каналы на графике", "Visible channels") + " · CSV", "raw")):
        d.menus["export"].add_command(label=caption, command=d.context_help.intercept("export", lambda op=op: d.export(op)))
    view = d.menus["view"]
    from .graph_options import TITLE as GRAPH_TITLE
    from .tk_graph_options import show as graph_preferences
    view.add_command(label=t(*GRAPH_TITLE), command=d.context_help.intercept("plot", lambda: graph_preferences(d)))
    view.add_command(label=t("Видимые ряды · OriginPro…", "Visible series · OriginPro…"),
                     command=d.context_help.intercept("export", d.graph_origin))
    d.settings = tk.Menu(view, tearoff=False, postcommand=d.settings_menu)
    view.add_cascade(label=t("Оболочка", "Shell"), menu=d.settings)
    unit = tk.Menu(view, tearoff=False)
    view.add_cascade(label=t("Единицы концентрации", "Concentration units"), menu=unit)
    for name, label in units.UNITS.items():
        unit.add_radiobutton(label=t(label, {"wt": "wt. %", "gt": "g/t"}.get(name, label)),
                             variable=d.unit, value=name)
    tk_science.attach(d)


def apply_actions(d, state):
    for key, enabled in state.items():
        value = "normal" if enabled["enabled"] else "disabled"
        if key in d.buttons:
            d.buttons[key].configure(state=value)
        if key in d.menu_links:
            menu, index = d.menu_links[key]
            menu.entryconfigure(index, state=value)
