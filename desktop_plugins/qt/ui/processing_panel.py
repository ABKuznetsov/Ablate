"""Nonmodal Qt presentation for revision-bound previews from Scientific Core."""
from .preview_queue import PreviewQueue

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import QAbstractItemView, QCheckBox, QComboBox, QSizePolicy, QTableWidgetItem, QWidget

from .controls import button, combo, frame, label, lay, row, shown, table
from laicp.analysis import active_stages
from laicp import groups, ui_processing
from laicp.language import tr
from laicp.series import DEFAULT_COUNT_POOL, DEFAULT_DESPIKE_THRESHOLD
from laicp.shell import PERIODS
from .style import isotope
from laicp.ui_processing import PROCESSING, Controls

_METHOD_TEXT = {
    "local": "Одно значение из окна фона вычитается на всём измерении.",
    "linear": "Прямая по отсчётам фона продолжается на весь сигнал. Проверьте наклон.",
    "series": "Между окнами одного типа фон меняется по прямой. За крайними опорами берётся локальный фон.",
    "robust": "Выбросы отсеиваются. Соседние окна серии соединяются прямыми.",
    "poisson": "Сумма импульсов / время накопления. Для остальных каналов — устойчивый фон.",
}


def configure_periods(box, item, available):
    """Keep the saved profile setting distinct from the moving mean on the plot."""
    saved = item.get("periods", 0)
    with QSignalBlocker(box):
        box.clear()
        box.addItem(PERIODS[0], 0)
        for periods in available:
            box.addItem(PERIODS[periods], periods)
        if saved and saved not in available:
            box.addItem(PERIODS[saved] + " · недоступно", saved)
            box.model().item(box.count()-1).setEnabled(False)
        box.setCurrentIndex(box.findData(saved))
    box.setEnabled(bool(item["laser"] and (available or saved)))
    reason = ("Для усреднения укажите частоту лазера в параметрах измерения." if not item["laser"] else
              "Для усреднения нужны равномерный шаг и два полных окна минимум по два отсчёта."
              if not available else "")
    box.setToolTip("Настройка профиля сохраняется в проекте и влияет на экспорт. "
                   "В окне сигнала усредняются полные неперекрывающиеся интервалы. "
                   "Неполный остаток отбрасывается. " + reason)
    return reason


class _Scope(QComboBox):
    """Keep the original same-kind shortcut available to existing Qt clients."""
    def isChecked(self):
        return self.currentData() == "kind"

    def click(self):
        self.setCurrentIndex(self.findData("current" if self.isChecked() else "kind"))


class ProcessingPanel(QWidget):
    def __init__(self, owner, processing=None):
        super().__init__()
        self.owner = owner
        # Native language switching uses the Russian source strings.
        spec = Controls(PROCESSING if processing is None else processing, "ru")
        caption = spec.label
        self.draft = self.rows = None
        self.applying_background = False
        self.delay = QTimer(self, singleShot=True, interval=200)
        self.delay.timeout.connect(self.start)
        self.queue = PreviewQueue(self, priority="interactive")
        col = lay(self, 11, 8, True)
        self.name = label("", "heading", True)
        col.addWidget(self.name)
        self.channel = combo({})
        self.channel.setAccessibleName("Канал для проверки обработки")
        self.channel.activated.connect(self.select_channel)
        self.basic = button(caption("basic"), self.basic_preview,
                            hint="Предпросмотр вычитания среднего фона из локального окна. "
                                 "Фильтр и усреднение отключатся. Модель фона общая для серии.")
        self.scope = label("", "flag", True)
        self.scope.hide()
        self.model = combo(spec.choices("model"))
        self.model.setAccessibleName(caption("model"))
        self.pool = combo(spec.choices("pool"), DEFAULT_COUNT_POOL)
        self.pool.setAccessibleName("Число фоновых окон для редкого счёта")
        self.pool.setToolTip("Текущее окно и поровну соседних с обеих сторон. На краях окон меньше. "
                             "Чем больше окон, тем медленнее модель реагирует на дрейф. "
                             "Вся серия даёт постоянный фон.")
        self.method = label("", "sub", True)
        self.method.setToolTip("Для пуассоновской оценки нужно хотя бы 50 % нулей в фоновых окнах канала, "
                               "известное время накопления и целые импульсы. Используются исходные "
                               "отсчёты фона до фильтра и медианы. Между центрами окон — прямая.")
        self.calculation = label("", "teal", True)
        self.calculation.setToolTip("Оценка в центре фонового окна. Строка «Фон, CPS» в таблице "
                                    "показывает средний фон под сигналом после интерполяции.")
        self.observed = label("", "sub", True)
        self.observed.setToolTip("Среднее по исходным отсчётам окна фона с нулями, до отсева выбросов. "
                                 "Шаг счёта равен 1 / время накопления изотопа. На логарифмической "
                                 "оси нули скрыты, поэтому среднее может лежать ниже видимых точек.")
        self.show_bg = QCheckBox(caption("show_bg"))
        self.show_bg.setToolTip("Пунктир на графиках «Серия», «Исходный сигнал» и «Тренд» · Ctrl+H. "
                                "Показ и скрытие не меняют вычитание фона.")
        self.show_bg.setChecked(owner.trends_action.isChecked())
        self.show_bg.clicked.connect(lambda: owner.trends_action.trigger())
        owner.trends_action.toggled.connect(self.show_bg.setChecked)
        self.apply_bg = button(caption("apply_bg"), self.commit_background, "primary",
                               hint="Применить модель фона к серии и оценку в окне к выбранной записи "
                                    "или группе. Настройки фильтра и усреднения остаются прежними.")
        self.apply_bg.setAccessibleName(caption("apply_bg"))
        self.individual_bg = button(caption("individual_bg"), self.open_background)
        self.individual_bg.setToolTip("Выбрать локальный фон отдельных каналов без смены модели серии.")
        self.bg = combo(spec.choices("bg"))
        # Linear and count models hide the statistic selector. Keep the same
        # measurement-level opt-out available without changing the series model.
        self.skip_bg = QCheckBox("Без вычитания фона")
        self.skip_bg.clicked.connect(lambda checked: self.bg.setCurrentIndex(
            self.bg.findData("off" if checked else "mean")))
        self.bg.setAccessibleName("Оценка в фоновом окне")
        self.periods = combo({})
        self.periods.setAccessibleName("Усреднение профиля по периодам лазера")
        self.spikes = QCheckBox(caption("spikes"))
        self.threshold = combo(spec.choices("threshold"), DEFAULT_DESPIKE_THRESHOLD)
        self.threshold.setAccessibleName("Порог фильтра Хампеля")
        for widget in (self.spikes, self.threshold):
            widget.setToolTip("Фильтр Хампеля в окне из 7 отсчётов. Одиночное значение за порогом "
                              "заменяется локальной медианой. Чем ниже порог, тем больше замен. "
                              "При нулевом MAD замены нет. Проверьте узкие пики.")
        self.destination = self.same = _Scope()
        self.destination.setAccessibleName("К каким измерениям применить")
        self.destination.setProperty("translateFragments", True)
        self.destination.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.destination.setToolTip("Область действия оценки в окне, фильтра и усреднения. "
                                    "Модель фона общая для серии. Холостые пробы пропускаются.")
        self.target_note = label("", "sub", True)
        self.targets = {}
        for widget in (self.channel, self.model, self.bg, self.periods, self.threshold):
            widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        col.addWidget(row(label(caption("channel"), "sub"), self.channel))
        col.itemAt(col.count()-1).widget().layout().setStretch(1, 1)
        col.addWidget(self.basic)
        col.addWidget(button("Методы по умолчанию…", lambda: owner.default_methods(),
                             hint="Сравнить методы для выбранного канала и применить результат"))
        self.plugin_commands = QWidget()
        lay(self.plugin_commands, vertical=True)
        col.addWidget(self.plugin_commands)
        self.set_plugin_commands(getattr(owner, "plugin_buttons", []))
        self.saved_steps = label("", "teal", True)
        col.addWidget(self.saved_steps)
        col.addWidget(label("К каким измерениям применить", "sub"))
        col.addWidget(self.destination)
        col.addWidget(self.target_note)
        col.addWidget(self.scope)
        panel = frame("interval")
        bg = lay(panel, 8, 5, True)
        bg.addWidget(row(label("Фон", "bgWindow"), None, label("Вся серия", "sub")))
        bg.addWidget(self.model)
        self.pool_row = row(caption("pool"), self.pool)
        self.pool_row.layout().setStretch(1, 1)
        bg.addWidget(self.pool_row)
        self.bg_row = row(caption("bg"), self.bg)
        self.bg_row.layout().setStretch(1, 1)
        bg.addWidget(self.bg_row)
        bg.addWidget(self.skip_bg)
        bg.addWidget(self.method)
        bg.addWidget(self.observed)
        bg.addWidget(self.calculation)
        bg.addWidget(self.show_bg)
        bg.addWidget(self.apply_bg)
        bg.addWidget(self.individual_bg)
        bg.addWidget(button("Сравнить модели фона…", self.compare_background, "flat"))
        col.addWidget(panel)
        col.addWidget(self.spikes)
        self.threshold_row = row(caption("threshold"), self.threshold)
        self.threshold_row.layout().setStretch(1, 1)
        col.addWidget(self.threshold_row)
        self.laser = label("", "sub", True)
        col.addWidget(self.laser)
        col.addWidget(self.periods)
        grid = self.stats_table = table(["Проверка", "Сейчас", "После"], "processing.preview",
                                        (92, 75, 75), (1, 2))
        grid.setProperty("translateStatusColumns", [0])
        grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
        grid.setSelectionMode(QAbstractItemView.NoSelection)
        grid.setWordWrap(False)
        grid.setRowCount(6)
        grid.verticalHeader().setDefaultSectionSize(24)
        grid.setProperty("fitAllRows", True)
        grid.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.MinimumExpanding)
        self.cells = {}
        for r, (key, title, hint) in enumerate((
                ("bg", "Фон, CPS", "Средний вычитаемый фон под сигналом"),
                ("bg_sd", "σ фона", "Выборочное SD локального окна в CPS, до коррекции дрейфа"),
                ("net", "Чистый, CPS", "Среднее после вычета фона и применённых поправок"),
                ("two_se", "2SE, CPS", "Две стандартные ошибки среднего чистого сигнала "
                 "(2 × SD / √N). N — число отсчётов в окне сигнала."),
                ("rsd", "RSD, %", "100 × SD / среднее чистого сигнала при положительном среднем"),
                ("replaced", "Заменено", "Число замен фильтром Хампеля в обоих окнах"))):
            title_label = QTableWidgetItem(title)
            title_label.setToolTip(hint)
            grid.setItem(r, 0, title_label)
            for j in (1, 2):
                cell = QTableWidgetItem("—")
                cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.cells[key, j] = cell
                grid.setItem(r, j, cell)
        col.addWidget(grid)
        self.note = label("", "sub", True)
        col.addWidget(self.note)
        self.reset = button(caption("reset"), self.sync)
        self.apply = button(caption("apply"), self.commit)
        commit = {"apply": self.apply, "reset": self.reset}
        for keys in spec.button_rows("commit"):
            col.addWidget(row(commit[keys[0]], None, commit[keys[1]]))
        col.addWidget(frame("rule"))
        col.addWidget(button("Аналитика…", owner.analytics, symbol="profile",
                             hint="Контроль качества, пороги и устойчивость · Ctrl+Shift+A"))
        self.advanced = button("Дополнительно", lambda: None, "flat", "down")
        self.advanced.setCheckable(True)
        extra = QWidget()
        tools = lay(extra, 0, 5, True)
        actions = {"drift": owner.drift, "parameters": owner.parameters,
                   "fft": lambda: owner.inspect("fft"), "profile": lambda: owner.inspect("profile")}
        self.tool_buttons = {}
        for target, sections in ((col, ("correction",)), (tools, ("plots", "measurement"))):
            for keys in spec.button_rows(*sections):
                for key in keys:
                    self.tool_buttons[key] = button(caption(key), actions[key], "flat" if len(keys) == 1 else "")
                target.addWidget(self.tool_buttons[keys[0]] if len(keys) == 1
                                 else row(*(self.tool_buttons[key] for key in keys)))
        col.addWidget(self.advanced)
        extra.hide()
        self.advanced.toggled.connect(extra.setVisible)
        col.addWidget(extra)
        col.addStretch(1)
        self.averaging_label = caption("periods")
        for box in (self.model, self.pool, self.bg, self.periods, self.threshold):
            box.currentIndexChanged.connect(self.changed)
        self.spikes.toggled.connect(self.changed)
        self.destination.currentIndexChanged.connect(self.changed)

    def sync_targets(self, reset=False):
        w = self.owner
        if w.blank or w.item.get("unmarked"):
            return
        key = "current" if reset else self.destination.currentData() or "current"
        previous = self.targets.get(key)
        if w._tree_analysis is not w.a:
            return
        index = w._target_index
        self.targets = index.targets(w.a, w.index, w._marks, w.selected_indices(), index.visible[w.index] or [])
        with QSignalBlocker(self.destination):
            from bisect import bisect_left
            for pos, (name, title) in enumerate(groups.SCOPES.items()):
                ids = self.targets[name]
                label = f"{tr(title)}  ·  {len(ids)}"
                if pos >= self.destination.count():
                    self.destination.addItem(label, name)
                elif self.destination.itemText(pos) != label:
                    self.destination.setItemText(pos, label)
                item = self.destination.model().item(pos)
                j = bisect_left(ids, w.index)
                enabled = j < len(ids) and ids[j] == w.index
                if item.isEnabled() != enabled:
                    item.setEnabled(enabled)
            if self.destination.currentData() != key:
                self.destination.setCurrentIndex(self.destination.findData(key))
        if not reset and previous != self.targets[key]:
            self.changed()
        elif reset:
            self.target_note.hide()

    def target_ids(self):
        return self.targets[self.destination.currentData()]

    def set_plugin_commands(self, commands):
        layout = self.plugin_commands.layout()
        while layout.count():
            previous = layout.takeAt(0).widget()
            previous.setEnabled(False)
            previous.hide()
            previous.deleteLater()
        for name, method, title, caption in commands:
            run = lambda key=name, m=method: self.owner.run_extension(key, m)
            text = title if len(title) <= 29 else title[:28] + "…"
            cmd = button(text, run, "", "plugins", caption + " · " + name)
            cmd.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            cmd.setProperty("keepText", True)
            cmd.setProperty("pluginId", name)
            layout.addWidget(cmd)
        self.plugin_commands.setVisible(bool(commands))

    def open_background(self):
        from .local_background_dialog import open_background
        open_background(self.owner)

    def compare_background(self):
        from .inspection_dialog import BackgroundComparison
        dialog = BackgroundComparison(self.owner)
        dialog.exec()
        dialog.deleteLater()

    def stop(self):
        self.delay.stop()
        self.queue.cancel()
        self.draft = None
        self.applying_background = False

    def sync(self):
        self.stop()
        self.scope.hide()
        w = self.owner
        self.setEnabled(not w.blank and not w.item.get("unmarked"))
        if w.blank or w.item.get("unmarked"):
            w.background_alert.hide()
            return
        s = w.item
        self.name.setText(s["name"])
        self.sync_targets(reset=True)
        for box, value in ((self.model, w.a.settings.get("drift", {}).get("background", "local")),
                           (self.pool, w.a.settings.get("drift", {}).get("pool", DEFAULT_COUNT_POOL)),
                           (self.bg, s.get("background", "mean")),
                           (self.threshold, s.get("despike_threshold", DEFAULT_DESPIKE_THRESHOLD))):
            with QSignalBlocker(box):
                box.setCurrentIndex(box.findData(value))
        with QSignalBlocker(self.spikes):
            self.spikes.setChecked(s.get("despike", False))
        self.threshold_row.setVisible(self.spikes.isChecked())
        reason = configure_periods(self.periods, s, w.profile_periods)
        title = self.averaging_label
        if s["laser"]:
            title += f" · {shown(s['laser'])} Гц"
        self.periods.setVisible(self.periods.isEnabled())
        self.laser.setText(("Профиль · " + reason if s["laser"] else
                            "Для профиля задайте Гц. В «Сигнале» можно усреднить по отсчётам.")
                           if reason else title)
        self.laser.setToolTip(self.periods.toolTip())
        self.channel.clear()
        for c in w.rows:
            self.channel.addItem(isotope(c), c)
        self.channel.setCurrentIndex(self.channel.findData(w.channel))
        self.rows = w.rows
        from .local_background_dialog import background_tip, warnings
        flagged = warnings(w.rows)
        overrides = [c for c, entry in w.rows.items() if entry.get("local_background")]
        caption = tr("Проверить фон") + f" · {len(flagged)}" if flagged else tr("Фон измерения…")
        self.individual_bg.setText(caption)
        from .style import set_symbol
        set_symbol(w.background_alert, "warning" if flagged else "check")
        w.background_alert.setVisible(bool(flagged or overrides))
        w.background_alert.setText(caption if flagged else tr("Локальный фон") + f" · {len(overrides)}")
        tip = background_tip(w.rows)
        w.background_alert.setToolTip(tip)
        self.individual_bg.setToolTip(tip + "\n\n" + tr("Выбрать локальный фон отдельных каналов без смены модели серии."))
        self.apply.setEnabled(False)
        self.reset.setEnabled(False)
        self.display()

    def basic_preview(self):
        """Only stage controls. The normal preview and explicit Apply own the edit."""
        for box, value in ((self.model, "local"), (self.bg, "mean"), (self.periods, 0)):
            with QSignalBlocker(box):
                box.setCurrentIndex(box.findData(value))
        with QSignalBlocker(self.spikes):
            self.spikes.setChecked(False)
        self.changed()

    def describe_changes(self):
        a = self.owner.a
        drift = a.settings.get("drift", {})
        model = self.model.currentData()
        lines = []
        if (model != drift.get("background", "local") or
                model == "poisson" and self.pool.currentData() != drift.get("pool", DEFAULT_COUNT_POOL)):
            lines.append("Модель фона изменится для всей серии.")
        if (model == "local" and self.bg.currentData() == "mean"
                and not self.spikes.isChecked() and not self.periods.currentData()):
            lines.append("Из сигнала вычтем среднее по окну фона. Без фильтра и усреднения.")
            keep = []
            if a.references or a.internals:
                keep.append("настройки калибровки")
            if drift.get("spot") or drift.get("profile"):
                keep.append("поправка на дрейф чувствительности")
            if drift.get("level_spots"):
                keep.append("выравнивание точек")
            if keep:
                lines.append("Без изменений — " + ", ".join(keep) + ".")
        self.scope.setText("\n".join(lines))
        self.scope.setVisible(bool(lines))

    def select_channel(self):
        w = self.owner
        c = self.channel.currentData()
        if c in w.rows:
            w.table.setCurrentCell(list(w.rows).index(c), 0)
            if c in w.hidden:
                w.toggle(c)
            self.display()

    def display(self, message=""):
        c = self.channel.currentData()
        if c not in self.owner.rows or self.owner.blank:
            return
        current = self.owner.rows[c]
        stages = active_stages(self.owner.item, c)
        names = {"background": "Фон", "despike": "Фильтр"}
        self.saved_steps.setVisible(bool(stages))
        if stages:
            parts = [names[key] + " · " + stage["id"] for key, stage in stages.items()]
            self.saved_steps.setText("Сохранено в проекте\n" + "\n".join(parts))
            self.saved_steps.setToolTip("Сохранённые значения имеют приоритет для этого канала. "
                                        "Чтобы заменить их, выберите встроенные методы и примените сравнение.")
        result = self.rows[c] if self.rows else {}
        self.show_background(result)
        for (key, j), cell in self.cells.items():
            value = (current if j == 1 else result).get(key)
            cell.setText(shown(value, 4))
            cell.setToolTip(shown(value, 10))
        if not message:
            if result.get("status") and result["status"] != self.method.text():
                message = isotope(c) + " · " + tr(result["status"])
                if result.get("net", 0) <= 0:
                    message += "\n" + tr("Чистый сигнал неположителен. Проверьте фоновое окно.")
            elif result.get("replaced"):
                message = "Проверьте узкие пики. Они могут быть реальными включениями."
            elif result.get("net", 0) <= 0:
                message = "Чистый сигнал неположителен. Проверьте фоновое окно."
            else:
                message = "Исходная кривая и БПФ сохраняют все отсчёты."
            if self.draft and len(self.draft.targets) > 1:
                message += f" В группе {len(self.draft.targets)} измерений."
        self.note.setText(message)

    def show_background(self, result):
        model = self.model.currentData()
        count = model == "poisson"
        self.pool_row.setVisible(count)
        self.bg_row.setVisible(model not in ("linear", "poisson"))
        self.skip_bg.setVisible(model in ("linear", "poisson"))
        self.skip_bg.setChecked(self.bg.currentData() == "off")
        row = self.owner.rows[self.channel.currentData()]
        observed = row.get("bg_observed", {})
        self.observed.setVisible(bool(observed))
        if observed:
            info = f"Среднее до фильтра · {shown(observed['mean'], 5)} CPS"
            if observed["zeros"]:
                info += f"\nНулей {observed['zeros']} из {observed['samples']}"
                step = observed.get("step")
                if step:
                    info += f" · шаг {shown(step, 4)} CPS"
            self.observed.setText(info)
        detail = result.get("count_background")
        text = _METHOD_TEXT[model]
        calculation = ""
        if self.bg.currentData() == "off":
            text = "Без вычитания фона. Наблюдаемый фон показан для проверки."
        elif detail:
            text = f"Фон в центре · учтено окон {detail['windows']}"
            calculation = (f"{detail['counts']} имп. / {shown(detail['exposure'], 5)} с "
                           f"= {shown(detail['rate'], 4)} CPS")
            if detail["upper95"] is not None:
                calculation += f"\nВерхняя граница 95 % · {shown(detail['upper95'], 4)} CPS"
        elif count and result:
            text = result.get("status") or "Нет собственной опоры. Фон берётся из доступных окон серии."
            if "bg_model" in result:
                calculation = f"Модель в центре · {shown(result['bg_model'], 5)} CPS"
        elif result and model == "local":
            calculation = self.bg.currentText() + f" · {shown(result['bg'], 5)} CPS"
        elif result and model == "robust" and "bg_model" in result:
            calculation = f"Модель в центре · {shown(result['bg_model'], 5)} CPS"
            if observed and observed.get("step") and observed["zeros"]*2 >= observed["samples"]:
                text = "Много нулей. Проверьте режим «Редкий счёт · Пуассон»."
        if result and result.get("local_background"):
            from .local_background_dialog import _METHODS as local_modes, forecast
            text = tr(local_modes[result["local_background"]])
            calculation = isotope(self.channel.currentData()) + f" · {shown(result['bg'], 5)} CPS"
            if "local_slope" in result:
                calculation += "\n" + shown(result["local_slope"], 4) + " " + tr("CPS/с")
                calculation += "   ·   " + forecast(result) + " CPS"
                if min(result["local_limits"]) < 0:
                    text += "\n" + tr("Прогноз фона ниже нуля. Проверьте наклон.")
        self.method.setText(text)
        self.calculation.setText(calculation)
        self.calculation.setVisible(bool(calculation))
        self.apply_bg.setEnabled(not self.applying_background)

    def changed(self):
        self.stop()
        self.target_note.setText(tr("Выбрано измерений") + f" · {len(self.target_ids())}")
        self.target_note.show()
        self.threshold_row.setVisible(self.spikes.isChecked())
        self.describe_changes()
        self.rows = None
        self.apply.setEnabled(False)
        self.reset.setEnabled(True)
        self.display("Предпросмотр…")
        self.delay.start()

    def _request(self, background_only=False):
        w = self.owner
        return ui_processing.request(
            w.contract, w.index, self.bg.currentData(), self.model.currentData(), self.pool.currentData(),
            targets=self.target_ids(), spikes=self.spikes.isChecked(), threshold=self.threshold.currentData(),
            periods=self.periods.currentData(), background_only=background_only)

    def start(self):
        try:
            self.draft = self._request()
            self.queue.processing(self.owner, self.draft, self.finish)
        except ValueError as exc:
            self.display(str(exc))

    def finish(self, result):
        try:
            self.rows = result.result()
            if self.applying_background:
                self.finish_background()
                return
            changed = self.draft.preview.settings != self.owner.a.settings
            items = self.draft.preview.settings["items"]
            n = sum(items[j] != self.owner.a.items[j] for j in self.draft.targets)
            self.target_note.setText(tr("Изменятся настройки измерений") + f" · {n} / {len(self.draft.targets)}")
            self.display("" if changed else "Эти настройки уже применены.")
            self.apply.setEnabled(changed)
        except Exception as exc:
            self.applying_background = False
            self.display(str(exc))

    def commit_background(self):
        """Apply the baseline independently, even if a pending profile setting is invalid."""
        w = self.owner
        try:
            draft = self._request(background_only=True)
            if draft.preview.settings == w.a.settings:
                w.message("Этот фон уже применяется.")
                return
            if self.draft and self.draft.ready and self.draft.preview.settings == draft.preview.settings:
                self.finish_background()
                return
            self.stop()
            self.draft = draft
            self.applying_background = True
            self.apply.setEnabled(False)
            self.display("Применение фона…")
            self.queue.processing(w, draft, self.finish)
        except ValueError as exc:
            self.applying_background = False
            self.display(str(exc))

    def finish_background(self):
        w = self.owner
        # Refresh loads committed values. Restore only pending non-background choices.
        pending = (self.spikes.isChecked(), self.threshold.currentData(), self.periods.currentData())
        destination = self.destination.currentData()
        targets = self.target_ids()
        w.contract.commit_processing(self.draft)
        w.refresh()
        if pending != (self.spikes.isChecked(), self.threshold.currentData(), self.periods.currentData()):
            with (QSignalBlocker(self.spikes), QSignalBlocker(self.threshold),
                  QSignalBlocker(self.periods), QSignalBlocker(self.same)):
                self.spikes.setChecked(pending[0])
                self.threshold.setCurrentIndex(self.threshold.findData(pending[1]))
                self.periods.setCurrentIndex(self.periods.findData(pending[2]))
                if self.targets[destination] == targets:
                    self.destination.setCurrentIndex(self.destination.findData(destination))
            self.changed()
            w.message("Фон применён. Остальные изменения остаются в предпросмотре.")
        else:
            w.message("Фон применён. Отмена — Ctrl+Z.")

    def commit(self):
        try:
            self.owner.contract.commit_processing(self.draft)
            self.owner.refresh()
        except ValueError as exc:
            self.display(str(exc))
