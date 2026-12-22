"""Tk controls for inspecting a blank measurement."""
import tkinter as tk
from tkinter import ttk

from . import blanks
from .blank_editor import _ANCHOR, _CLEAR, _HINT, _HINT_EN, _headers, _values
from .tk_calibration import _Dialog, _table, _bar, _button


def tk_dialog(d, i):
    a, tr = d.session.analysis, d.text
    item, trace = a.items[i], a.trace(i)
    t = trace["time"]
    dlg = _Dialog(d, tr("Обработка бланка", "Edit blank") + " · " + item["name"], width=840, height=550)
    bar = _bar(dlg.wrapper)
    start, end = [tk.StringVar(dlg, str(t[j])) for j in blanks.bounds(item, trace)]
    clear = tk.BooleanVar(dlg, False)
    anchor = tk.BooleanVar(dlg, bool(item.get("blank_anchor")))
    def preview(*_):
        grid.delete(*grid.get_children())
        try:
            values = _values(a, i, start.get(), end.get(), clear.get())
        except ValueError as exc:
            notice.configure(text=str(exc))
            return
        notice.configure(text="")
        for row in values:
            grid.insert("", "end", values=row)
    def reset():
        start.set(str(t[0]))
        end.set(str(t[-1]))
        preview()
    def commit():
        try:
            if d.session.analysis is not a:
                raise ValueError(tr("Проект изменился. Откройте настройки заново.", "Project changed. Reopen this dialog."))
            begin, finish = blanks.seconds(start.get(), end.get())
            d.contract.dispatch("set_blank_window", index=i, begin=begin, end=finish,
                                anchor=anchor.get(), clear_exclusions=clear.get())
        except ValueError as exc:
            return dlg.error(exc)
        dlg.destroy()
        d.refresh()
    for name, value in ((tr("Начало, с", "Start, s"), start), (tr("Конец, с", "End, s"), end)):
        ttk.Label(bar, text=name).pack(side="left")
        field = ttk.Entry(bar, textvariable=value, width=15)
        field.pack(side="left", padx=6)
        field.bind("<FocusOut>", preview)
        field.bind("<Return>", preview)
    _button(bar, tr("Вся запись", "Full record"), reset)
    _button(bar, tr("Проверить", "Preview"), preview)
    grid = _table(dlg.wrapper, list(zip(_headers(tr("Канал", "Channel"), tr("Среднее", "Mean")),
                                        (95, 60, 148, 112, 112, 103))))
    ttk.Checkbutton(dlg.wrapper, text=tr(_ANCHOR, "Use in the series background trend"),
                    variable=anchor).pack(anchor="w", pady=6)
    if item.get("blank_masks"):
        title = tr(_CLEAR, "Clear all background exclusions") + f"  ·  {len(item['blank_masks'])}"
        ttk.Checkbutton(dlg.wrapper, text=title, variable=clear, command=preview).pack(anchor="w")
    ttk.Label(dlg.wrapper, text=tr(_HINT, _HINT_EN), wraplength=620).pack(anchor="w")
    notice = ttk.Label(dlg.footer)
    notice.pack(side="left")
    _button(dlg.footer, tr("Применить", "Apply"), commit, "right")
    _button(dlg.footer, tr("Отмена", "Cancel"), dlg.destroy, "right")
    preview()
    return dlg
