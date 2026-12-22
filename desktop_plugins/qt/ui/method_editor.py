"""Editors for transferable time windows and reference material assignments."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QGridLayout, QLineEdit, QTableWidgetItem, QWidget

from laicp import method
from .controls import button, combo, frame, label, lay, number, row, table
from laicp.language import tr
from .style import isotope


class IntegrationRules(QWidget):
    changed = Signal()

    def __init__(self, a):
        super().__init__()
        self.fields, self.examples = {}, {}
        from laicp.protocol import targets
        for i in targets(a):
            self.examples.setdefault(method.group(a, i), i)
        self.a = a
        area = lay(self, 9, 8, True)
        area.addWidget(label("Задайте время в секундах от начала записи. "
                             "Без отметки сохраняются индивидуальные границы.", "sub", True))
        for key, title in method.GROUPS.items():
            card = frame()
            grid = QGridLayout(card)
            use = QCheckBox(title)
            grid.addWidget(use, 0, 0, 1, 3)
            fields = {}
            for r, (zone, title) in enumerate((("bg", "Фон"), ("signal", "Сигнал")), 1):
                grid.addWidget(label(title), r, 0)
                fields[zone] = []
                for j, caption in enumerate(("Начало, с", "Конец, с"), 1):
                    box = QLineEdit()
                    box.setPlaceholderText(tr(caption))
                    box.setAccessibleName(tr(method.GROUPS[key]) + " · " + tr(title) + " · " + tr(caption))
                    box.setMinimumWidth(55)
                    box.setEnabled(False)
                    use.toggled.connect(box.setEnabled)
                    box.textChanged.connect(lambda: self.changed.emit())
                    grid.addWidget(box, r, j)
                    fields[zone].append(box)
            self.fields[key] = use, fields
            use.toggled.connect(lambda: self.changed.emit())
            area.addWidget(card)
        area.addWidget(label("Изменённые границы требуют повторной проверки.", "sub", True))
        area.addStretch()

    def populate(self, rules):
        for key, (use, fields) in self.fields.items():
            i = self.examples.get(key)
            values = rules.get(key)
            use.setChecked(values is not None)
            if values is None and i is not None:
                values = method.bounds(self.a, i, self.a.items[i])
            for zone, pair in fields.items():
                for j, box in enumerate(pair):
                    box.setText(str(values[zone][j]) if values else "")

    def rules(self):
        return {key: {k: [number(box, False) for box in pair] for k, pair in fields.items()}
                for key, (use, fields) in self.fields.items() if use.isChecked()}


class MaterialRules(QWidget):
    changed = Signal()

    def __init__(self, a):
        super().__init__()
        self.a = a
        self.boxes = {}
        col = lay(self, 8, 8, True)
        col.addWidget(label("Выберите материал для каждого аналита. Используются только эталоны, "
                            "доступные пробе. Концентрации ВС берутся из проекта.", "sub", True))
        self.grid = table(["Канал", "Внешний эталон"], "method.refs", (95, 220), (1,))
        col.addWidget(self.grid, 1)
        col.addWidget(row(button("Из привязок серии", self.capture),
                          button("Очистить", lambda: self.populate({})), None))
        self.note = label("", "sub", True)
        col.addWidget(self.note)

    def populate(self, rules):
        names = {m: m for m in self.a.materials.values() if m}
        self.note.setText("" if names else tr("Сначала выберите материалы в калибровке."))
        channels = dict.fromkeys(c for i in range(len(self.a.items)) for c in self.a.trace(i)["channels"])
        channels.update(rules)
        self.grid.setRowCount(0)
        self.grid.setRowCount(len(channels))
        self.boxes.clear()
        for row_id, c in enumerate(channels):
            cell = QTableWidgetItem(isotope(c))
            cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.grid.setItem(row_id, 0, cell)
            choices = {"": tr("Без изменений"), **names}
            if c in rules and rules[c] not in choices:
                choices[rules[c]] = tr("Недоступен") + " · " + rules[c]
            box = combo(choices, rules.get(c, ""))
            box.setAccessibleName(isotope(c))
            box.currentIndexChanged.connect(lambda: self.changed.emit())
            self.grid.setCellWidget(row_id, 1, box)
            self.boxes[c] = box
        self.changed.emit()

    def capture(self):
        seen = {}
        for i, item in enumerate(self.a.items):
            if (i not in self.a.references and item.get("included", True)
                    and item.get("role", "sample") == "sample"):
                for c, ids in item.get("element_references", {}).items():
                    seen.setdefault(c, set()).update(self.a.materials[j] for j in ids)
        unique = {c: next(iter(names)) for c, names in seen.items() if len(names) == 1 and "" not in names}
        self.populate(unique)
        self.note.setText(tr("Каналов с однозначным материалом") + f" · {len(unique)}")

    def rules(self):
        return {c: box.currentData() for c, box in self.boxes.items() if box.currentData()}
