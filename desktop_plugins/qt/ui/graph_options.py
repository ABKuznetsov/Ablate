"""Native controls for the shared graph appearance preferences."""
from PySide6.QtCore import QSignalBlocker
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog, QFormLayout, QLineEdit

from laicp import graph_options as spec
from laicp.notation import isotope
from .controls import button, combo, label, lay, row
from .dialogs import Dialog


def show(owner):
    lang = owner.ui_language == "en"
    current = spec.load()
    colours = current["colors"].copy()
    dialog = Dialog(owner, layout_key="graphs.axes")
    dialog.setWindowTitle(spec.TITLE[lang])
    layout = lay(dialog, 12, 8, True)
    form = QFormLayout()
    layout.addLayout(form)
    step = QLineEdit("" if current["x_step"] is None else str(current["x_step"]))
    notation = combo(spec.FORMATS, current["y_notation"])
    form.addRow(spec.X_STEP[lang], step)
    form.addRow(spec.Y_FORMAT[lang], notation)
    if owner.a.items:
        channel = combo({k:isotope(k) for k in owner.colors}, owner.channel)
    else:
        channel = combo({})
    colour = QLineEdit(placeholderText="#RRGGBB")
    form.addRow(spec.COLORS[lang], channel)
    note = label("", "sub", True)

    def render():
        key = channel.currentData()
        with QSignalBlocker(colour):
            colour.setText(colours.get(key, owner.colors.get(key, "") if key else ""))

    def change(text):
        key = channel.currentData()
        if key:
            colours[key] = text

    def choose():
        picked = QColorDialog.getColor(QColor(colour.text()), dialog)
        if picked.isValid():
            colour.setText(picked.name())

    def reset():
        key = channel.currentData()
        if key:
            colours.pop(key, None)
            from .style import PALETTE
            with QSignalBlocker(colour):
                colour.setText(spec.palette(owner.colors, PALETTE, {})[key])

    picker = button("Выбрать…" if not lang else "Choose…", choose)
    restore = button("По умолчанию" if not lang else "Default", reset)
    form.addRow("", row(colour, picker, restore))
    for widget in (channel, colour, picker, restore):
        widget.setEnabled(bool(channel.count()))
    channel.currentIndexChanged.connect(render)
    colour.textChanged.connect(change)
    render()
    layout.addWidget(note)

    def apply():
        try:
            spec.save(step.text(), notation.currentData(), colours)
            owner.update_graph_settings("axes")
            owner.refresh()
        except (ValueError, OSError) as exc:
            note.setText(str(exc))
            return
        dialog.accept()

    layout.addWidget(row(None, button("Отмена" if not lang else "Cancel", dialog.reject),
                         button("Применить" if not lang else "Apply", apply, "primary")))
    dialog.exec()

