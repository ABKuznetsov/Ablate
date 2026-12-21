"""Native menus. Resolve tools on demand so the base interpreter stays lightweight."""
from importlib import import_module
import tkinter as tk

from pathlib import Path
from tkinter import ttk, filedialog
from . import ui_schema, units

# Aliases for the command names used internally by the Tk dialogs.
_ALIASES = dict(measurement="parameters", bind_standards="bindings", standards_read="library",
                integrate_series="regions", series_results="series", figure="publication")


def _help(d, report=None):
    from .components import ROOT
    from .method_info import help_text
    from .language import tr
    win = tk.Toplevel(d.root)
    win.title(report["title"] if report else d.text("Как работает Ablate", "Using Ablate"))
    win.bind("<Escape>", lambda e: win.destroy())
    box = tk.Text(win, wrap="word", padx=12, pady=10, font="TkDefaultFont", width=85, height=28)
    scroll = ttk.Scrollbar(win, command=box.yview)
    box.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    box.pack(fill="both", expand=True)
    if report:
        text = "\n".join(tr(line) for line in report["lines"])
        bar = ttk.Frame(win)
        bar.pack(fill="x", side="bottom", before=box)
        ttk.Button(bar, text=d.text("Методика расчёта", "Calculation method"), command=lambda: _help(d)).pack(side="left")
        def copy():
            win.clipboard_clear()
            win.clipboard_append(text)
        ttk.Button(bar, text=d.text("Копировать", "Copy"), command=copy).pack(side="right")
        box.insert("end", text)
        box.configure(state="disabled")
        return win
    box.insert("end", help_text(d.lang) + "\n\n")
    for name in ("methods.md", "standards.md"):
        path = ROOT / "docs" / name
        if path.is_file():
            box.insert("end", path.read_text(encoding="utf-8") + "\n\n")
    box.insert("end", d.text("Меню всех команд открывается по Ctrl+Shift+F. Гид находится справа.",
                             "Press Ctrl+Shift+F to find commands. The guide is on the right."))
    box.configure(state="disabled")
    return win


def _shortcuts(d):
    from .tk_results import table
    t = d.text
    rows = [[t("Раздел", "Section"), t("Команда", "Command"), t("Сочетание клавиш", "Shortcut")]]
    rows.extend(list(entry) for entry in ui_schema.menu_shortcuts(d.ui, d.lang))
    return table(d, t("Горячие клавиши", "Keyboard shortcuts"), rows,
                 t("Поиск по названию команды или сочетанию клавиш.", "Search by command or shortcut."), export=False)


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
        state = ui_schema.availability(d.session)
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
                d.session, d.path, d.index = Session.demo(), None, 0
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
            from .tk_shell import _write
            data = d.session.export(key, d.index, next(iter(d.channels.selection()), ""), unit=d.unit.get())
            path = d.target("." + key.split("_")[-1])
            if path:
                _write(path, data)
                d.status.set(str(path))
            return
        if key in ("library", "calibration", "bindings"):
            module = "tk_calibration"
        elif key in ("parameters", "regions", "exclusions", "processing", "drift"):
            module = "tk_processing"
        elif key in ("origin", "publication"):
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


def attach(d):
    from . import tk_layout, tk_preferences, tk_science
    root, t = d.root, d.text
    menu = tk.Menu(root)
    root.configure(menu=menu)
    d.actions = {k: (lambda key=k: invoke(d, _ALIASES.get(key, key))) for k in d.ui["actions"]}
    d.actions.update({
        "open": lambda: _open(d), "save": d.save, "save_as": lambda: d.save(True),
        "optimize_project": d.optimize_project,
        "new": lambda: d.open_paths([]), "import": d.open_dialog, "import_iolite": d.open_dialog,
        "exit": d.close, "plugins": lambda: d.open_tool("plugins"), "periodic": lambda: _elements(d),
        "shortcuts": lambda: _shortcuts(d),
        "search": lambda: _search(d), "settings": lambda: tk_preferences.settings(d),
        "updates": lambda: d.open_tool("updates"), "about": d.about, "help": lambda: _help(d),
        "toggle_sidebar": lambda: tk_layout.toggle(d), "panels": lambda: tk_layout.restore(d),
        "undo": lambda: d.edit("undo"), "redo": lambda: d.edit("redo"),
        "csv": lambda: d.export("csv"), "xlsx": lambda: d.export("xlsx"),
    })
    d.actions.pop("export")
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
                    if ui_schema.availability(d.session)[key]["enabled"]:
                        d.actions[key]()
                    return "break"
                root.bind(_shortcut(shortcut), run)
    d.plugins, d.help = d.menus["plugins"], d.menus["help"]
    d.menus["process"].add_command(label=t("Исключённые участки…", "Excluded ranges…"),
                                   command=lambda: invoke(d, "exclusions"))
    for caption, op in ((t("График", "Chart") + " · SVG", "svg"),
                        (t("Каналы на графике", "Visible channels") + " · CSV", "raw")):
        d.menus["export"].add_command(label=caption, command=lambda op=op: d.export(op))
    view = d.menus["view"]
    d.settings = tk.Menu(view, tearoff=False, postcommand=d.settings_menu)
    view.add_cascade(label=t("Оболочка", "Shell"), menu=d.settings)
    unit = tk.Menu(view, tearoff=False)
    view.add_cascade(label=t("Единицы концентрации", "Concentration units"), menu=unit)
    for name, label in units.UNITS.items():
        unit.add_radiobutton(label=t(label, {"wt": "wt. %", "gt": "g/t"}.get(name, label)),
                             variable=d.unit, value=name)
    tk_science.attach(d)


def sync(d):
    state = ui_schema.availability(d.session)
    for key, enabled in state.items():
        value = "normal" if enabled["enabled"] else "disabled"
        if key in d.buttons:
            d.buttons[key].configure(state=value)
        if key in d.menu_links:
            menu, index = d.menu_links[key]
            menu.entryconfigure(index, state=value)
