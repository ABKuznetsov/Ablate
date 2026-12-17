"""Overlay one channel across measurements without editing or resampling the project."""
from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import QListWidget, QListWidgetItem

from .dialogs import Dialog
from . import calibration
from .controls import button, combo, label, lay, row
from .core_dialog import _WORKER
from .language import tr
from .masks import with_gaps
from .panels import split
from .plot import Plot
from .series import require
from .style import PALETTE, isotope


def _display_grid(x, t, values):
    """Linear segments on the union of native time grids. Never cross a masked point."""
    if x == t:
        return values
    j, result = 0, []
    for time in x:
        while j < len(t) and t[j] < time:
            j += 1
        if j < len(t) and t[j] == time:
            value = values[j]
        elif 0 < j < len(t) and values[j-1] is not None and values[j] is not None:
            f = (time-t[j-1]) / (t[j]-t[j-1])
            value = (1-f)*values[j-1] + f*values[j]
        else:
            value = None
        result.append(value)
    return result


def overlay(a, indices, channel, mode, aligned, ratios=None):
    traces, skipped = {}, {}
    for i in indices:
        trace, item = a.trace(i), a.items[i]
        blank = item.get("role") == "blank"
        if channel not in trace["channels"]:
            skipped[i] = "Нет канала"
            continue
        if blank and (aligned or mode != "raw"):
            skipped[i] = "У холостой пробы нет окна сигнала."
            continue
        values = trace["channels"][channel]
        if mode == "relative":
            values = with_gaps(item, channel, values)
            lo, hi = item["signal"]
            maximum = max((v for v in values[lo:hi+1] if v is not None), default=0)
            if maximum <= 0:
                skipped[i] = "Нет положительного максимума."
                continue
            values = [None if v is None else v / maximum * 100 for v in values]
        elif mode.startswith("ratio:"):
            internal = mode.partition(":")[2]
            if calibration.primary(a, i) != internal:
                skipped[i] = "Другой ВС или нет привязки."
                continue
            values = ratios["traces"][i].get(channel)
            if not values or all(v is None for v in values):
                skipped[i] = "Нет допустимых отношений."
                continue
        t = trace["time"]
        if aligned:
            start = t[item["signal"][0]]
            t = [v - start for v in t]
        traces[i] = t, values
    grid = sorted({v for t, _ in traces.values() for v in t})
    require(len(grid)*len(traces) <= 3_000_000, "Слишком много разных шкал времени. Сократите выбор.")
    return grid, {i: _display_grid(grid, t, y) for i, (t, y) in traces.items()}, skipped


class CompareDialog(Dialog):
    def __init__(self, owner, indices):
        super().__init__(owner)
        self.a = owner.session.analysis
        self.indices = tuple(dict.fromkeys(indices))
        self.future = self.ratios = None
        self.setWindowTitle("Сравнение измерений")
        self.resize(min(1080, self.screen().availableGeometry().width()-36), 590)
        body = lay(self, 14, 10, True)
        channels = {c: isotope(c) for i in self.indices for c in self.a.trace(i)["channels"]}
        self.channel = combo(channels, owner.channel if owner.channel in channels else None)
        modes = {"raw": "Исходный сигнал, CPS", "relative": "Относительная интенсивность, %"}
        for i in self.indices:
            internal = calibration.primary(self.a, i)
            if internal:
                modes["ratio:"+internal] = tr("Отношение к ВС") + " · " + isotope(internal)
        self.mode = combo(modes)
        self.origin = combo({"aligned": "Совместить начало сигнала", "native": "Исходное время"})
        body.addWidget(row(label("Канал", "heading"), self.channel, self.mode, None, self.origin))
        self.plot = Plot()
        self.legend = QListWidget()
        self.legend.setMinimumWidth(108)
        body.addWidget(split("compare.main", [self.plot, self.legend], [810, 228]), 1)
        self.status = label("", "sub", True)
        body.addWidget(self.status)
        body.addWidget(row(None, button("Закрыть", self.accept)))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        for box in (self.channel, self.mode, self.origin):
            box.currentIndexChanged.connect(self.draw)
        self.draw()

    def poll(self):
        if not self.future.done():
            return
        self.timer.stop()
        job, self.future = self.future, None
        try:
            self.ratios = job.result()
        except Exception as exc:
            if self.mode.currentData().startswith("ratio:"):
                self.status.setText(tr(str(exc)))
            return
        self.draw()

    def draw(self):
        c, mode = self.channel.currentData(), self.mode.currentData()
        aligned = self.origin.currentData() == "aligned"
        self.legend.clear()
        if mode.startswith("ratio:") and self.ratios is None:
            self.status.setText(tr("Расчёт отношений к ВС…"))
            self.plot.set_data([], {}, {}, "", "", error="Расчёт отношений к ВС…")
            if self.future is None:
                worker = self.a.fork(self.a.settings)
                self.future = _WORKER.submit(worker.series_signals, "ratio", 0, 0)
                self.timer.start(60)
            return
        try:
            x, values, missing = overlay(self.a, self.indices, c, mode, aligned, self.ratios)
        except ValueError as exc:
            self.plot.set_data([], {}, {}, "", "", error=str(exc))
            self.status.setText(tr(str(exc)))
            return
        series, colors = {}, {}
        for j, i in enumerate(self.indices):
            key = f"№{i+1}"
            name = key + " · " + self.a.items[i]["name"]
            if i in missing:
                name += "\n" + tr(missing[i])
            else:
                series[key] = values[i]
                colors[key] = PALETTE[j % len(PALETTE)]
            swatch = QPixmap(13, 13)
            swatch.fill(QColor(colors.get(key, "#ababab")))
            item = QListWidgetItem(QIcon(swatch), name, self.legend)
            item.setToolTip(name)
        xlabel = "Время от начала сигнала, с" if aligned else "Время, с"
        ylabel = {"raw": "Интенсивность, CPS", "relative": "Относительная интенсивность, %"}.get(
            mode, "Отношение к ВС")
        self.plot.set_data(x, series, colors, xlabel, ylabel)
        note = {"raw": "Показаны исходные отсчёты, включая исключённые участки.",
                "relative": "100 % — максимум исходных CPS в окне сигнала каждой записи без исключённых отсчётов."}
        self.status.setText(f"{len(values)} / {len(self.indices)}  ·  "
                            + tr(note.get(mode, "Отношение чистых сигналов после поправок. ВС должен быть положительным."))
                            + " " + tr("Между отсчётами линии интерполированы только для отображения."))
