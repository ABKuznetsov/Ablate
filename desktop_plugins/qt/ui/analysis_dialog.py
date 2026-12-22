"""Profile and Fourier views of a selected measurement, independent of the raw trace."""

import math
import re

from PySide6.QtCore import QIODevice, QSaveFile, QSignalBlocker, Qt
from PySide6.QtWidgets import QApplication, QCheckBox, QFileDialog, QLineEdit, QScrollArea, QWidget

from .dialogs import Dialog
from laicp import folders
from .controls import button, combo, frame, label, lay, number, row, shown
from .panels import split
from .plot import Plot
from .processing_panel import configure_periods
from laicp.shell import View, period_options
from laicp.spectrum import folded_harmonics
from .style import channel_style, isotope


class AnalysisDialog(Dialog):
    def __init__(self, owner, mode):
        super().__init__(owner, layout_key="analysis." + mode)
        if mode not in ("profile", "fft"):
            raise ValueError("Неизвестный вид анализа.")
        self.owner, self.index = owner, owner.index
        self.profile = mode == "profile"
        self.a = owner.session.analysis
        self.item = self.a.items[self.index]
        if self.profile and self.item.get("role") == "blank":
            raise ValueError("Для холостой пробы доступны исходный сигнал и БПФ.")
        self.keys = tuple(self.a.trace(self.index)["channels"])
        self.hidden = set(owner.hidden).intersection(self.keys)
        self.hidden.discard(owner.channel)
        self.title = "Профиль" if self.profile else "Фурье"
        self.setWindowTitle(f"{self.title}  ·  {self.item['name']}")
        self.setSizeGripEnabled(True)
        screen = self.screen().availableGeometry()
        self.resize(min(1080, screen.width()-30), min(710, screen.height()-50))
        root = lay(self, 12, 8, True)

        self.channel = combo({c: isotope(c) for c in self.keys}, owner.channel)
        self.channel.setAccessibleName("Канал")
        self.log = QCheckBox("Лог Y")
        self.log.setToolTip("На логарифмической шкале видны только положительные значения.")
        self.plot = Plot()
        self.plot.logToggleRequested.connect(self.log.toggle)
        toolbar = row("Канал", self.channel)
        bar = toolbar.layout()
        if self.profile:
            self.mode = combo({"net": "Чистый сигнал, CPS", "ratio": "Отношение к ВС",
                               "ppm": "Содержание, ppm"})
            self.axis = combo({"distance": "Путь, мкм", "time": "Время, с"})
            distance = self.item["kind"] == "profile" and bool(self.item.get("speed"))
            if not distance:
                self.axis.setCurrentIndex(1)
                self.axis.setEnabled(False)
                self.axis.setToolTip("Для шкалы пути задайте скорость сканирования профиля.")
            self.separate = QCheckBox("По каналам")
            for box, name in ((self.mode, "Величина"), (self.axis, "Ось X")):
                box.setAccessibleName(name)
                bar.addWidget(box)
                box.currentIndexChanged.connect(self.draw)
            bar.addWidget(self.separate)
            self.separate.toggled.connect(self.draw)
        else:
            self._fft_chart = None
            self.frequency_range = combo({"15": "0–15 Гц", "full": "Весь спектр"})
            self.frequency_range.setAccessibleName("Диапазон частот")
            self.frequency_range.setToolTip("В CSV сохраняется весь спектр до предела Найквиста.")
            self.frequency_range.currentIndexChanged.connect(self._change_frequency_range)
            bar.addWidget(self.frequency_range)
        bar.addWidget(self.log)
        bar.addStretch()
        bar.addWidget(button("", lambda: self.plot.zoom(0.67), "flat", "minus", "Уменьшить"))
        bar.addWidget(button("", lambda: self.plot.zoom(1.5), "flat", "plus", "Увеличить"))
        bar.addWidget(button("", self.plot.reset_zoom, "flat", "fit", "Весь диапазон"))
        root.addWidget(toolbar)
        if self.profile:
            self._make_legend(root)
        graph = frame("plotFrame")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumHeight(200)
        scroll.setWidget(self.plot)
        lay(graph, 3).addWidget(scroll)
        chart = lay(vertical=True, spacing=6)
        chart.addWidget(graph, 1)
        self.plot_info = label("", "sub", True)
        chart.addWidget(self.plot_info)

        panel = frame()
        settings = lay(panel, 10, 5, True)
        if self.profile:
            self.periods = combo({})
            available = period_options(self.item, self.a.trace(self.index))
            self.profile_warning = configure_periods(self.periods, self.item, available)
            self.periods.setAccessibleName("Периоды лазера в окне")
            self.periods.currentIndexChanged.connect(self.draw)
            self.apply_button = button("Применить к измерению", self.apply, "primary", "check")
            settings.addWidget(row(label("Усреднение", "heading"), self.periods, None, self.apply_button))
        else:
            self.calc_header = label("", "heading")
            self.calc_text = label("", "", True)
            self.trial = None
            self._trial_laser = None
            if self.item.get("laser"):
                settings.addWidget(self.calc_header)
            else:
                self.trial = QLineEdit(placeholderText="Напр. 10")
                self.trial.setAccessibleName("Пробная частота лазера, Гц")
                self.trial.setClearButtonEnabled(True)
                self.trial.setMaximumWidth(110)
                self.trial.setMaxLength(20)
                self.trial.textChanged.connect(self._fft_preview)
                settings.addWidget(row(self.calc_header, None, "Пробная частота лазера, Гц", self.trial,
                                       label("Только для сравнения, без записи в проект", "sub")))
            settings.addWidget(self.calc_text)
        self.note = label("", "sub", True)
        settings.addWidget(self.note)
        settings.addStretch()
        details = QScrollArea()
        details.setWidgetResizable(True)
        details.setWidget(panel)
        details.setMinimumHeight(68)
        root.addWidget(split("analysis." + mode, [chart, details],
                             [420, 108 if self.profile else 172], vertical=True), 1)
        csv_hint = ("Профиль всех каналов с выбранным усреднением" if self.profile
                    else "В CSV сохраняется весь спектр до предела Найквиста.")
        self.csv_button = button("CSV", self.save_csv, symbol="download", hint=csv_hint)
        self.png_button = button("PNG", self.save_png, symbol="image", hint="Снимок текущего вида графика")
        root.addWidget(row(self.csv_button, self.png_button, None, button("Закрыть", self.accept)))
        self.channel.currentIndexChanged.connect(self._change_channel)
        self.log.toggled.connect(self.draw)
        self.draw()

    def _make_legend(self, root):
        self.legend = QScrollArea()
        self.legend.setWidgetResizable(True)
        self.legend.setFixedHeight(45)
        self.legend.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        widget = QWidget()
        bar = lay(widget, spacing=4)
        self.chips = {}
        for c in self.keys:
            chip = button(isotope(c), lambda c=c: self._toggle(c))
            chip.setToolTip(f"{isotope(c)}   ·   Shift и щелчок оставляют только этот канал")
            chip.setCheckable(True)
            chip.setFixedHeight(22)
            self.chips[c] = chip
            bar.addWidget(chip)
        bar.addStretch()
        self.legend.setWidget(widget)
        self.all_button = button("", lambda: self._toggle(None), "flat")
        root.addWidget(row(self.legend, self.all_button))

    def _change_channel(self):
        if self.profile:
            c = self.channel.currentData()
            if len(self.keys) - len(self.hidden) == 1:
                self.hidden = set(self.keys)
            self.hidden.discard(c)
            self.legend.ensureWidgetVisible(self.chips[c])
        self.draw()

    def _toggle(self, c):
        if c is None:
            self.hidden = set() if self.hidden else set(self.keys) - {self.channel.currentData()}
        elif QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.hidden = set(self.keys) - {c}
        elif c in self.hidden:
            self.hidden.remove(c)
        elif len(self.keys) - len(self.hidden) > 1:
            self.hidden.add(c)
        if self.channel.currentData() in self.hidden:
            visible = next(k for k in self.keys if k not in self.hidden)
            with QSignalBlocker(self.channel):
                self.channel.setCurrentIndex(self.channel.findData(visible))
        self.draw()

    def spectrum(self):
        return self.a.fft(self.index, self.channel.currentData())

    def draw(self):
        c = self.channel.currentData()
        if self.profile:
            for key, chip in self.chips.items():
                chip.setChecked(key not in self.hidden)
                style = channel_style(self.owner.colors[key], chip.isChecked())
                if chip.styleSheet() != style:
                    chip.setStyleSheet(style)
            self.all_button.setText("Все" if self.hidden else "Один")
            periods = self.periods.currentData()
            view = View(self.index, c, tuple(k for k in self.keys if k not in self.hidden),
                        self.mode.currentData(), self.axis.currentData() == "distance",
                        self.log.isChecked(), self.separate.isChecked(), periods=periods)
        else:
            view = View(self.index, c, (c,), "fft", log=self.log.isChecked())
        try:
            chart = self.owner.shell.chart(view)
        except ValueError as exc:
            self.plot.set_data([], {}, {}, "", "", error=str(exc))
            self.plot_info.clear()
            self.note.setText(str(exc))
            self.png_button.setEnabled(False)
            self.csv_button.setEnabled(False)
            if self.profile:
                self.apply_button.setEnabled(False)
            else:
                self.calc_text.clear()
                self.frequency_range.setEnabled(False)
                self._fft_chart = None
                if self.trial is not None:
                    self.trial.setEnabled(False)
            return
        missing = chart.pop("missing", [])
        if not self.profile:
            self.frequency_range.setEnabled(not chart["error"])
            chart["fft_limit"] = self._frequency_limit()
        self.plot.set_data(colors=self.owner.colors, **chart)
        self.png_button.setEnabled(not chart["error"])
        self.csv_button.setEnabled(self.profile or not chart["error"])
        if self.profile:
            changed = periods != self.item.get("periods", 0)
            self.apply_button.setEnabled(changed)
            method = ("Усреднение чистого сигнала по полным окнам от начала интервала."
                      if periods else "Каждый отсчёт показан отдельно после вычета фона.")
            self.note.setText(method + (" Изменение пока видно только здесь." if changed else "")
                              + (" " + self.profile_warning if self.profile_warning else ""))
            info = f"Каналов — {len(view.channels)}   ·   Отсчётов — {len(chart['x'])}"
            if missing:
                info += "   ·   Нет данных для " + ", ".join(map(isotope, missing))
            self.plot_info.setText(info)
        else:
            self._fft_info(chart)

    def _frequency_limit(self):
        return 15.0 if self.frequency_range.currentData() == "15" else None

    def _change_frequency_range(self):
        if self._fft_chart and not self._fft_chart["error"]:
            self._fft_chart["fft_limit"] = self._frequency_limit()
            self.plot.set_data(colors=self.owner.colors, **self._fft_chart)
            self._fft_preview()

    def _fft_info(self, chart):
        self._fft_chart = chart
        self._fft_data = f = self.spectrum()
        self.calc_header.setText("БПФ  ·  " + isotope(self.channel.currentData()))
        if self.trial is not None:
            self.trial.setEnabled(not f["error"])
        self.plot_info.clear()
        if f["error"]:
            self.calc_text.setText(f["error"])
            self.note.clear()
            return
        self.plot_info.setText(
            f"Спектр {shown(f['freq'][0])}–{shown(f['freq'][-1])} Гц   ·   "
            f"Средний шаг записи {shown(1000/f['fs'])} мс   ·   "
            f"Частота канала fs = {shown(f['fs'])} Гц   ·   Предел Найквиста fs/2 = {shown(f['nyquist'])} Гц")
        self._fft_preview()

    def _fft_preview(self):
        # Only the guide lines depend on a trial frequency. Reuse the measured spectrum.
        if not self._fft_chart or self._fft_chart["error"]:
            return
        f = self._fft_data
        laser = self.item.get("laser")
        positions = f["harmonics"]
        text = (f"N = {f['n']}   ·   Максимум {shown(f['peak'])} Гц   ·   fs/N = {shown(f['resolution'], 4)} Гц"
                f"   ·   Отклонение шага {shown(f['jitter']*100, 4)} %   ·   Линейный тренд удалён   ·   Окно Ханна")
        note = ("Частоты выше fs/2 накладываются на более низкие. Для 15 Гц нужен шаг канала "
                "меньше 33,33 мс (fs > 30 Гц). 1/dwell не учитывает весь цикл опроса.")
        if f["nyquist"] > 15 and self._frequency_limit():
            note = "Для частот выше 15 Гц выберите «Весь спектр»."
        if self.trial is not None:
            try:
                laser = number(self.trial)
                if laser is not None and (laser <= 0 or not math.isfinite(3 * laser)):
                    raise ValueError
            except ValueError:
                laser = None
                text += "\nВведите положительную частоту в Гц, например 10 или 7,5."
            self._trial_laser = laser
            positions = folded_harmonics(laser, f["fs"]) if laser else []
        labels, markers = [], []
        for n, observed in enumerate(positions, 1):
            name = "f" if n == 1 else f"{n}f"
            expected = n * laser
            value = shown(expected)
            if expected > f["nyquist"]:
                value += " → " + shown(observed)
            labels.append(f"{name} = {value} Гц")
            if not any(abs(v-observed) < f["resolution"] for v, _ in markers):
                markers.append((observed, name + ("′" if expected >= f["nyquist"] else "")))
        if labels:
            text += "\nЛазер и гармоники   ·   " + "   ·   ".join(labels)
            if 3 * laser >= f["nyquist"]:
                note += ("\nВозможно наложение спектра (alias). Стрелка показывает ожидаемую частоту в спектре. "
                         "Штрих (′) отмечает частоты на пределе или выше него.")
                if 0 in positions:
                    note += " Постоянная составляющая (0 Гц) вычтена вместе с трендом."
            else:
                note += "\nСовпадение пика с маркером не доказывает его происхождение."
        if self.trial is not None and markers != self._fft_chart["markers"]:
            self._fft_chart["markers"] = markers
            self.plot.set_data(colors=self.owner.colors, **self._fft_chart)
        self.calc_text.setText(text)
        self.note.setText(note)

    def apply(self):
        if not self.apply_button.isEnabled():
            return
        try:
            contract = self.owner.contract
            draft = contract.processing_draft(self.index, self.item.get("background", "mean"),
                                               self.item.get("despike", False), self.periods.currentData())
            draft.compute()
            contract.commit_processing(draft)
        except ValueError as exc:
            self.note.setText(str(exc))
            return
        self.owner.refresh()
        self.a = self.owner.session.analysis
        self.item = self.a.items[self.index]
        self.draw()

    def save_csv(self):
        self._save("csv")

    def save_png(self):
        self._save("png")

    def _save(self, ext):
        channel = self.channel.currentData()
        title = f"{self.item['name']}  ·  {self.title}"
        if self.profile:
            if ext == "png":
                title += "  ·  " + self.mode.currentText()
            title += "  ·  " + self.periods.currentText()
            filename = title
        else:
            suffix = ("  ·  Пробная частота " + shown(self._trial_laser) + " Гц"
                      if ext == "png" and self._trial_laser else "")
            filename = title + "  ·  " + channel + suffix
            title += "  ·  " + isotope(channel) + suffix
        stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", filename)[:140]
        kind = "figures" if ext == "png" else "export"
        suggested = folders.last(kind) / f"{stem}.{ext}"
        path, _ = QFileDialog.getSaveFileName(self, self.title, str(suggested), f"{ext.upper()} (*.{ext})")
        if not path:
            return
        file = QSaveFile(path if path.lower().endswith("."+ext) else path+"."+ext)
        try:
            if not file.open(QIODevice.OpenModeFlag.WriteOnly):
                raise OSError(file.errorString())
            if ext == "png":
                ok = self.plot.snapshot(title).save(file, "PNG")
            else:
                op = "profile_csv" if self.profile else "fft_csv"
                periods = self.periods.currentData() if self.profile else 0
                data = self.owner.session.export(op, self.index, channel, periods)
                ok = file.write(data) == len(data)
            if not ok or not file.commit():
                raise OSError(file.errorString())
            folders.remember(kind, path)
        except (ValueError, OSError) as exc:
            self.note.setText(f"Не удалось сохранить файл. {exc}")
