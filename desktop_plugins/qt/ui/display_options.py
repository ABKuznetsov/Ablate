"""Display preferences are independent of project revisions and processing settings."""
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QWidget

from .appearance import QSettings
from .controls import frame, label, lay, button, row

_GRAPH = {
    "grid": ("Показывать сетку", (True, False)),
    "line_width": ("Толщина линий", (1.0, .75, 1.25, 1.5, 2.0)),
    "axis_scale": ("Размер подписей осей", (1.0, .9, 1.1, 1.25, 1.5)),
    "sample_scale": ("Размер подписей образцов в серии", (1.0, .75, .9, 1.1, 1.25, 1.5, 1.75, 2.0)),
    "log": ("Шкала Y при импорте", ("auto", "linear", "log")),
}
_EXPORT = {
    "format": ("Формат по умолчанию", ("svg", "pdf", "png")),
    "width": ("Ширина рисунка", (180, 120, 85)),
    "dpi": ("Разрешение PNG", (600, 450, 300)),
    "language": ("Язык подписей", ("en", "ru")),
}
_LABELS = {"auto": "Авто", "linear": "Линейная", "log": "Логарифмическая", "ru": "Русский", "en": "English"}


def _read(group, fields):
    s = QSettings("SCI", "Ablate")
    result = {}
    for key, (_, choices) in fields.items():
        value = str(s.value(f"{group}/{key}", choices[0])).lower()
        # QSettings writes integral floats such as 2.0 to INI as "2".
        result[key] = next((v for v in choices if str(v).lower() == value
                            or isinstance(v, float) and f"{v:g}" == value), choices[0])
    return result


def graph_settings():
    from laicp.graph_options import load
    return {**_read("graphs", _GRAPH), **load()}


def export_settings():
    return _read("export", _EXPORT)


def _caption(key, value):
    if key in ("axis_scale", "sample_scale", "line_width"):
        return f"{value:.0%}"
    if key == "width":
        return f"{value} мм"
    if key == "dpi":
        return f"{value} dpi"
    return _LABELS.get(value, str(value).upper())


def _page(owner, group, fields, note):
    page = QWidget()
    col = lay(page, 5, 12, True)
    card = frame()
    form = QFormLayout(card)
    form.setContentsMargins(15, 14, 15, 14)
    form.setSpacing(14)
    col.addWidget(card)
    col.addWidget(label(note, "sub", True))
    values = _read(group, fields)
    boxes = page.boxes = {}

    def change(key, value):
        settings = QSettings("SCI", "Ablate")
        settings.setValue(f"{group}/{key}", value)
        if group == "graphs":
            owner.update_graph_settings(key)

    for key, (title, choices) in fields.items():
        if key == "grid":
            box = QCheckBox()
            box.setChecked(values[key])
            box.toggled.connect(lambda checked, k=key: change(k, checked))
        else:
            box = QComboBox()
            for v in (sorted(choices) if isinstance(choices[0], (float, int)) else choices):
                box.addItem(_caption(key, v), v)
            box.setCurrentIndex(box.findData(values[key]))
            box.currentIndexChanged.connect(lambda _, k=key, b=box: change(k, b.currentData()))
        box.setAccessibleName(title)
        boxes[key] = box
        form.addRow(label(title, "", True), box)

    def reset():
        for key, box in boxes.items():
            value = fields[key][1][0]
            if isinstance(box, QCheckBox):
                box.setChecked(value)
            else:
                box.setCurrentIndex(box.findData(value))
    col.addWidget(row(button("Восстановить по умолчанию", reset), None))
    col.addStretch()
    return page


def graph_page(owner):
    return _page(owner, "graphs", _GRAPH, "Графики всегда на белом фоне. В режиме «Авто» при импорте "
                 "более восьми каналов включается логарифмическая шкала. Шкалу можно менять нажатием на заголовок оси.")


def export_page(owner):
    return _page(owner, "export", _EXPORT, "Эти параметры используются при открытии окна «Рисунок для статьи». "
                 "Язык подписей не зависит от языка программы.")
