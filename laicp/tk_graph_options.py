"""Native Tk controls for the shared graph appearance preferences."""
import tkinter as tk
from tkinter import colorchooser, ttk

from . import graph_options as spec
from .notation import isotope
from .presentation import PALETTE


def show(desktop):
    t = desktop.text
    current = spec.load()
    colours = current["colors"].copy()
    win = tk.Toplevel(desktop.root)
    win.transient(desktop.root)
    win.title(t(*spec.TITLE))
    win.bind("<Escape>", lambda _: win.destroy())
    box = ttk.Frame(win, padding=12)
    box.pack(fill="both", expand=True)
    box.columnconfigure(1, weight=1)
    step = ttk.Entry(box)
    if current["x_step"] is not None:
        step.insert(0, str(current["x_step"]))
    notation = ttk.Combobox(box, state="readonly", values=list(spec.FORMATS.values()))
    notation.current(list(spec.FORMATS).index(current["y_notation"]))
    keys = list(desktop.colors) if desktop.session.analysis.items else []
    channel = ttk.Combobox(box, state="readonly" if keys else "disabled", values=[isotope(k) for k in keys])
    if keys:
        focus = desktop.channels.focus()
        channel.current(keys.index(focus) if focus in keys else 0)
    value = tk.StringVar(win)
    colour = ttk.Entry(box, textvariable=value)
    updating = False

    def render(*_, fallback=None):
        nonlocal updating
        key = keys[channel.current()] if keys else ""
        updating = True
        value.set(colours.get(key, desktop.colors[key] if fallback is None else fallback) if key else "")
        updating = False

    def changed(*_):
        if keys and not updating:
            colours[keys[channel.current()]] = value.get()

    def choose():
        _, picked = colorchooser.askcolor(color=value.get(), parent=win)
        if picked:
            value.set(picked)

    def reset():
        key = keys[channel.current()]
        colours.pop(key, None)
        a = desktop.session.analysis
        all_keys = dict.fromkeys(c for trace in a.raw["traces"] for c in trace["channels"])
        render(fallback=spec.palette(all_keys, PALETTE, {})[key])

    for i, (caption, widget) in enumerate(((spec.X_STEP, step), (spec.Y_FORMAT, notation), (spec.COLORS, channel))):
        ttk.Label(box, text=t(*caption)).grid(row=i, column=0, sticky="w", padx=(0, 8), pady=3)
        widget.grid(row=i, column=1, columnspan=2, sticky="ew", pady=3)
    colour.grid(row=3, column=0, sticky="ew", pady=4)
    chooser = ttk.Button(box, text=t("Выбрать…", "Choose…"), command=choose)
    chooser.grid(row=3, column=1, padx=5, sticky="ew")
    restore = ttk.Button(box, text=t("По умолчанию", "Default"), command=reset)
    restore.grid(row=3, column=2, sticky="ew")
    if not keys:
        for widget in (chooser, restore, colour):
            widget.state(["disabled"])
    render()
    channel.bind("<<ComboboxSelected>>", render)
    value.trace_add("write", changed)
    note = ttk.Label(box, wraplength=400)
    note.grid(row=4, columnspan=3, sticky="w")

    def apply():
        try:
            desktop.graph_options = spec.save(step.get(), list(spec.FORMATS)[notation.current()], colours)
        except (ValueError, OSError) as exc:
            note.configure(text=str(exc))
            return
        desktop.refresh()
        win.destroy()

    ttk.Button(box, text=t("Отмена", "Cancel"), command=win.destroy).grid(row=5, column=1, sticky="e", pady=4)
    ttk.Button(box, text=t("Применить", "Apply"), command=apply).grid(row=5, column=2, sticky="e", pady=4)
    return win

