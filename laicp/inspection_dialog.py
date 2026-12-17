"""Human review of candidate warnings and reversible native-sample masks."""
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDoubleSpinBox, QLineEdit,
                               QListWidget, QListWidgetItem, QSpinBox, QTableWidgetItem)
from PySide6.QtCore import Qt
from .dialogs import Dialog
from .controls import button, combo, label, lay, row, table, shown, number
from .inspection import inspect_series
from .style import isotope
from .language import tr


class MaskDialog(Dialog):
    def __init__(self, owner, start=None, end=None):
        super().__init__(owner)
        self.setWindowTitle("Исключённые участки")
        self.resize(490, 360)
        self.masks = [dict(m) for m in owner.item.get("masks", ())]
        self.times = owner.trace["time"]
        self.start, self.end = start, end
        self.channels = list(owner.trace["channels"])
        col = lay(self, 15, 8, True)
        col.addWidget(label(owner.item["name"], "heading"))
        col.addWidget(label("Исключение действует внутри окна сигнала. Исходная запись сохраняется.", "sub", True))
        if start is not None:
            col.addWidget(label(f"{self.times[start]:.6g} – {self.times[end]:.6g} с   ·   N = {end-start+1}", "teal"))
            self.scope = combo({"all": "Все каналы", "one": "Текущий канал · " + isotope(owner.channel),
                                "visible": "Видимые каналы", "custom": "Выбрать каналы…"})
            self.custom = QListWidget()
            for c in self.channels:
                entry = QListWidgetItem(isotope(c), self.custom)
                entry.setCheckState(Qt.Checked if c in owner.visible_channels else Qt.Unchecked)
            self.custom.hide()
            self.scope.currentIndexChanged.connect(lambda: self.custom.setVisible(self.scope.currentData() == "custom"))
            col.addWidget(self.scope)
            col.addWidget(self.custom)
            self.note = QLineEdit(placeholderText="Причина исключения")
            self.note.setMaxLength(400)
            col.addWidget(self.note)
        self.listing = QListWidget()
        self.remove = button("Удалить исключение", self.restore, "excludeRange")
        self.changes = {}
        col.addWidget(self.listing)
        if start is None:
            col.addWidget(label("Переносите красную полосу на графике или задайте границы здесь. "
                                "Удаление вернёт отсчёты в расчёт.", "sub", True))
            self.begin, self.finish = QLineEdit(), QLineEdit()
            for edit, title in ((self.begin, "Начало, с"), (self.finish, "Конец, с")):
                edit.setAccessibleName(title)
                edit.textEdited.connect(self.edited)
            self.fields = row("Начало, с", self.begin, "Конец, с", self.finish)
            col.addWidget(self.fields)
            self.listing.currentRowChanged.connect(self.select_mask)
        self.sync()
        self.warning = label("", "sub", True)
        col.addWidget(self.warning)
        col.addWidget(row(self.remove, None, button("Отмена", self.reject), button("Применить", self.apply, "primary")))

    def select_mask(self, current):
        self.fields.setVisible(current >= 0)
        if current >= 0:
            mask = self.masks[current]
            start, end = self.bounds_text(current)
            self.begin.setText(start)
            self.finish.setText(end)
            self.begin.setToolTip(str(self.times[mask["start"]]))
            self.finish.setToolTip(str(self.times[mask["end"]]))

    def bounds_text(self, i):
        m = self.masks[i]
        return self.changes.get(i, (f"{self.times[m['start']]:.7g}", f"{self.times[m['end']]:.7g}"))

    def update_row(self, i):
        m = self.masks[i]
        channels = ", ".join(map(isotope, m["channels"])) or tr("Все каналы")
        start, end = self.bounds_text(i)
        title = f"№{i+1}   {start} – {end} с  ·  {channels}  ·  {m['note']}"
        self.listing.item(i).setText(title)
        self.listing.item(i).setToolTip(title)

    def edited(self):
        i = self.listing.currentRow()
        if i >= 0:
            self.changes[i] = (self.begin.text(), self.finish.text())
            self.update_row(i)
            self.warning.clear()

    def sync(self, active=0):
        self.listing.clear()
        for i in range(len(self.masks)):
            self.listing.addItem("")
            self.update_row(i)
        self.listing.setVisible(bool(self.masks))
        self.remove.setVisible(bool(self.masks))
        if self.masks:
            self.listing.setCurrentRow(min(active, len(self.masks) - 1))

    def restore(self):
        pos = self.listing.currentRow()
        if pos >= 0:
            self.masks.pop(pos)
            self.changes = {i - int(i > pos): pair for i, pair in self.changes.items() if i != pos}
            self.sync(pos)

    def apply(self):
        owner = self.parent()
        masks = [dict(m) for m in self.masks]
        if self.changes:
            from .integration import _nearest
            left, right = owner.item["signal"]
            for pos in self.changes:
                try:
                    self.listing.setCurrentRow(pos)
                    # Preserve the exact sample time of an untouched, rounded bound.
                    def seconds(field, key):
                        original = self.times[masks[pos][key]]
                        return original if field.text() == f"{original:.7g}" else number(field, False)
                    begin, end = seconds(self.begin, "start"), seconds(self.finish, "end")
                    if not self.times[left] <= begin <= end <= self.times[right]:
                        raise ValueError("Выделите участок внутри окна сигнала.")
                    masks[pos].update(start=_nearest(self.times, begin), end=_nearest(self.times, end))
                except ValueError as exc:
                    self.listing.setCurrentRow(pos)
                    self.warning.setText(tr(str(exc)))
                    return
        if self.start is not None:
            scope = self.scope.currentData()
            channels = {"all": [], "one": [owner.channel], "visible": list(owner.visible_channels),
                        "custom": [c for j, c in enumerate(self.channels)
                                   if self.custom.item(j).checkState() == Qt.Checked]}[scope]
            if scope != "all" and not channels:
                self.warning.setText("Выберите каналы для исключения.")
                return
            masks.append(dict(start=self.start, end=self.end, channels=channels, note=self.note.text().strip()))
        settings = owner.session.history.settings
        item = settings["items"][owner.index]
        if masks:
            item["masks"] = masks
        else:
            item.pop("masks", None)
        try:
            if settings != owner.a.settings:
                owner.session.edit(settings)
        except ValueError as exc:
            self.warning.setText(str(exc))
            return
        self.accept()


class InspectionDialog(Dialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.setWindowTitle("Проверка серии")
        self.resize(840, 560)
        col = lay(self, 15, 10, True)
        self.summary = label("", "heading")
        col.addWidget(self.summary)
        self.minimum = QSpinBox(minimum=2, maximum=1000000, value=5)
        self.limit = QDoubleSpinBox(maximum=100000, value=30, decimals=1)
        self.saturation = QDoubleSpinBox(maximum=1e14, value=0, decimals=1)
        self.calibration = QCheckBox("Проверять калибровку")
        self.calibration.setChecked(bool(owner.a.internals or owner.a.references))
        self.channels = combo({"": "Все каналы", **{c: isotope(c) for c in owner.colors}})
        col.addWidget(row(label("Канал"), self.channels, self.calibration, None))
        for field in (self.limit, self.saturation):
            field.setSpecialValueText("Выкл.")
        col.addWidget(row(label("Мин. N"), self.minimum, label("RSD выше, %"), self.limit,
                          label("Порог CPS"), self.saturation, None, button("Проверить", self.check, "primary")))
        col.addWidget(label("Пороги служат для просмотра исходных CPS. Неоднородность материала и редкий счёт "
                            "могут повышать RSD. Проверка не исключает данные.", "sub", True))
        self.grid = table(["№", "Измерение", "Канал", "Замечания"], "inspection", (55, 180, 95, 320), (3,))
        self.grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.grid.cellDoubleClicked.connect(self.jump)
        col.addWidget(self.grid, 1)
        self.show_all = button("Показать в списке", self.filter)
        self.go_to = button("К сигналу", self.jump, "primary")
        col.addWidget(row(self.show_all, None, self.go_to, button("Закрыть", self.reject)))
        for field in (self.minimum, self.limit, self.saturation):
            field.valueChanged.connect(self.invalidate)
        self.calibration.toggled.connect(self.invalidate)
        self.channels.currentIndexChanged.connect(self.invalidate)
        self.check()

    def invalidate(self):
        self.grid.setRowCount(0)
        self.summary.setText("Нажмите «Проверить» для обновления.")
        self.show_all.setEnabled(False)
        self.go_to.setEnabled(False)

    def check(self):
        owner = self.parent()
        self.rows = list(inspect_series(owner.a, owner.review_status(), self.minimum.value(),
                                        self.limit.value(), self.saturation.value(),
                                        calibration=self.calibration.isChecked(), channel=self.channels.currentData()))
        self.show_all.setEnabled(bool(self.rows))
        self.go_to.setEnabled(bool(self.rows))
        total = sum(s.get("included", True) and s.get("role") != "blank" for s in owner.a.items)
        count = len(set(i for i, _, _ in self.rows))
        self.summary.setText(f"{tr('Проверено')}   {total}     ·     {tr('С замечаниями')}   {count}"
                             f"     ·     {tr('Без замечаний')}   {total-count}")
        self.grid.setRowCount(len(self.rows))
        for r, (i, c, warning) in enumerate(self.rows):
            for j, text in enumerate((str(i+1), owner.a.items[i]["name"], isotope(c) if c else "—", tr(warning))):
                cell = QTableWidgetItem(text)
                cell.setToolTip(text)
                self.grid.setItem(r, j, cell)
        if self.rows:
            self.grid.setCurrentCell(0, 1)

    def filter(self):
        owner = self.parent()
        if hasattr(owner, "remember_inspection"):
            owner.remember_inspection(min_count=self.minimum.value(), rsd_limit=self.limit.value(),
                                      saturation=self.saturation.value(), calibration=self.calibration.isChecked(),
                                      channel=self.channels.currentData())
        owner.inspection_indices = {i for i, _, _ in self.rows}
        owner.search.clear()
        owner.state_filter.setCurrentIndex(owner.state_filter.findData("warnings"))
        owner.filter()
        if self.rows:
            owner.focus_measurement(self.rows[0][0])
        self.accept()

    def jump(self, *_):
        r = self.grid.currentRow()
        if r >= 0:
            i, c, _ = self.rows[r]
            self.parent().open_measurement(i, c)
            self.accept()


class BackgroundComparison(Dialog):
    def __init__(self, owner):
        super().__init__(owner)
        from .processing_panel import _WORKER
        from PySide6.QtCore import QTimer
        from . import units
        self.setWindowTitle("Сравнение моделей фона")
        self.resize(1060, 435)
        layout = lay(self, 15, 10, True)
        layout.addWidget(label(owner.item["name"] + "   ·   " + isotope(owner.channel), "heading"))
        layout.addWidget(label("Пробный расчёт применяет каждую модель ко всей серии, включая эталоны. "
                               "Проект не меняется. Для концентрации используется отношение средних. "
                               "Две соседние оценки используют только отсчёты с положительным ВС.", "sub", True))
        self.grid = table(["Модель", "Фон, CPS", "Чистый, CPS", "Отн. средних", "Среднее отн.",
                           "Медиана отн.", "N отн.", units.title(owner.unit), "Примечание"], "background-models",
                          (160, 88, 98, 92, 92, 92, 72, 80, 320), (8,))
        self.grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.grid.setWordWrap(False)
        layout.addWidget(self.grid, 1)
        self.info = label("Выполняется расчёт…", "sub", True)
        layout.addWidget(row(self.info, None, button("Закрыть", self.reject)))
        self.job = _WORKER.submit(owner.a.batch, "background_comparison", owner.index, owner.channel, 0)
        self.timer = QTimer(self, interval=40)
        self.timer.timeout.connect(self.finish)
        self.timer.start()

    def finish(self):
        import json
        from . import units
        if not self.job.done():
            return
        self.timer.stop()
        try:
            data, _ = self.job.result()
            rows = json.loads(data)
        except Exception as exc:
            self.info.setText(str(exc))
            return
        names = dict(mean="Среднее", median="Медиана", linear="Линейный по окну", series="Окна одного типа",
                     robust="Устойчивый по серии", poisson="Редкий счёт · Пуассон")
        self.grid.setRowCount(len(rows))
        for i, values in enumerate(rows):
            values[0] = tr(names[values[0]])
            values[7] = units.convert(values[7], self.parent().unit)
            for j, value in enumerate(values):
                cell = QTableWidgetItem(tr(value) if isinstance(value, str) else shown(value))
                cell.setToolTip(cell.text())
                self.grid.setItem(i, j, cell)
        self.info.setText("Проверьте примечания об условиях применения модели.")
