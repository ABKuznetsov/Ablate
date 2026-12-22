"""Assign external and internal standards in a single reversible edit."""

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFrame, QLineEdit, QMessageBox, QSizePolicy, QTableWidgetItem,
)

from .dialogs import Dialog
from laicp import calibration, units
from .controls import (_Concentration, _internal_ppm, _internal_units, button, combo, isotope,
                       label, lay, row, shown, table)
from laicp.language import tr
from .panels import split
from laicp.shell import KINDS


_CHECKED = Qt.CheckState.Checked
_UNCHECKED = Qt.CheckState.Unchecked
_MISSING = {"spot": "Нет точечного эталона", "profile": "Нет профильного эталона"}


def _missing_note(kinds):
    if len(kinds) == 2:
        return "Точки и профили останутся без калибровки. Добавьте эталоны обоих типов."
    if "spot" in kinds:
        return "Точки останутся без калибровки. Добавьте точечный эталон."
    return "Профили останутся без калибровки. Добавьте профильный эталон."


class _Picker(QFrame):
    """A missing assignment means automatic, an explicit empty list means off."""

    changed = Signal()

    def __init__(self, key, title, headers, rows, *, ref_kinds=None, unit_box=None, automatic_ids=None):
        super().__init__()
        self.setObjectName("panel")
        self.key = key
        self.ref_kinds = ref_kinds
        self.ids = list(rows)
        self.automatic_ids = set(rows) if automatic_ids is None else set(automatic_ids)
        self.fields = {}
        internal = key == "internal_ids"
        col = lay(self, 10, 7, True)
        heading = label(title, "heading", True)
        if unit_box is not None:
            heading = row(heading, unit_box)
            heading.layout().setStretch(0, 1)
        col.addWidget(heading)
        automatic = "Все настроенные ВС" if internal else "Все выбранные в калибровке"
        self.mode = combo({"auto": "Авто по типу" if ref_kinds is not None else automatic,
                           "manual": "Указать вручную",
                           "none": "Без внутренних стандартов" if internal else "Без калибровки"})
        if automatic_ids is not None:
            self.mode.setItemText(0, "Авто · образцы сравнения")
        self.mode.setPlaceholderText("Разные привязки · не менять")
        self.mode.setAccessibleName(title)
        self.mode.setMinimumContentsLength(12)
        self.mode.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        col.addWidget(self.mode)
        self.grid = (table(headers, "binding.internal", (96, 155), (1,)) if internal else
                     table(headers, "binding.external", (124, 84, 106), (0, 2)))
        self.grid.setAccessibleName(title)
        if not internal:
            self.grid.setProperty("translateStatusColumns", [1])
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.grid.setMinimumHeight(75)
        self.grid.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        if internal:
            self.grid.verticalHeader().setDefaultSectionSize(35)
        self.grid.setRowCount(len(rows))
        for r, (index, values) in enumerate(rows.items()):
            for c, text in enumerate(values):
                cell = QTableWidgetItem(text)
                cell.setToolTip(text)
                self.grid.setItem(r, c, cell)
            if internal:
                field = QLineEdit()
                field.setAccessibleName(f"{isotope(index)} · {headers[1]}")
                field.textEdited.connect(lambda _, box=field: box.setToolTip(""))
                self.fields[index] = field
                self.grid.setCellWidget(r, 1, field)
        col.addWidget(self.grid, 1)
        self.note = label("", "sub", True)
        col.addWidget(self.note)
        self.mode.setVisible(bool(rows))
        self.grid.setVisible(bool(rows))
        if not rows:
            col.addStretch()
        self.mode.currentIndexChanged.connect(self._display)
        self.grid.itemChanged.connect(self._check)

    def load(self, items):
        bindings = {tuple(s[self.key]) if self.key in s else None for s in items}
        self.mode.setEnabled(bool(items))
        self.manual = set()
        mode = None
        if self.ids and len(bindings) == 1:
            ids = bindings.pop()
            mode = "auto" if ids is None else "manual" if ids else "none"
            self.manual = set(ids or ())
        self.initial = mode, self.manual.copy()
        if self.ref_kinds is not None:
            # Preview the automatic choice even when switching from pinned
            # references. Mixed manual/automatic rows stay unchanged by default.
            self.kinds = {s["kind"] for s in items}
            self.missing = self.kinds - {self.ref_kinds[j] for j in self.automatic_ids}
            self.mixed = {}
            if mode is None and items:
                for index, kind in self.ref_kinds.items():
                    used = {index in s[self.key] if self.key in s else index in self.automatic_ids and kind == s["kind"] for s in items}
                    self.mixed[index] = (Qt.CheckState.PartiallyChecked if len(used) > 1
                                         else _CHECKED if True in used else _UNCHECKED)
        with QSignalBlocker(self.mode):
            self.mode.setCurrentIndex(self.mode.findData(mode) if mode else -1)
        self._display()

    def _display(self):
        mode = self.mode.currentData()
        with QSignalBlocker(self.grid):
            for r, index in enumerate(self.ids):
                cell = self.grid.item(r, 0)
                flags = Qt.ItemFlag.ItemIsUserCheckable
                cell.setFlags(flags | Qt.ItemFlag.ItemIsEnabled if mode == "manual" else flags)
                checked = mode == "auto" or (mode == "manual" and index in self.manual)
                state = _CHECKED if checked else _UNCHECKED
                if self.ref_kinds is not None:
                    if mode == "auto":
                        state = (_UNCHECKED if self.ref_kinds[index] not in self.kinds else
                                 _CHECKED if len(self.kinds) == 1 else Qt.CheckState.PartiallyChecked)
                    elif mode is None:
                        state = self.mixed.get(index, _UNCHECKED)
                if mode == "auto" and index not in self.automatic_ids:
                    state = _UNCHECKED
                cell.setCheckState(state)
                if self.fields:
                    self.fields[index].setEnabled(checked)
        self.valid = mode != "manual" or bool(self.manual)
        if self.ref_kinds is not None and self.missing and (mode == "auto" or not self.ids):
            text = _missing_note(self.missing) + " Обработка → Стандарты…"
        elif not self.ids:
            what = "внутренние стандарты" if self.key == "internal_ids" else "внешние эталоны"
            text = f"Выберите {what} в меню «Обработка → Стандарты…»."
        elif not self.mode.isEnabled():
            text = "Выделите образцы слева."
        elif not self.valid:
            text = "Отметьте хотя бы одну строку."
        elif mode is None:
            text = "Выберите режим, чтобы задать общую привязку."
        elif mode == "none":
            text = ("Сохранённые содержания ВС останутся в проекте." if self.fields else
                    "Для этих образцов внешние эталоны не используются.")
        elif self.fields:
            text = "Оставьте поле «Разные» пустым, чтобы сохранить значения."
        elif mode == "manual":
            text = "Будут использованы только отмеченные эталоны."
        elif self.ref_kinds is not None:
            text = ("Частичная отметка — эталон подходит только части выделенных образцов."
                    if len(self.kinds) > 1 else "Учитываются только эталоны того же типа, что и образец.")
        else:
            text = "При изменении калибровки список обновится."
        self.note.setText(text)
        self.changed.emit()

    def _check(self):
        self.manual = {index for r, index in enumerate(self.ids)
                       if self.grid.item(r, 0).checkState() == _CHECKED}
        self._display()

    def write(self, item):
        mode = self.mode.currentData()
        if (mode, self.manual) == self.initial:
            return
        if mode == "auto":
            item.pop(self.key, None)
        elif mode == "none":
            item[self.key] = []
        elif mode == "manual":
            item[self.key] = [index for index in self.ids if index in self.manual]


class BindingDialog(Dialog):
    def __init__(self, session, i, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Привязка образцов к эталонам и внутренним стандартам")
        self.setModal(True)
        self.resize(1110, 650)
        self.setMinimumSize(920, 505)
        self.contract = parent.contract
        self.unit = getattr(parent, "unit", "ppm")
        unit = units.title(self.unit)
        self.a = a = session.analysis
        by_kind = a.cal.get("reference_mode") == "kind"
        self.sample_ids = [j for j, s in enumerate(a.items)
                           if j not in a.references and s.get("role", "sample") == "sample"]
        root = lay(self, 15, 11, True)
        samples = QFrame()
        samples.setObjectName("panel")
        left = lay(samples, 10, 8, True)
        self.grid = table(["№", "Измерение", "Тип", "Внешний эталон", "ВС и содержание, " + unit],
                          "binding.samples", (46, 135, 90, 146, 165), (1, 3, 4))
        self.select_all = button("Все", self.grid.selectAll, "flat")
        self.select_spots = button("Точки", lambda: self.select_kind("spot"), "flat")
        self.select_profiles = button("Профили", lambda: self.select_kind("profile"), "flat")
        left.addWidget(row(label("Образцы", "heading"), None, self.select_all,
                           self.select_spots, self.select_profiles))
        self.grid.setAccessibleName("Измерения образцов и текущие привязки")
        self.grid.setProperty("translateStatusColumns", [2, 3])
        self.grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.grid.setRowCount(len(self.sample_ids))
        for r, index in enumerate(self.sample_ids):
            item = a.items[index]
            refs = calibration.assigned(a, index)
            external = "  ·  ".join(self._name(j) for j in refs) or "Без калибровки"
            if by_kind and not refs and "reference_ids" not in item:
                external = _MISSING[item["kind"]]
            internal = self._internal_text(index)
            for c, text in enumerate((str(index + 1), item["name"], KINDS[item["kind"]], external, internal)):
                cell = QTableWidgetItem(text)
                cell.setToolTip(text)
                if c == 3 and len(refs) > 1:
                    prefix = "Авто · №" if "reference_ids" not in item else "№"
                    cell.setText(prefix + ", ".join(str(j+1) for j in refs))
                self.grid.setItem(r, c, cell)
        left.addWidget(self.grid, 1)
        left.addWidget(label("Ctrl добавляет строку к выделению, Shift выделяет диапазон.", "sub", True))

        rows = {j: (self._name(j), KINDS[a.items[j]["kind"]], a.materials.get(j) or "—")
                for j in a.references}
        self.external = _Picker("reference_ids", "Внешние эталоны", ["Эталон", "Тип", "Материал"], rows,
                                ref_kinds={j: a.items[j]["kind"] for j in rows} if by_kind else None,
                                automatic_ids=([j for j in rows if a.items[j].get("comparison")]
                                               if a.cal.get("comparison_only") else None))
        self.unit_box = _internal_units(self.unit)
        self.internal = _Picker("internal_ids", "Внутренние стандарты (ВС)", ["Канал", "Содержание, " + unit],
                                {c: (isotope(c),) for c in a.internals}, unit_box=self.unit_box)
        self.unit_box.currentIndexChanged.connect(self.change_internal_unit)
        self.mode, self.refs = self.external.mode, self.external.grid
        self.internal_mode, self.fields = self.internal.mode, self.internal.fields
        more_refs = len(a.references) > len(a.internals) + 2
        sizes = [325 if more_refs else 275, 245 if more_refs else 275]
        if bool(a.references) != bool(a.internals):
            sizes = [440 if a.references else 115, 440 if a.internals else 115]
        right = split("binding.standards", [self.external, self.internal], sizes, vertical=True)
        right.setStretchFactor(1, 1)
        root.addWidget(split("binding.samples", [samples, right], [665, 405]), 1)
        self.count = label("", "teal")
        self.apply_button = button("Применить к выделенным", self.accept, "primary", "check")
        root.addWidget(row(self.count, None, button("Отмена", self.reject), self.apply_button))
        self.grid.itemSelectionChanged.connect(self._load_selection)
        if self.sample_ids:
            r = self.sample_ids.index(i) if i in self.sample_ids else 0
            self.grid.setCurrentCell(r, 1)
            self.grid.scrollToItem(self.grid.item(r, 1))
        else:
            self._load_selection()
        self.external.changed.connect(self._update_button)
        self.internal.changed.connect(self._update_button)
        self.ensurePolished()
        self.setMinimumHeight(max(505, self.minimumSizeHint().height() + 60))

    def _name(self, index):
        return f'№{index + 1}  {self.a.items[index]["name"]}'

    def _internal_text(self, index):
        return "  ·  ".join(
            f"{isotope(c)}  {shown(units.convert(calibration.internal_value(self.a, index, c), self.unit))}"
            for c in calibration.selected_internals(self.a, index)) or tr("Без ВС")

    def select_kind(self, kind):
        model = self.grid.model()
        selected = QItemSelection()
        for r, index in enumerate(self.sample_ids):
            if self.a.items[index]["kind"] == kind:
                selected.select(model.index(r, 0), model.index(r, self.grid.columnCount() - 1))
        self.grid.selectionModel().select(selected, QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def _load_selection(self):
        self.selection = [self.sample_ids[idx.row()] for idx in self.grid.selectionModel().selectedRows()]
        self.count.setText(f"Выделено {len(self.selection)} из {len(self.sample_ids)}"
                           if self.sample_ids else "В серии нет образцов для привязки.")
        items = [self.a.items[j] for j in self.selection]
        self.external.load(items)
        self.internal.load(items)
        self.initial = {}
        self.original_ppm = {}
        for channel, field in self.fields.items():
            values = {calibration.internal_value(self.a, j, channel) for j in self.selection}
            value = next(iter(values)) if len(values) == 1 else None
            self.original_ppm[channel] = value
            field.setPlaceholderText("Разные · не менять" if len(values) > 1 else "Не задано")
            amount = _Concentration(value, self.unit) if value is not None else None
            field.setText(amount.display.replace(".", ",") if amount else "")
            field.setToolTip(amount.hint if amount else "")
            self.initial[channel] = field.text()
        self._update_button()

    def change_internal_unit(self):
        new = self.unit_box.currentData()
        if not new or new == self.unit:
            return
        edited = {}
        try:
            for c, field in self.fields.items():
                if field.text().strip() != self.initial[c]:
                    edited[c] = _internal_ppm(field.text(), self.unit)
        except ValueError as exc:
            with QSignalBlocker(self.unit_box):
                self.unit_box.setCurrentIndex(self.unit_box.findData(self.unit))
            self.internal.note.setText(isotope(c) + " · " + tr(str(exc)))
            field.setFocus()
            return
        self.unit = new
        title = units.title(new)
        self.grid.horizontalHeaderItem(4).setText(tr("ВС и содержание, " + title))
        self.internal.grid.horizontalHeaderItem(1).setText(tr("Содержание, " + title))
        for r, index in enumerate(self.sample_ids):
            cell = self.grid.item(r, 4)
            cell.setText(self._internal_text(index))
            cell.setToolTip(cell.text())
        for c, field in self.fields.items():
            initial = self.original_ppm[c]
            old = _Concentration(initial, new) if initial is not None else None
            self.initial[c] = old.display.replace(".", ",") if old else ""
            field.setAccessibleName(isotope(c) + " · " + tr("Содержание, " + title))
            value = edited.get(c, initial)
            amount = _Concentration(value, new) if value is not None else None
            if c in edited:
                # Keep the draft at full precision across repeated switches.
                field.setText(str(amount).replace(".", ",") if amount else "")
            else:
                field.setText(self.initial[c])
            field.setToolTip(amount.hint if amount else "")
        self.internal._display()

    def _update_button(self):
        active = self.mode.currentData() or self.internal_mode.currentData()
        self.apply_button.setEnabled(bool(self.selection and active and self.external.valid and self.internal.valid))

    def accept(self):
        if not self.apply_button.isEnabled():
            return
        try:
            values = {}
            for channel, field in self.fields.items():
                if field.isEnabled() and field.text().strip() != self.initial[channel]:
                    try:
                        values[channel] = _internal_ppm(field.text(), self.unit)
                    except ValueError as exc:
                        raise ValueError(isotope(channel) + " · " + str(exc)) from None
            params = self.contract.calibration_editor_state(self.a)
            lost_elements = False
            for j in self.selection:
                item = params["items"][j]
                self.external.write(item)
                self.internal.write(item)
                if calibration.prune_elements(item):
                    lost_elements = True
                for channel, value in values.items():
                    if channel == self.a.internal:
                        item["internal_ppm"] = value
                    elif value is None:
                        item.get("internal_values", {}).pop(channel, None)
                    else:
                        item.setdefault("internal_values", {})[channel] = value
            if lost_elements and QMessageBox.question(
                    self, "Изменить поэлементные привязки?",
                    "Часть поэлементных привязок будет потеряна. Каналы без назначенных эталонов "
                    "вернутся к общей привязке образца. Продолжить?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            self.contract.commit_calibration(self.a, params, bindings_only=True)
        except ValueError as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        super().accept()
