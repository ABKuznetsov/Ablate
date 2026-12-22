"""Editable required analytes for the method. All changes remain in the draft."""
from collections import Counter

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QTableWidgetItem, QWidget

from laicp import calibration, review
from .controls import button, combo, label, lay, row, table
from laicp.series import require
from .style import isotope


class RequiredEditor(QWidget):
    changed = Signal()

    def __init__(self, a, parent=None):
        super().__init__(parent)
        self.a = a
        self.choice = combo({"keep": "Без изменений", "auto": "Все аналиты каждой пробы",
                             "manual": "Задать единый список для всех проб"})
        col = lay(self, vertical=True)
        col.addWidget(label(
            "По умолчанию аналиты с сигналом на уровне фона или ниже пропускаются. "
            "Каналы из единого списка или с заданными пределами остаются обязательными.", wrap=True))
        col.addWidget(self.choice)
        self.grid = table(["Требуется", "Канал", "Измерен в пробах", "Назначен ВС", "Нет канала"],
                          "required-analytes", (92, 82, 130, 105, 105))
        col.addWidget(self.grid, 1)
        self.actions = row(button("Выбрать аналиты", lambda: self._check(True)),
                           button("Снять выбор", lambda: self._check(False)), None)
        col.addWidget(self.actions)
        col.addWidget(label(
            "Если требуемый канал отсутствует или назначен ВС, полного расчёта для этой пробы нет. "
            "Остальные каналы по-прежнему рассчитываются.", "sub", True))
        self.choice.currentIndexChanged.connect(self._toggle)
        self.grid.itemChanged.connect(lambda _: self.changed.emit())
        self.set_required(a.settings.get("required_analytes", []))

    def set_required(self, channels):
        mode = "keep" if channels is None else "manual" if channels else "auto"
        if channels is None:
            channels = self.a.settings.get("required_analytes", [])
        measured, internal = Counter(), Counter()
        n = 0
        for i, item in enumerate(self.a.items):
            if item.get("included", True) and review.sample(self.a, i):
                n += 1
                measured.update(self.a.trace(i)["channels"].keys())
                internal.update(calibration.selected_internals(self.a, i))
        self.defaults = {c for c in measured if not internal[c]}
        selected = set(channels) if channels else self.defaults
        self._channels = list(dict.fromkeys([*channels, *measured, *internal]))
        with QSignalBlocker(self.choice), QSignalBlocker(self.grid):
            self.choice.setCurrentIndex(self.choice.findData(mode))
            self.grid.setRowCount(len(self._channels))
            for r, c in enumerate(self._channels):
                for j, text in enumerate(("", isotope(c), f"{measured[c]} / {n}", internal[c], n-measured[c])):
                    cell = QTableWidgetItem(str(text))
                    cell.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                    if j == 0:
                        cell.setFlags(cell.flags() | Qt.ItemIsUserCheckable)
                        cell.setCheckState(Qt.Checked if c in selected else Qt.Unchecked)
                    elif j > 1:
                        cell.setTextAlignment(Qt.AlignCenter)
                    self.grid.setItem(r, j, cell)
        self.grid.setEnabled(mode == "manual")
        self.actions.setEnabled(mode == "manual")

    def _toggle(self):
        active = self.choice.currentData() == "manual"
        self.grid.setEnabled(active)
        self.actions.setEnabled(active)
        self.changed.emit()

    def _check(self, defaults):
        with QSignalBlocker(self.grid):
            for r, c in enumerate(self._channels):
                self.grid.item(r, 0).setCheckState(Qt.Checked if defaults and c in self.defaults else Qt.Unchecked)
        self.changed.emit()

    def required(self):
        if self.choice.currentData() == "keep":
            return None
        if self.choice.currentData() == "auto":
            return []
        channels = [c for r, c in enumerate(self._channels) if self.grid.item(r, 0).checkState() == Qt.Checked]
        require(channels, "Выберите хотя бы один требуемый аналит или отключите единый список.")
        return channels
