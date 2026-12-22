"""Preview drift corrections across the series or within one measurement."""

from PySide6.QtCore import QIODevice, QSaveFile, QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QGridLayout,
    QScrollArea, QSizePolicy, QStackedWidget, QTabBar, QTableWidgetItem,
)

from .dialogs import Dialog
from laicp import folders
from laicp.desktop_api import ActionRequest
from .controls import button, combo, frame, label, lay, row, shown, table
from .drift_plot import DriftPlot
from .local_drift_plot import LocalDriftPlot
from .panels import split
from laicp.series import COUNT_POOLS, DEFAULT_COUNT_POOL
from laicp.shell import KINDS, ROLES
from .style import isotope


_METHODS = {"local": "В своём окне", "linear": "Линейный тренд", "series": "Между окнами одного типа",
            "robust": "Устойчивый по всей серии", "poisson": "Редкий счёт · Пуассон"}
_HELP = {
    "local": "Из сигнала вычитается одно значение фона своего измерения.",
    "linear": "Линия МНК по отсчётам фона продлевается на сигнал. Проверьте наклон на длинных окнах.",
    "series": "Фон интерполируется между окнами измерений одного типа.",
    "robust": "Соседние окна точек, профилей и стандартов. Выбросы отсеиваются, на краях фон постоянный.",
    "poisson": "Импульсы делятся на суммарное время накопления. Для остальных каналов — устойчивый фон.",
}
_HEADERS = ["Измерение", "Фон до\nCPS", "Фон после\nCPS", "Чистый до\nCPS", "Чистый после\nCPS",
            "Коэф.\nдрейфа", "Наклон фона, CPS/с\nдо → после", "Наклон сигнала, CPS/с\nдо → после", "Статус"]


class DriftDialog(Dialog):
    def __init__(self, contract, i, channel, parent=None):
        super().__init__(parent)
        self.contract, self.index = contract, i
        self.setWindowTitle("Коррекция дрейфа")
        self.setSizeGripEnabled(True)
        available = self.screen().availableGeometry()
        self.resize(min(1100, available.width()-30), min(750, available.height()-50))
        self.timer = QTimer(self, singleShot=True, interval=180)
        self.timer.timeout.connect(self.refresh)

        config = dict(background="local", level_spots=False, spot="", profile="")
        config.update(contract.dispatch("drift_configuration"))
        self.version = contract.version
        self.report = contract.dispatch("preview_drift", config=config)
        self.preview = config
        self._detail_key = None
        root = lay(self, 12, 8, True)
        panel = frame()
        root.addWidget(panel)
        settings = QGridLayout(panel)
        settings.setContentsMargins(12, 7, 12, 7)
        settings.setHorizontalSpacing(12)
        settings.setVerticalSpacing(4)
        self.background = combo(_METHODS, config["background"])
        self.pool = combo({k: f"Окон фона · {k}" if k else "Вся серия" for k in COUNT_POOLS},
                          config.get("pool", DEFAULT_COUNT_POOL))
        self.pool.setAccessibleName("Число фоновых окон для редкого счёта")
        self.pool.currentIndexChanged.connect(self._changed)
        self.level = QCheckBox("Выровнять наклон")
        self.level.setChecked(config["level_spots"])
        self.level.setToolTip("Вычесть наклон чистого сигнала от начала окна. Профили сохраняют форму.")
        from laicp import downhole
        from laicp.language import current
        self.downhole = QCheckBox(downhole.TITLE[current() == "en"])
        self.downhole.setChecked(config.get("downhole", False))
        self.downhole.setToolTip(downhole.TIP[current() == "en"])
        self.downhole.setProperty("helpTopic", "downhole")
        self.downhole.toggled.connect(lambda checked: self.level.setChecked(False) if checked else None)
        self.level.toggled.connect(lambda checked: self.downhole.setChecked(False) if checked else None)
        self.material = {}
        for kind in KINDS:
            groups = self.report["groups"][kind]
            selected = config[kind]
            options = {"": "Без коррекции"}
            options.update({name: f"{name}  ·  {n}" for name, n in groups.items()})
            if selected and selected not in options:
                options[selected] = f"{selected}  ·  0"
            box = combo(options, selected)
            box.setToolTip("Число рядом с материалом — количество измерений. Для коррекции нужны "
                           "повторы одного стандарта. Отклик приводится к медиане повторов.")
            for name in list(options)[1:]:
                if groups.get(name, 0) < 2:
                    box.model().item(box.findData(name)).setEnabled(False)
            box.setEnabled(bool(selected) or any(n >= 2 for n in groups.values()))
            self.material[kind] = box
        for col, (title, widget) in enumerate((
                ("Фон", self.background), ("Контроль точек", self.material["spot"]),
                ("Контроль профилей", self.material["profile"]), ("Сигнал точек", self.level))):
            settings.addWidget(label(title, "sub"), 0, col)
            settings.addWidget(widget, 1, col)
            settings.setColumnStretch(col, 1)
            if widget is not self.level:
                widget.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                widget.setMinimumContentsLength(13 if widget is self.background else 10)
                widget.setAccessibleName(title)
                widget.currentIndexChanged.connect(self._changed)
        self.level.toggled.connect(self._changed)
        self.downhole.toggled.connect(self._changed)
        self.help = label("", "sub", True)
        settings.addWidget(row(self.downhole, self.pool, self.help), 2, 0, 1, 4)
        self._explain()

        self.mode = QTabBar()
        self.mode.addTab("Серия")
        self.mode.addTab("Измерение")
        self.mode.setExpanding(False)
        channels = {c: isotope(c) for c in self.report["rows"]}
        self.channel = combo(channels, channel if channel in channels else None)
        self.role = combo({"": "Все группы", "sample": "Образцы", "reference": "Стандарты",
                           "control": "Только контроль", "blank": "Холостые пробы"})
        self.kind = combo({"": "Все типы", "spot": "Точки", "profile": "Профили"})
        self.png = button("PNG", self.save_png, symbol="image", hint="Сохранить видимый график в PNG")
        root.addWidget(row(self.mode, None, "Канал", self.channel, self.role, self.kind, self.png))

        self.stack = QStackedWidget()
        self.stack.setMinimumHeight(320)
        self.series = DriftPlot()
        self.local = LocalDriftPlot()
        self.stack.addWidget(self.series)
        self.stack.addWidget(self.local)
        self.grid = table(_HEADERS, "drift", (129, 77, 82, 88, 98, 70, 139, 158, 110), (8,))
        self.grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.grid.setAccessibleName("Сравнение до и после коррекции дрейфа")
        self.grid.setMinimumHeight(108)
        graphs = QScrollArea()
        graphs.setWidgetResizable(True)
        graphs.setMinimumHeight(155)
        graphs.setWidget(self.stack)
        root.addWidget(split("drift.main", [graphs, self.grid], [360, 185], vertical=True, stretch=1), 1)

        self.summary = label("", "teal", True)
        self.summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.apply_button = button("Применить ко всей серии", self.apply, "primary", "check")
        root.addWidget(row(self.summary, button("Отмена", self.reject), self.apply_button))
        self.mode.currentChanged.connect(self.stack.setCurrentIndex)
        self.mode.currentChanged.connect(self._plot)
        self.series.selected.connect(self._select)
        self.grid.currentCellChanged.connect(self._current)
        for selector, title in ((self.channel, "Канал"), (self.role, "Группа"), (self.kind, "Тип")):
            selector.setAccessibleName(title)
            selector.currentIndexChanged.connect(self._filter)
        self._filter()

    def config(self):
        config = dict(background=self.background.currentData(), level_spots=self.level.isChecked(),
                      **{k: box.currentData() for k, box in self.material.items()})
        if self.downhole.isChecked():
            config["downhole"] = True
        if config["background"] == "poisson":
            config["pool"] = self.pool.currentData()
        return config

    def _explain(self):
        self.pool.setVisible(self.background.currentData() == "poisson")
        if self.level.isChecked():
            note = "Выравнивание к началу окна может убрать реальное изменение состава."
        elif any(box.currentData() for box in self.material.values()):
            note = "Между повторами стандарта отклик приводится к их медиане."
        else:
            note = "Для поправки чувствительности нужны хотя бы два измерения одного стандарта."
        if not self.report["clock"] and (self.background.currentData() in ("series", "robust", "poisson") or
                                         any(box.currentData() for box in self.material.values())):
            note += " Условное время, между записями принято 1 с."
        self.help.setText(_HELP[self.background.currentData()] + " " + note)

    def _changed(self):
        self._explain()
        self.timer.start()
        self.summary.setText("Расчёт поправок…")
        for widget in (self.stack, self.grid, self.png, self.apply_button):
            widget.setEnabled(False)

    def refresh(self):
        self.timer.stop()
        config = self.config()
        if self.preview != config:
            self.setCursor(Qt.CursorShape.WaitCursor)
            try:
                self.report = self.contract.dispatch(ActionRequest("preview_drift", {"config": config}, self.version))
                self.preview = config
                self._detail_key = None
            except ValueError as exc:
                self.summary.setText(str(exc))
                return
            finally:
                self.unsetCursor()
        self.stack.setEnabled(True)
        self.grid.setEnabled(True)
        self.apply_button.setEnabled(True)
        self._filter()

    def _filter(self):
        if not self.grid.isEnabled():
            return
        rows = self.report["rows"].get(self.channel.currentData(), [])
        role, kind = self.role.currentData(), self.kind.currentData()
        self.rows = [r for r in rows if (not kind or r["kind"] == kind) and
                     (not role or r["role"] == role or role == "control" and r["control"])]
        with QSignalBlocker(self.grid):
            self.grid.setRowCount(len(self.rows))
            selected = 0
            for j, r in enumerate(self.rows):
                if r["index"] == self.index:
                    selected = j
                values = [r["name"], *(shown(r[k]) for k in ("bg_local", "bg", "net_before", "net", "gain")),
                          *(f"{shown(r[k+'_slope'], 5)} → {shown(r[k+'_after'], 5)}" for k in ("bg", "signal")),
                          r["status"] or "—"]
                for col, text in enumerate(values):
                    cell = QTableWidgetItem(text)
                    if 0 < col < 6:
                        cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    elif col in (6, 7):
                        cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    role_text = "Контроль" if r["control"] else ROLES[r["role"]]
                    cell.setToolTip(text if col else f"{text}  ·  {role_text}  ·  {KINDS[r['kind']]}")
                    self.grid.setItem(j, col, cell)
            if self.rows:
                self.grid.setCurrentCell(selected, 0)
                self.index = self.rows[selected]["index"]
        self._plot()

    def _select(self, index):
        for j, r in enumerate(self.rows):
            if r["index"] == index:
                self.grid.setCurrentCell(j, 0)
                return

    def _current(self, j, col, previous, old_col):
        if j != previous and j >= 0:
            self.index = self.rows[j]["index"]
            self._plot()

    def _plot(self):
        if not self.grid.isEnabled():
            return
        channel = self.channel.currentData()
        if self.role.currentData() == "control" and not any(self.preview[k] for k in KINDS):
            self.summary.setText("Выберите контроль для точек или профилей.")
        else:
            count = sum(bool(r["status"]) for rows in self.report["rows"].values() for r in rows)
            warning = f" Предупреждений по каналам во всей серии — {count}." if count else ""
            self.summary.setText(f"В таблице — {len(self.rows)}. Фильтры меняют только вид." + warning)
        self.png.setEnabled(bool(self.rows))
        if self.mode.currentIndex() == 0:
            self.series.set_rows(self.rows, channel or "", self.index, self.report["clock"],
                                 background_rows=self.report["rows"].get(channel, []))
        elif not self.rows:
            self._detail_key = None
            self.local.set_data(None, channel or "", "")
        elif self._detail_key != (self.index, channel):
            self.setCursor(Qt.CursorShape.WaitCursor)
            try:
                params = dict(config=self.preview, index=self.index, channel=channel)
                data = self.contract.dispatch(ActionRequest("drift_detail", params, self.version))
                self.local.set_data(data, channel, self.rows[self.grid.currentRow()]["name"])
                self._detail_key = self.index, channel
            except ValueError as exc:
                self._detail_key = None
                self.local.set_data(None, channel, "")
                self.png.setEnabled(False)
                self.summary.setText(str(exc))
            finally:
                self.unsetCursor()

    def save_png(self):
        suggested = folders.last("figures") / "drift.png"
        name, _ = QFileDialog.getSaveFileName(self, "Сравнение до и после коррекции", str(suggested), "PNG (*.png)")
        if not name:
            return
        file = QSaveFile(name if name.lower().endswith(".png") else name+".png")
        if not (file.open(QIODevice.OpenModeFlag.WriteOnly) and
                self.stack.currentWidget().grab().save(file, "PNG") and file.commit()):
            self.summary.setText(f"Не удалось сохранить PNG. {file.errorString()}")
        else:
            folders.remember("figures", name)

    def apply(self):
        if not self.apply_button.isEnabled() or self.preview != self.config():
            return
        try:
            self.contract.dispatch(ActionRequest("apply_drift", {"config": self.preview}, self.version))
        except ValueError as exc:
            self.summary.setText(str(exc))
            return
        self.accept()
