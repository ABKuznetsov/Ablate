"""Automatic interval and spike options for the Qt workbench."""
from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QCheckBox, QFormLayout, QGridLayout, QGroupBox, QLineEdit, QMessageBox

from laicp import auto_spikes, ui_auto
from .controls import button, combo, label, lay, row
from .dialogs import Dialog, settings


class AutoDialog(Dialog):
    def __init__(self, owner, scope="current", operation=None):
        super().__init__(owner, layout_key="intervals.auto")
        self.language = 0 if owner.ui_language == "ru" else 1
        self.plan = ui_auto.AutoIntervals(owner.contract, owner.index, owner.selected_indices(),
                                         plugin=bool(settings().value("commands/intervals", "", type=str)))
        self.request = None
        self.lock_changed = False
        self.setWindowTitle(self.text(ui_auto.TITLE))
        self.resize(590, 520)
        layout = lay(self, 14, 9, True)

        self.operation = combo(self.labels(ui_auto.OPERATIONS), operation or self.plan.initial_operation(scope))
        self.scope = combo(self.labels(ui_auto.SCOPES), scope)
        selection = QFormLayout()
        selection.addRow(self.field("operation"), self.operation)
        selection.addRow(self.field("scope"), self.scope)
        layout.addLayout(selection)
        self.status = label("", "sub", True)
        layout.addWidget(self.status)

        boundaries = QGroupBox(self.field("windows"))
        boundary_fields = lay(boundaries, 9, 5, True)
        self.protect = QCheckBox(self.field("protect"))
        policy = owner.contract.snapshot().changes["interval_policy"]
        self.protect.setChecked(policy["protect"])
        self.limit = QCheckBox(self.field("limit"))
        self.limit.setChecked(policy["limit_spots"])
        boundary_fields.addWidget(self.protect)
        boundary_fields.addWidget(self.limit)
        options = auto_spikes.settings()
        margins = QGridLayout()
        margins.addWidget(label(self.field("margins")), 0, 0)
        for column, name in enumerate(("leading", "trailing"), 1):
            margins.addWidget(label(self.field(name)), 0, column)
        self.margins = []
        for i, name in enumerate(("background", "signal"), 1):
            margins.addWidget(label(self.field(name)), i, 0)
            editors = []
            for column, value in enumerate(options.margins[i-1], 1):
                edit = QLineEdit(str(value).removesuffix(".0"))
                edit.setAccessibleName(self.field(name) + " · " + self.field(("leading", "trailing")[column-1]))
                edit.setMaximumWidth(100)
                margins.addWidget(edit, i, column)
                editors.append(edit)
            self.margins.append(editors)
        margins.setColumnStretch(3, 1)
        boundary_fields.addLayout(margins)
        layout.addWidget(boundaries)

        spikes = QGroupBox(self.field("spikes"))
        fields = QFormLayout(spikes)
        self.search_spikes = QCheckBox(self.field("search_spikes"))
        self.search_spikes.setChecked(options.search_spikes)
        fields.addRow(self.search_spikes)
        self.level = combo(self.labels(auto_spikes.LEVELS), options.level)
        self.policy = combo(self.labels(auto_spikes.CHOICES), options.policy)
        fields.addRow(self.field("level"), self.level)
        fields.addRow(self.field("policy"), self.policy)
        layout.addWidget(spikes)

        self.note = label("", "sub", True)
        layout.addWidget(self.note)
        layout.addStretch(1)
        self.run = button(self.field("run"), lambda: self.submit(True), "primary")
        layout.addWidget(row(button(self.field("save"), lambda: self.submit(False)), None,
                             button(self.field("cancel"), self.reject), self.run))
        self.operation.currentIndexChanged.connect(self.update_scope)
        self.scope.currentIndexChanged.connect(self.update_count)
        self.protect.toggled.connect(self.update_count)
        self.search_spikes.toggled.connect(self.update_count)
        self.update_scope()

    def text(self, value):
        return value[self.language]

    def field(self, key):
        return self.text(ui_auto.LABELS[key])

    def labels(self, choices):
        return {key: self.text(value) for key, value in choices.items()}

    def update_scope(self):
        operation = self.operation.currentData()
        scope = self.scope.currentData()
        with QSignalBlocker(self.scope):
            self.scope.clear()
            for key in ui_auto.scope_keys(operation):
                self.scope.addItem(self.text(ui_auto.SCOPES[key]), key)
            self.scope.setCurrentIndex(max(0, self.scope.findData(scope)))
        self.protect.setEnabled(operation == "mark")
        builtin_mark = operation == "mark" and not self.plan.plugin
        self.limit.setEnabled(builtin_mark)
        self.search_spikes.setEnabled(builtin_mark)
        for editor in (edit for pair in self.margins for edit in pair):
            editor.setEnabled(builtin_mark)
        self.update_count()

    def update_count(self):
        operation, scope = self.operation.currentData(), self.scope.currentData()
        search = self.search_spikes.isChecked()
        self.level.setEnabled(operation == "review" or (search and not self.plan.plugin))
        self.policy.setEnabled(operation == "mark" and search and not self.plan.plugin)
        selection = self.plan.scope(operation, scope, self.protect.isChecked(), search)
        note = self.plan.note(operation, scope, search)
        self.note.setText(self.text(note) if note else "")
        self.note.setVisible(bool(note))
        self.status.setText(self.text(("Подходит {0} из {1}", "{0} of {1} eligible"))
                            .format(selection.eligible, len(selection.indices)))
        self.run.setEnabled(bool(selection.eligible))

    def submit(self, execute):
        operation, scope = self.operation.currentData(), self.scope.currentData()
        search = self.search_spikes.isChecked()
        selection = self.plan.scope(operation, scope, self.protect.isChecked(), search)
        if execute and not selection.eligible:
            return
        try:
            margins = ui_auto.parse_margins([[edit.text() for edit in pair] for pair in self.margins])
            self.lock_changed = self.plan.save(self.level.currentData(), self.policy.currentData(),
                                               self.protect.isChecked(), self.limit.isChecked(),
                                               search_spikes=search, margins=margins)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        if execute:
            self.request = operation, scope, selection.indices
        super().accept()

