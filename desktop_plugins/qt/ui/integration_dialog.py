"""Preview and apply common integration windows through the workbench shell."""

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import QGridLayout, QLineEdit, QSizePolicy, QTableWidgetItem

from .dialogs import Dialog
from .controls import button, combo, frame, label, lay, number, row, shown, table
from laicp.shell import KINDS, ROLES


_GROUPS = {"all": "Обе группы", "sample": "Образцы", "reference": "Стандарты"}
_BOUNDS = (("bg", 0, "Фон от"), ("bg", 1, "Фон до"),
           ("signal", 0, "Сигнал от"), ("signal", 1, "Сигнал до"))


class IntegrationDialog(Dialog):
    def __init__(self, shell, index, parent=None):
        super().__init__(parent)
        self.shell, self.index = shell, index
        self.a = shell.session.analysis
        self.setWindowTitle("Интегрирование серии")
        self.setSizeGripEnabled(True)
        self.setMinimumSize(780, 465)
        self.resize(1000, 665)
        self.primary = {}
        self.existing = {}
        for i, item in enumerate(self.a.items):
            if item.get("role") != "blank":
                self.primary.setdefault(item["trace"], i)
                key = item["trace"], tuple(item["bg"]), tuple(item["signal"])
                self.existing.setdefault(key, []).append(i)
        self.chosen = self._defaults()
        self.timer = QTimer(self, singleShot=True, interval=150)
        self.timer.timeout.connect(self.refresh)

        root = lay(self, 15, 10, True)
        top = frame()
        settings = lay(top, 12, 8, True)
        root.addWidget(top)
        self.mode = combo({"all": "Общие для обеих групп", "separate": "Разные для двух групп",
                           "sample": "Только образцы", "reference": "Только стандарты"})
        self.kind = combo({"all": "Все типы", "spot": "Только точки", "profile": "Только профили"})
        self.mode.setAccessibleName("Группы и границы")
        self.kind.setAccessibleName("Тип измерения")
        settings.addWidget(row(label("Границы в секундах", "heading"), None, self.mode, self.kind))
        grid = QGridLayout()
        grid.setHorizontalSpacing(9)
        grid.setVerticalSpacing(5)
        grid.addWidget(label("Группа", "sub"), 0, 0)
        for col, (_, _, name) in enumerate(_BOUNDS, 1):
            grid.addWidget(label(name, "sub"), 0, col)
            grid.setColumnStretch(col, 1)
        self.inputs = {}
        self.group_widgets = {}
        for r, (role, text) in enumerate(_GROUPS.items(), 1):
            widgets = [label(text)]
            for key, end, name in _BOUNDS:
                field = QLineEdit()
                field.setAccessibleName(f"{text} · {name}, с")
                field.setMinimumWidth(75)
                field.textChanged.connect(self._changed)
                self.inputs[role, key, end] = field
                widgets.append(field)
            widgets.append(button("С графика", lambda role=role: self.copy_current(role),
                                  "flat", "copy", f"Скопировать границы с графика в строку «{text}»"))
            self.group_widgets[role] = widgets
            for col, widget in enumerate(widgets):
                grid.addWidget(widget, r, col)
            self.copy_current(role, refresh=False)
        settings.addLayout(grid)
        current = self.a.items[index]["name"]
        settings.addWidget(label(f"На графике — {current}. В таблице показаны ближайшие отсчёты "
                                 "для каждого измерения.", "sub", True))

        self.select_primary = button("Выбрать основные", lambda: self._select(True), "flat", "check")
        self.clear = button("Снять все", lambda: self._select(False), "flat")
        root.addWidget(row(label("Предпросмотр", "heading"), None, self.select_primary, self.clear))
        self.grid = table(["", "Измерение", "Группа", "Тип", "Фон, с", "Сигнал, с", "Проверка"],
                          "integration", (36, 159, 93, 82, 124, 124, 190), (6,))
        self.grid.setAccessibleName("Границы после привязки к отсчётам")
        self.grid.itemChanged.connect(self._toggle)
        root.addWidget(self.grid, 1)
        root.addWidget(label("В одной записи можно выбрать только одну область. Дополнительные и "
                             "отключённые области изначально не отмечены. Холостые пробы пропущены.",
                             "sub", True))
        self.summary = label("", "teal", True)
        self.summary.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.apply_button = button("Применить", self.apply, "primary", "check")
        root.addWidget(row(self.summary, button("Отмена", self.reject), self.apply_button))
        self.mode.currentIndexChanged.connect(self.refresh)
        self.kind.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def set_scope(self, indices):
        self.scope = set(indices)
        self.primary = {}
        for i in indices:
            self.primary.setdefault(self.a.items[i]["trace"], i)
        self.chosen = self._defaults()
        self.refresh()

    def _defaults(self):
        return {trace: i for trace, i in self.primary.items()
                if self.a.items[i].get("included", True) or self.a.items[i].get("unmarked")}

    def copy_current(self, role, refresh=True):
        item = self.a.items[self.index]
        time = self.a.trace(self.index)["time"]
        for key, end, _ in _BOUNDS:
            field = self.inputs[role, key, end]
            with QSignalBlocker(field):
                if not item[key]:
                    field.clear()
                    field.setProperty("originalText", None)
                    continue
                value = time[item[key][end]]
                field.setProperty("originalTime", value)
                field.setText(f"{value:.8g}".replace(".", ","))
                field.setProperty("originalText", field.text())
                field.setCursorPosition(0)
        if refresh:
            self.refresh()

    def _changed(self):
        self.grid.setEnabled(False)
        self.apply_button.setEnabled(False)
        self.summary.setText("Проверка границ…")
        self.timer.start()

    def _groups(self):
        mode = self.mode.currentData()
        roles = ("sample", "reference") if mode == "separate" else (mode,)
        for role, widgets in self.group_widgets.items():
            for w in widgets:
                w.setVisible(role in roles)
        def seconds(field):
            return (field.property("originalTime") if field.text() == field.property("originalText")
                    else number(field, False))

        return {role: {key: [seconds(self.inputs[role, key, end]) for end in (0, 1)]
                       for key in ("bg", "signal")} for role in roles}

    def _guard_duplicate(self, entry):
        if entry["error"]:
            return entry
        i = entry["index"]
        key = self.a.items[i]["trace"], tuple(entry["bg"]), tuple(entry["signal"])
        other = next((j for j in self.existing.get(key, ()) if j != i), None)
        if other is not None:
            return dict(entry, error=f"Такие границы уже есть у области № {other + 1}.")
        return entry

    def refresh(self):
        self.timer.stop()
        self.rows = []
        message = ""
        try:
            self.groups = self._groups()
            rows = self.shell.integrate(self.groups, self.kind.currentData())
            self.rows = [self._guard_duplicate(entry) for entry in rows
                         if not hasattr(self, "scope") or entry["index"] in self.scope]
        except ValueError as exc:
            message = str(exc)
        self.grid.setEnabled(bool(self.rows))
        self.select_primary.setEnabled(bool(self.rows))
        self.clear.setEnabled(bool(self.rows))
        with QSignalBlocker(self.grid):
            self.grid.setRowCount(len(self.rows))
            for r, entry in enumerate(self.rows):
                self._put_row(r, entry)
        self._selection_changed()
        if not self.rows:
            self.summary.setText(message or "Нет измерений для выбранных групп и типа.")

    def _put_row(self, r, entry):
        i = entry["index"]
        item = self.a.items[i]
        role = "reference" if i in self.a.references else item.get("role", "sample")
        times = self.a.trace(i)["time"]

        def display(pair):
            return " – ".join(shown(times[j], 7) for j in pair) if pair else "—"

        status = "Готово"
        if item.get("unmarked"):
            status = "Без разметки"
        elif not item.get("included", True):
            status = "Отключено в серии"
        elif self.primary[item["trace"]] != i:
            status = "Доп. область"
        elif item["bg"] == entry["bg"] and item["signal"] == entry["signal"]:
            status = "Границы совпадают"
        cells = ("", f"{i+1}  ·  {item['name']}", ROLES[role], KINDS[item["kind"]],
                 display(entry["bg"]), display(entry["signal"]), entry["error"] or status)
        for col, value in enumerate(cells):
            cell = QTableWidgetItem(value)
            flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
            if col == 0:
                if entry["error"]:
                    flags = Qt.ItemFlag.NoItemFlags
                else:
                    flags |= Qt.ItemFlag.ItemIsUserCheckable
                cell.setCheckState(Qt.CheckState.Unchecked)
            elif col == 6 and entry["error"]:
                font = cell.font()
                font.setBold(True)
                cell.setFont(font)
            cell.setFlags(flags)
            tip = value
            if col in (4, 5):
                tip = "Сейчас   " + display(item["bg" if col == 4 else "signal"]) + " с"
            cell.setToolTip(tip)
            self.grid.setItem(r, col, cell)
        if entry["error"]:
            self.grid.resizeRowToContents(r)
        else:
            self.grid.setRowHeight(r, self.grid.verticalHeader().defaultSectionSize())

    def _toggle(self, cell):
        if cell.column() != 0:
            return
        entry = self.rows[cell.row()]
        i = entry["index"]
        trace = self.a.items[i]["trace"]
        if cell.checkState() == Qt.CheckState.Checked and not entry["error"]:
            self.chosen[trace] = i
        elif self.chosen.get(trace) == i:
            self.chosen.pop(trace)
        self._selection_changed()

    def _select(self, primary):
        defaults = self._defaults()
        for entry in self.rows:
            i = entry["index"]
            trace = self.a.items[i]["trace"]
            if primary and defaults.get(trace) == i and not entry["error"]:
                self.chosen[trace] = i
            elif self.chosen.get(trace) == i:
                self.chosen.pop(trace)
        self._selection_changed()

    def _selection_changed(self):
        self.selection = []
        with QSignalBlocker(self.grid):
            for r, entry in enumerate(self.rows):
                i = entry["index"]
                select = not entry["error"] and self.chosen.get(self.a.items[i]["trace"]) == i
                if select:
                    self.selection.append(i)
                self.grid.item(r, 0).setCheckState(Qt.CheckState.Checked if select else Qt.CheckState.Unchecked)
        errors = sum(bool(entry["error"]) for entry in self.rows)
        self.summary.setText(f"Выбрано {len(self.selection)} из {len(self.rows)}" +
                             (f"   ·   С ошибками {errors}" if errors else ""))
        self.apply_button.setEnabled(bool(self.selection) and not self.timer.isActive())

    def apply(self):
        if self.timer.isActive():
            self.refresh()
        if not self.selection:
            return
        if self.shell.session.analysis is not self.a:
            self.summary.setText("Серия изменилась. Откройте диалог повторно.")
            self.apply_button.setEnabled(False)
            return
        try:
            self.shell.integrate(self.groups, self.kind.currentData(), selection=self.selection, commit=True)
        except ValueError as exc:
            self.summary.setText(str(exc))
            return
        self.summary.setText(f"Обновлено областей — {len(self.selection)}")
        self.accept()
