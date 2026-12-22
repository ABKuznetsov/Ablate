"""Tk bindings for the shared measurement commands."""
import tkinter as tk
from tkinter import ttk

from . import ui_schema, ui_shortcuts
from .language import tr


def sequence(event):
    key = event.keysym
    if key in ("Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R", "Meta_L", "Meta_R"):
        return ""
    aliases = {"KP_Enter": "Return", "Escape": "Esc", "space": "Space", "BackSpace": "Backspace",
               "Delete": "Del", "Insert": "Ins", "Prior": "PgUp", "Next": "PgDown", "comma": ",",
               "period": ".", "minus": "-", "plus": "+", "slash": "/"}
    if key in aliases:
        key = aliases[key]
    elif len(key) == 1:
        key = key.upper()
    elif key not in ("Up", "Down", "Left", "Right", "Home", "End", "Return", "Tab") and not (
            key.startswith("F") and key[1:].isdigit()):
        return ""
    mods = [(4, "Ctrl"), (8 | 0x20000, "Alt"), (1, "Shift")]
    return "".join(name + "+" for mask, name in mods if event.state & mask) + key


def dispatch(d, action):
    from .tk_processing import select_measurement
    from .tk_navigation import focus
    a = d.session.analysis
    if not a.items:
        return
    if action in ("prev", "next", "warning"):
        states = tuple(d.review.states())
        inspected = d.inspection and d.inspection[:2] == (d.session.analysis, states)
        target = ui_shortcuts.step(d.visible_ids, d.index, action, states, d.inspection[2] if inspected else ())
        if target is None:
            d.status.set(tr("Нет других измерений для перехода."))
        elif action == "warning":
            focus(d, target)
        else:
            select_measurement(d, target)
        return
    if action == "fit":
        d.reset_zoom()
        return
    if action in ("log", "heat"):
        var = d.log if action == "log" else d.heat
        var.set(not var.get())
        if action == "heat":
            d.separate.set(False)
        d.redraw()
        return
    if action == "auto":
        d.open_auto()
        return
    item = a.items[d.index]
    if item.get("role") == "blank":
        return
    if action in ("copy", "mask") and item.get("unmarked"):
        return d.status.set(tr("Сначала задайте фон и сигнал."))
    if action in ("bg", "signal", "mask"):
        if action != "mask" and d.session.intervals_locked(d.index):
            return
        if not d.manual:
            d.mode.set("signal")
            d.stage.current(0)
            d.refresh()
        d.tool.set(action)
        d.arm()
    elif action == "accept":
        d.inspector.accept_button.invoke()
    elif action == "copy":
        d.contract.dispatch("copy_intervals")
        d.status.set(tr("Интервалы скопированы в секундах."))
    elif action == "paste":
        if not d.contract.enabled("paste_intervals"):
            return d.status.set(tr("Сначала скопируйте интервалы."))
        try:
            d.contract.dispatch("paste_intervals")
        except ValueError as exc:
            return d.error(exc)
        d.refresh()


def attach(d):
    d.keymap = {v: k for k, v in ui_shortcuts.bindings().items() if v}
    def handle(event):
        # A toplevel bind tag also receives keystrokes from its child editors.
        if event.widget not in (d.root, d.samples, d.canvas) or not d.session.analysis.items:
            return
        action = d.keymap.get(sequence(event))
        if action:
            dispatch(d, action)
            return "break"
    for widget in (d.root, d.samples, d.canvas):
        widget.bind("<KeyPress>", handle, add="+")


def edit(d):
    t = d.text
    win = tk.Toplevel(d.root)
    win.title(t("Горячие клавиши", "Keyboard shortcuts"))
    win.transient(d.root)
    win.bind("<Escape>", lambda _: win.destroy())
    tabs = ttk.Notebook(win)
    tabs.pack(fill="both", expand=True, padx=10, pady=10)
    keyboard, menu = ttk.Frame(tabs, padding=10), ttk.Frame(tabs, padding=10)
    tabs.add(keyboard, text=t("Измерения", "Measurements"))
    tabs.add(menu, text=t("Команды меню", "Menu commands"))
    ttk.Label(keyboard, text=t("Выберите поле и нажмите сочетание. Delete отключает команду.",
                               "Select a field and press a shortcut. Delete clears it.")).grid(
        row=0, column=0, columnspan=4, sticky="w", pady=(1, 10))
    values = {k: tk.StringVar(win, v) for k, v in ui_shortcuts.bindings().items()}
    note = tk.StringVar(win)
    def change(event, key):
        seq = sequence(event)
        if seq == "Esc":
            win.destroy()
        elif seq:
            values[key].set("" if seq in ("Del", "Backspace") else seq)
        return "break"
    for pos, (key, (label, _)) in enumerate(ui_shortcuts.ACTIONS.items()):
        col, row = 2*(pos//7), pos%7+1
        ttk.Label(keyboard, text=tr(label)).grid(column=col, row=row, sticky="w", padx=5)
        entry = ttk.Entry(keyboard, textvariable=values[key], state="readonly", width=15)
        entry.grid(column=col+1, row=row, padx=(0, 14), pady=4)
        entry.bind("<KeyPress>", lambda event, k=key: change(event, k))
    find = ttk.Entry(menu)
    find.pack(fill="x", pady=5)
    heading = [t("Раздел", "Section"), t("Команда", "Command"), t("Сочетание клавиш", "Shortcut")]
    rows = ttk.Treeview(menu, columns=heading, show="headings", height=11)
    for k, width in zip(heading, (135, 310, 170)):
        rows.heading(k, text=k)
        rows.column(k, width=width)
    bar = ttk.Scrollbar(menu, command=rows.yview)
    rows.configure(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")
    rows.pack(fill="both", expand=True)
    def refresh(*_):
        rows.delete(*rows.get_children())
        term = find.get().strip().casefold()
        for item in ui_schema.menu_shortcuts(d.ui, d.lang):
            if term in " ".join(item).casefold():
                rows.insert("", "end", values=item)
    find.bind("<KeyRelease>", refresh)
    refresh()
    def save():
        mapping = {k: v.get() for k, v in values.items()}
        try:
            ui_shortcuts.save(mapping)
        except (ValueError, OSError) as exc:
            note.set(str(exc))
            return
        d.keymap = {v: k for k, v in mapping.items() if v}
        win.destroy()
    def reset():
        for key, value in ui_shortcuts.DEFAULTS.items():
            values[key].set(value)
        note.set("")
    foot = ttk.Frame(win, padding=(12, 0, 12, 12))
    foot.pack(fill="x")
    ttk.Button(foot, text=t("По умолчанию", "Defaults"), command=reset).pack(side="left")
    ttk.Button(foot, text=t("Сохранить", "Save"), command=save, style="Open.TButton").pack(side="right")
    ttk.Label(foot, textvariable=note, wraplength=430).pack(side="left", padx=8)
    return win

