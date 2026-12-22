"""Edit standard uncertainties for one sample and its external standards."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView, QLineEdit, QTableWidgetItem

from .dialogs import Dialog
from .controls import button, label, lay, number, row, shown, table
from .style import isotope


_STALE = "Серия изменилась. Откройте аналитику заново."
_INPUT = "Если дана расширенная неопределённость U в ppm, введите U/k."
_HEADERS = ["№", "Измерение", "Роль", "Материал", "Канал", "Номинал, ppm", "Из карточки", "u, ppm (k = 1)"]


class UncertaintyDialog(Dialog):
    def __init__(self, dialog, entries):
        super().__init__(dialog)
        self.analytics, self.snapshot = dialog, dialog.a
        self.setWindowTitle("Погрешности составов")
        self.setModal(True)
        self.setSizeGripEnabled(True)
        area = self.screen().availableGeometry()
        self.resize(min(960, area.width()-36), min(560, area.height()-70))
        layout = lay(self, 14, 9, True)
        layout.addWidget(label("Стандартная неопределённость состава", "heading", True))
        layout.addWidget(label("Значение из карточки приведено для справки. Оно может отличаться от u "
                               "и не подставляется автоматически. Проверьте единицы и коэффициент охвата. "
                               "Пустое поле означает, что вклад не задан.", "sub", True))

        self.grid = table(_HEADERS, "uncertainty", (36, 120, 96, 95, 55, 96, 95, 116), (1,))
        self.grid.setAccessibleName("Номинальные концентрации и стандартные неопределённости")
        self.grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.grid.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.grid.verticalHeader().setDefaultSectionSize(34)
        self.grid.horizontalHeaderItem(7).setToolTip(_INPUT)
        self.grid.setRowCount(len(entries))
        self.fields = {}
        for j, entry in enumerate(entries):
            i, c = entry["index"], entry["channel"]
            values = [i+1, entry["name"], "Образец" if entry["role"] == "sample" else "Эталон",
                      entry["material"] or "—", isotope(c), shown(entry["ppm"], 10), entry["source"]]
            for col, value in enumerate(values):
                cell = QTableWidgetItem("—" if value is None else str(value))
                cell.setToolTip(cell.text() if col != 5 else str(entry["ppm"]))
                if col in (0, 5, 6):
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.grid.setItem(j, col, cell)
            field = QLineEdit(placeholderText="Не задано")
            field.setAccessibleName(f"№ {i+1} · {entry['name']} · {isotope(c)} · u, ppm")
            field.setToolTip(_INPUT)
            field.setAlignment(Qt.AlignmentFlag.AlignRight)
            if entry["u"] is not None:
                field.setText(str(entry["u"]).replace(".", ","))
            self.grid.setCellWidget(j, 7, field)
            self.fields[i, c] = field
        layout.addWidget(self.grid, 1)
        layout.addWidget(label(_INPUT + " При U = 6 ppm и k = 2 введите 3.", "sub", True))
        self.note = label("", "flag", True)
        self.note.hide()
        layout.addWidget(self.note)
        self.apply_button = button("Применить", self.accept, "primary", "check")
        self.cancel_button = button("Отмена", self.reject)
        layout.addWidget(row(None, self.cancel_button, self.apply_button))

    def accept(self):
        from laicp.uncertainty import set_inputs
        dialog = self.analytics
        owner = dialog.owner
        try:
            if owner.a is not self.snapshot or dialog.a is not self.snapshot:
                raise ValueError(_STALE)
            values = {}
            for j, (key, field) in enumerate(self.fields.items()):
                try:
                    u = number(field)
                    if u is not None and u < 0:
                        raise ValueError("Неопределённость не может быть отрицательной.")
                except ValueError as exc:
                    self.grid.setCurrentCell(j, 7)
                    field.setFocus()
                    field.selectAll()
                    raise ValueError(f"№ {key[0]+1} · {isotope(key[1])} · {exc}") from exc
                values[key] = u
            settings = set_inputs(self.snapshot, dialog.i, values)
            changed = settings != self.snapshot.settings
            if changed:
                owner.session.edit(settings)
        except ValueError as exc:
            self.note.setText(str(exc))
            self.note.show()
            self.layout().activate()
            self.grid.scrollTo(self.grid.currentIndex(), QAbstractItemView.ScrollHint.PositionAtCenter)
            return
        if changed:
            owner.refresh()
            dialog.a = owner.a
            dialog.compute()
        super().accept()


def edit_uncertainties(dialog):
    from laicp.uncertainty import inputs
    try:
        if dialog.owner.a is not dialog.a:
            raise ValueError(_STALE)
        entries = inputs(dialog.a, dialog.i)
        if not entries:
            raise ValueError("Задайте концентрации ВС и эталонов в калибровке.")
    except ValueError as exc:
        dialog.note.setText(str(exc))
        return False
    editor = UncertaintyDialog(dialog, entries)
    try:
        return editor.exec() == Dialog.DialogCode.Accepted
    finally:
        editor.deleteLater()
