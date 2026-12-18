"""Views onto the same blank interval and statistics in both shells."""
from . import blanks
from .notation import isotope

_HINT = ("В тренд включайте только приборный фон при выключенном лазере. "
         "Исключите переходы и загрязнения. Локальный фон проб не изменится.")
_HINT_EN = ("Only use a laser-off instrument blank for the series trend. "
            "Exclude transitions and contamination. Local sample backgrounds are unaffected.")
_ANCHOR = "Использовать в тренде фона серии"


_CLEAR = "Снять все исключения фона"


def _values(a, i, start, end, clear=False):
    _, rows = blanks.inspect(a, i, start, end, clear_masks=clear)
    return [[isotope(key), str(n), *("—" if x is None else f"{x:.7g}" for x in values)]
            for key, n, *values in rows]


def _headers(channel, mean):
    return [channel, "N", mean + ", CPS", "SD, CPS", "2SE, CPS", "RSD, %"]


def qt_dialog(w):
    from .controls import Dialog, table, row, label, button, lay
    from .language import tr
    from PySide6.QtWidgets import QCheckBox, QLineEdit, QTableWidgetItem, QAbstractItemView
    a, i = w.a, w.index
    item, trace = a.items[i], a.trace(i)
    t = trace["time"]
    dlg = Dialog(w)
    dlg.setWindowTitle(tr("Обработка бланка") + " · " + item["name"])
    dlg.resize(810, 535)
    col = lay(dlg, 15, 9, True)
    start, end = [QLineEdit(str(t[j])) for j in blanks.bounds(item, trace)]
    def preview(*_):
        try:
            values = _values(a, i, start.text(), end.text(), clear.isChecked())
        except ValueError as exc:
            grid.setRowCount(0)
            notice.setText(tr(str(exc)))
            return
        notice.setText("")
        grid.setRowCount(len(values))
        for r, values_row in enumerate(values):
            for k, text in enumerate(values_row):
                grid.setItem(r, k, QTableWidgetItem(text))
    def reset():
        start.setText(str(t[0]))
        end.setText(str(t[-1]))
        preview()
    def commit():
        try:
            if w.a is not a:
                raise ValueError("Проект изменился. Откройте настройки заново.")
            blanks.apply(w.session, i, start.text(), end.text(), anchor.isChecked(), clear_masks=clear.isChecked())
        except ValueError as exc:
            notice.setText(tr(str(exc)))
            return
        dlg.accept()
        w.refresh()
    col.addWidget(row(label("Начало, с"), start, label("Конец, с"), end, button("Вся запись", reset)))
    grid = table(_headers(tr("Канал"), tr("Среднее")), "blank.values", (94, 65, 155, 117, 117, 107), (2, 3, 4))
    grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    col.addWidget(grid, 1)
    anchor = QCheckBox(tr(_ANCHOR))
    anchor.setChecked(bool(item.get("blank_anchor")))
    col.addWidget(anchor)
    clear = QCheckBox(tr(_CLEAR))
    if item.get("blank_masks"):
        clear.setText(clear.text() + f"  ·  {len(item['blank_masks'])}")
        col.addWidget(clear)
        clear.toggled.connect(preview)
    col.addWidget(label(tr(_HINT), "sub", True))
    notice = label("", "flag", True)
    col.addWidget(notice)
    col.addWidget(row(button("Проверить", preview), None, button("Отмена", dlg.reject),
                      button("Применить", commit, "primary")))
    for field in (start, end):
        field.editingFinished.connect(preview)
    preview()
    dlg.exec()
    dlg.deleteLater()


def tk_dialog(d, i):
    import tkinter as tk
    from tkinter import ttk
    from .tk_calibration import _Dialog, _table, _bar, _button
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
            blanks.apply(d.session, i, start.get(), end.get(), anchor.get(), clear_masks=clear.get())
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
