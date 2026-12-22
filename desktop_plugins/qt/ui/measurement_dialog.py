"""Edit acquisition settings in one reversible workbench command."""

from PySide6.QtWidgets import QCheckBox, QFormLayout, QLineEdit, QMessageBox

from .dialogs import Dialog
from .controls import button, combo, frame, label, lay, number, row, gas_fields
from laicp.shell import KINDS, ROLES


class MeasurementDialog(Dialog):
    def __init__(self, shell, index, parent=None):
        super().__init__(parent)
        self.shell, self.index = shell, index
        analysis = shell.session.analysis
        item = analysis.items[index]
        self.original_speed = item["speed"]
        trace = analysis.trace(index)
        meta = trace.get("metadata", {})

        self.setWindowTitle("Параметры измерения")
        self.setModal(True)
        self.setMinimumWidth(420)
        root = lay(self, 16, 10, True)
        root.addWidget(label(item["name"], "sampleTitle", True))
        details = "  ·  ".join(filter(None, (meta.get("instrument"), meta.get("acquired"))))
        root.addWidget(label("\n".join(filter(None, (trace["source"], details))), "sub", True))

        panel = frame()
        root.addWidget(panel)
        self.form = QFormLayout(panel)
        self.form.setSpacing(9)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.kind = combo(KINDS, item["kind"])
        self.role = combo(ROLES, item.get("role", "sample"))
        self.laser = QLineEdit(placeholderText="Не задана")
        self.speed = QLineEdit(placeholderText="Не задана")
        for field, key in ((self.laser, "laser"), (self.speed, "speed")):
            if item[key] is not None:
                field.setText(str(item[key]).replace(".", ","))
        self.form.addRow("Тип измерения", self.kind)
        self.form.addRow("Роль", self.role)
        self.form.addRow("Частота лазера, Гц", self.laser)
        self.form.addRow("Скорость, мкм/с", self.speed)
        self.form.addRow(label("Газы всей серии · поиск наложений", "sub"))
        self.gas_boxes = gas_fields(self.form, analysis.settings)

        self.same = QCheckBox()
        root.addWidget(self.same)
        root.addWidget(label("Включая стандарты, кроме холостых проб.", "sub"))
        self.apply_button = button("Применить", self.accept, "primary", "check")
        self.apply_button.setDefault(True)
        root.addWidget(row(None, button("Отмена", self.reject), self.apply_button))
        self.kind.currentIndexChanged.connect(self._update_kind)
        self._update_kind()

    def _update_kind(self):
        profile = self.kind.currentData() == "profile"
        self.form.setRowVisible(self.speed, profile)
        self.same.setText("Применить частоту и скорость ко всем профилям" if profile
                          else "Применить частоту ко всем точкам")
        self.adjustSize()

    def accept(self):
        try:
            kind = self.kind.currentData()
            laser = number(self.laser)
            speed = number(self.speed) if kind == "profile" else self.original_speed
            self.shell.measurement(self.index, kind, self.role.currentData(), laser, speed,
                                   same_kind=self.same.isChecked(),
                                   gases={k: box.currentData() for k, box in self.gas_boxes.items()})
        except ValueError as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        super().accept()
