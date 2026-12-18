"""Batch addition of eligible spectra to the external calibration."""

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QLineEdit, QTableWidgetItem,
)

from .dialogs import Dialog
from .controls import button, combo, label, lay, row, select_rows, table


_KINDS = {"spot": "Точка", "profile": "Профиль"}
_ROLES = {"reference": "Стандарт", "sample": "Образец"}


class SpectrumPicker(Dialog):
    """Only currently visible selected rows will be added to the draft."""

    def __init__(self, analysis, references, parent=None, *, control=False, comparison=False):
        super().__init__(parent, layout_key="picker.control" if control else "picker.external")
        self.setWindowTitle("Выбор повторов для контроля" if control else
                            "Образцы сравнения" if comparison else "Добавление внешних эталонов")
        self.resize(750, 510)
        self.a = analysis
        existing = set(references)
        self.ids = [j for j, s in enumerate(analysis.items)
                    if j not in existing and (s.get("unmarked") or s.get("included", True)) and s.get("role") != "blank"]
        self.sources = {j: analysis.trace(j).get("source", "") for j in self.ids}
        has_refs = any(analysis.items[j].get("role") == "reference" for j in self.ids)
        body = lay(self, 15, 9, True)
        body.addWidget(label("Выберите повторы одного контрольного материала" if control else
                             "Выберите спектры для калибровки", "sampleTitle"))
        self.search = QLineEdit(placeholderText="Номер, название или файл")
        self.search.setClearButtonEnabled(True)
        self.role = combo({"all": "Все роли", "reference": "Стандарты", "sample": "Образцы"},
                          "reference" if has_refs else "all")
        self.kind = combo({"all": "Все типы", "spot": "Точки", "profile": "Профили"})
        body.addWidget(row(self.search, self.role, self.kind))
        self.grid = table(["№", "Спектр", "Роль", "Тип", "Файл"], "spectrum-picker", (54, 140, 100, 92, 175), (1, 4))
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        body.addWidget(self.grid, 1)
        self.count = label("", "teal")
        self.standards = button("Все стандарты", self.all_standards, "flat")
        self.standards.setEnabled(has_refs)
        self.select_visible = button("Отметить видимые", self.grid.selectAll, "flat")
        self.clear = button("Снять выделение", self.grid.clearSelection, "flat")
        body.addWidget(row(self.count, None, self.standards, self.select_visible, self.clear))
        body.addWidget(label("Ctrl добавляет строку, Shift выделяет диапазон. Добавятся только выделенные "
                             "строки текущего списка. Уже добавленные и исключённые спектры скрыты.", "sub", True))
        self.add = button("Добавить", self.accept, "primary")
        body.addWidget(row(None, button("Отмена", self.reject), self.add))
        self.search.textChanged.connect(self.refresh)
        self.role.currentIndexChanged.connect(self.refresh)
        self.kind.currentIndexChanged.connect(self.refresh)
        self.grid.itemSelectionChanged.connect(self.update_count)
        self.visible = []
        self.refresh()
        if has_refs and not control:
            self.grid.selectAll()

    @property
    def selection(self):
        return [self.visible[r] for r in sorted(idx.row() for idx in self.grid.selectionModel().selectedRows())]

    def all_standards(self):
        with QSignalBlocker(self.search), QSignalBlocker(self.role), QSignalBlocker(self.kind):
            self.search.clear()
            self.role.setCurrentIndex(self.role.findData("reference"))
            self.kind.setCurrentIndex(self.kind.findData("all"))
        self.refresh()
        self.grid.selectAll()

    def refresh(self):
        query = self.search.text().strip().casefold()
        role, kind = self.role.currentData(), self.kind.currentData()
        keep = set(self.selection)
        previous = self.visible
        self.visible = []
        with QSignalBlocker(self.grid):
            self.grid.setRowCount(0)
            for j in self.ids:
                s = self.a.items[j]
                group = s.get("role", "sample")
                if role not in ("all", group) or kind not in ("all", s["kind"]):
                    continue
                if query not in f"{j+1} {s['name']} {self.sources[j]}".casefold():
                    continue
                r = len(self.visible)
                self.visible.append(j)
                self.grid.insertRow(r)
                for col, text in enumerate((str(j+1), s["name"], _ROLES[group], _KINDS[s["kind"]], self.sources[j])):
                    cell = QTableWidgetItem(text)
                    if col in (0, 2, 3):
                        cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    cell.setToolTip(text)
                    self.grid.setItem(r, col, cell)
            if previous and len(keep) == len(previous) and role == "reference":
                self.grid.selectAll()
            else:
                select_rows(self.grid, [r for r, j in enumerate(self.visible) if j in keep])
        self.update_count()

    def update_count(self):
        n = len(self.selection)
        self.count.setText(f"Выделено {n} из {len(self.visible)}" if self.visible else "Нет совпадений")
        self.add.setEnabled(n > 0)
        self.add.setText(f"Добавить · {n}" if n else "Добавить")

    def accept(self):
        if self.selection:
            super().accept()
