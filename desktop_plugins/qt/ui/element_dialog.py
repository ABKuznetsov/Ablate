"""Restrict individual analytes to a subset of explicitly assigned standards."""
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QAbstractItemView, QComboBox, QTableWidgetItem

from .dialogs import Dialog
from laicp import calibration
from .controls import button, isotope, label, lay, row, table


class ElementDialog(Dialog):
    def __init__(self, owner, indices):
        super().__init__(owner)
        self.session = owner.session
        self.a = a = self.session.analysis
        self.setWindowTitle("Эталоны по аналитам")
        self.setSizeGripEnabled(True)
        self.resize(820, 540)
        samples = [i for i in dict.fromkeys(indices)
                   if i not in a.references and a.items[i].get("role", "sample") == "sample"]
        self.indices = [i for i in samples if a.items[i].get("reference_ids")]
        self.links = {i: dict(a.items[i].get("element_references", {})) for i in self.indices}
        body = lay(self, 15, 10, True)
        body.addWidget(label("Внешние эталоны для отдельных каналов", "heading"))
        self.scope = QComboBox()
        self.scope.setAccessibleName("Измерение")
        self.scope.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        if len(self.indices) > 1:
            self.scope.addItem("Все выбранные пробы с ручной привязкой", -1)
        for i in self.indices:
            self.scope.addItem(f"№ {i+1}  ·  {a.items[i]['name']}", i)
        body.addWidget(self.scope)
        if len(samples) != len(self.indices) or not self.indices:
            body.addWidget(label("Для проб без ручной привязки сначала выберите внешние эталоны "
                                 "в окне «Привязка эталонов». Такие пробы здесь пропущены.", "flag", True))
        body.addWidget(label("Отметьте эталоны в строке аналита. Пустая строка использует общую привязку пробы. "
                             "Заданные концентрации внутренних стандартов не меняются.", "sub", True))
        self.grid = table([], "element-standards", (96, 130))
        self.grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.grid.setProperty("translateStatusColumns", [1])
        self.grid.horizontalHeader().setDefaultSectionSize(145)
        self.grid.setAccessibleName("Каналы и внешние эталоны")
        body.addWidget(self.grid, 1)
        self.note = label("", "sub", True)
        body.addWidget(self.note)
        self.apply_button = button("Применить", self.accept, "primary")
        self.reset = button("Как у пробы", self.reset_channel)
        body.addWidget(row(self.reset, None, button("Отмена", self.reject), self.apply_button))
        self.scope.currentIndexChanged.connect(self.load)
        self.grid.cellChanged.connect(self.change)
        self.load()

    def load(self):
        a = self.a
        i = self.scope.currentData()
        self.targets = self.indices if i in (None, -1) else [i]
        self.channels, self.refs = [], []
        if self.targets:
            first = self.targets[0]
            analytes = [set(a.trace(k)["channels"]) - set(calibration.selected_internals(a, k))
                        for k in self.targets]
            common = set.intersection(*analytes)
            self.channels = [c for c in a.trace(first)["channels"] if c in common]
            ids = set.intersection(*(set(a.items[k]["reference_ids"]) for k in self.targets))
            self.refs = [j for j in a.items[first]["reference_ids"] if j in ids]
        grid = self.grid
        with QSignalBlocker(grid):
            grid.clear()
            grid.setColumnCount(len(self.refs) + 2)
            grid.setHorizontalHeaderLabels(["Аналит", "Привязка", *[
                f"№ {j+1} · {a.materials[j] or a.items[j]['name']}" for j in self.refs]])
            for col, j in enumerate(self.refs, 2):
                header = grid.horizontalHeaderItem(col)
                header.setToolTip(header.text() + "\n" + a.items[j]["name"])
            grid.setRowCount(len(self.channels))
            for r, c in enumerate(self.channels):
                grid.setItem(r, 0, QTableWidgetItem(isotope(c)))
                grid.setItem(r, 1, QTableWidgetItem())
                for col, j in enumerate(self.refs, 2):
                    cell = QTableWidgetItem()
                    cell.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                    if c not in a.trace(j)["channels"] or c not in a.references[j]:
                        cell.setText("—")
                        cell.setToolTip("Канал не измерен или не задано содержание в эталоне.")
                        cell.setFlags(Qt.ItemIsSelectable)
                    grid.setItem(r, col, cell)
                self.paint_row(r)
            if self.channels:
                grid.setCurrentCell(0, 0)
        self.reset.setEnabled(bool(self.channels))
        if not self.indices:
            note = "Выберите образцы с ручной привязкой внешних эталонов."
        elif not self.channels or not self.refs:
            note = "Нет общих аналитов или эталонов. Выберите отдельную пробу."
        elif len(self.targets) > 1:
            note = ("Показаны только общие каналы и эталоны. Изменение строки заменит её привязку "
                    "для всех выбранных проб. Остальные строки сохранятся.")
        else:
            note = "Прочерк означает, что канал не измерен или содержание в эталоне не задано."
        self.note.setText(note)
        self.update_button()

    def paint_row(self, r):
        c = self.channels[r]
        states = {frozenset(self.links[i].get(c, ())) for i in self.targets}
        status = "Разные" if len(states) > 1 else "Вручную" if any(states) else "Как у пробы"
        with QSignalBlocker(self.grid):
            self.grid.item(r, 1).setText(status)
            for col, j in enumerate(self.refs, 2):
                selected = {j in group for group in states}
                state = Qt.PartiallyChecked if len(selected) > 1 else Qt.Checked if True in selected else Qt.Unchecked
                self.grid.item(r, col).setCheckState(state)

    def change(self, r, col):
        if col < 2:
            return
        ids = [j for k, j in enumerate(self.refs, 2) if self.grid.item(r, k).checkState() == Qt.Checked]
        self.assign(r, ids)

    def reset_channel(self):
        if self.grid.currentRow() >= 0:
            self.assign(self.grid.currentRow(), [])

    def assign(self, r, ids):
        c = self.channels[r]
        for i in self.targets:
            if ids:
                self.links[i][c] = ids.copy()
            else:
                self.links[i].pop(c, None)
        self.paint_row(r)
        self.update_button()

    def update_button(self):
        self.apply_button.setEnabled(any(self.links[i] != self.a.items[i].get("element_references", {})
                                         for i in self.indices))

    def accept(self):
        if not self.apply_button.isEnabled():
            return
        if self.session.analysis is not self.a:
            self.note.setText("Серия изменилась. Откройте настройки заново.")
            return
        contract = self.parent().contract
        try:
            settings = contract.calibration_editor_state(self.a)
            for i, links in self.links.items():
                item = settings["items"][i]
                if links:
                    item["element_references"] = links
                else:
                    item.pop("element_references", None)
            contract.commit_calibration(self.a, settings, bindings_only=True)
        except ValueError as exc:
            self.note.setText(str(exc))
            return
        super().accept()
