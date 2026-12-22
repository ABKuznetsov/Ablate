"""Qt blank interval editor using the same statistics as Tk."""
from laicp import blanks
from laicp.blank_editor import _ANCHOR, _CLEAR, _HINT, _headers, _values


def qt_dialog(w):
    from .controls import Dialog, table, row, label, button, lay
    from laicp.language import tr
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
            begin, finish = blanks.seconds(start.text(), end.text())
            w.contract.dispatch("set_blank_window", index=i, begin=begin, end=finish,
                                anchor=anchor.isChecked(), clear_exclusions=clear.isChecked())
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
