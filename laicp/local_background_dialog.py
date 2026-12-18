"""Inspect channel advisories without blocking the rest of the series."""
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QAbstractItemView, QTableWidgetItem

from . import calibration
from .controls import button, combo, label, lay, row, select_rows, shown, table
from .dialogs import Dialog
from .language import tr
from .notation import isotope
from .style import icon


_WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ablate-local-bg")
_METHODS = {"mean": "Локальное среднее", "median": "Локальная медиана",
            "linear": "Тренд по окну пробы", "reset": "Как в серии"}


def forecast(row):
    if "local_limits" not in row:
        return ""
    start, end = row["local_limits"]
    return shown(start, 5) + " → " + shown(end, 5)


def negative_forecast(row):
    return "local_limits" in row and min(row["local_limits"]) < 0


def warnings(rows):
    return [c for c, r in rows.items() if r.get("background_warning") or negative_forecast(r)]


def channel_tip(c, data):
    """Keep warnings tied to the applied channel, including estimates below zero."""
    status = data.get("status") or data.get("background_warning")
    if "bg" not in data:
        return isotope(c) + " · " + tr("Холостая проба") + f" · N = {data.get('n', '—')}"
    if data["bg"] is None:
        return isotope(c) + " · " + tr(status or "Без вычитания фона")
    method = data.get("local_background")
    parts = [isotope(c) + " · " + (tr(_METHODS[method]) if method else tr("Фон"))
             + "  " + shown(data["bg"], 5) + " CPS"]
    if "local_limits" in data:
        parts.append(tr("Начало → конец, CPS") + "  " + forecast(data))
    if status:
        parts.append(tr(status))
    if negative_forecast(data):
        parts.extend([tr("Прогноз фона ниже нуля. Проверьте наклон."),
                      tr("Проверьте окно фона или выберите среднее либо медиану.")])
    elif data.get("background_warning"):
        parts.append(tr("Проверьте границы фона на графике и сравните с локальной оценкой."))
    elif status and not data.get("gain_ok", True):
        parts.append(tr("Проверьте настройки коррекции дрейфа."))
    elif data.get("net") is not None and data["net"] <= 0:
        parts.append(tr("Чистый сигнал неположителен. Проверьте фоновое окно."))
    elif not status:
        parts.append(tr("Фон рассчитан без предупреждений."))
    return "\n".join(parts)


def background_tip(rows, keys=None, limit=4):
    """Summarise already computed channels, with a bound on tooltip height."""
    if keys is None:
        keys = warnings(rows) or [c for c, r in rows.items()
                                  if r.get("local_background") or r.get("status") or r.get("bg") is None]
    if not keys:
        return tr("Фон рассчитан без предупреждений." if rows else "Откройте измерение для проверки фона.")
    parts = [channel_tip(c, rows[c]) for c in keys[:limit]]
    if len(keys) > limit:
        parts.append("… +" + str(len(keys) - limit) + "  " + tr("Наведите на канал, чтобы узнать причину."))
    return "\n\n".join(parts)


def affected(a, owner=None):
    # Shared backgrounds already require a batch. Never start a reduction to
    # populate a notification, and don't rescan the entire run on each click.
    rows = getattr(a, "_rows", None)
    if rows is None:
        if (getattr(owner, "rows", None) and 0 <= owner.index < len(a.items)
                and a.items[owner.index].get("included", True) and (keys := warnings(owner.rows))):
            return {owner.index: keys}
        return {}
    if not hasattr(a, "_bg_alerts"):
        a._bg_alerts = {i: keys for i, record in enumerate(rows)
                        if a.items[i].get("included", True) and (keys := warnings(record))}
    return a._bg_alerts


class LocalBackgroundDialog(Dialog):
    def __init__(self, owner, *, from_results=False):
        super().__init__(owner.results_dialog if from_results else owner)
        self.owner = owner
        self.shell, self.snapshot = owner.shell, owner.a
        self.setWindowTitle("Фон измерения")
        self.resize(1010, 545)
        self.draft = self.future = self.jump = None
        self.delay = QTimer(self, singleShot=True, interval=125)
        self.delay.timeout.connect(self.start)
        self.poll = QTimer(self, interval=35)
        self.poll.timeout.connect(self.finish_preview)
        self.alerts = affected(owner.a, owner)
        self.measurement = combo({})
        self.measurement.setProperty("keepText", True)
        cached = getattr(owner.a, "_rows", None)
        for i, item in enumerate(owner.a.items):
            if item.get("role") == "blank" or not item.get("included", True) and i != owner.index:
                continue
            name = f"№{i+1}  {item['name']}"
            if i in self.alerts:
                self.measurement.addItem(icon("warning"), name + f"   ·   {len(self.alerts[i])}", i)
            else:
                self.measurement.addItem(name, i)
            rows = cached[i] if cached is not None else owner.rows if i == owner.index else {}
            tip = background_tip(rows, self.alerts.get(i))
            self.measurement.setItemData(self.measurement.count()-1, tip, Qt.ToolTipRole)
        first = owner.index
        if from_results and self.alerts and first not in self.alerts:
            first = next(iter(self.alerts))
        self.measurement.setCurrentIndex(max(0, self.measurement.findData(first)))
        self.method = combo(_METHODS, "mean")
        self.message = label("", "sub", True)
        self.message.setProperty("keepText", True)
        self.grid = table([tr(x) for x in ("Канал", "Фон, CPS", "Новый фон", "Чистый, CPS", "Новый чистый",
                                           "Наклон, CPS/с", "Начало → конец, CPS", "Проверка")],
                          "background.individual.trend", (72, 90, 92, 96, 95, 106, 170, 192), (7,))
        self.grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.grid.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.grid.setProperty("keepText", True)
        self.note = label("", "flag", True)
        self.note.setProperty("keepText", True)
        self.apply = button("Применить к выделенным", self.commit, "primary", "check")
        self.show_plot = button("К графику", self.locate)
        self.all = button("Все каналы", self.grid.selectAll)
        self.marked = button("С замечаниями", self.select_alerts)
        box = lay(self, 14, 9, True)
        box.addWidget(row(label("Измерение"), self.measurement, None, label("Фон"), self.method))
        box.addWidget(self.message)
        self.trend_hint = label("Прямая строится только по фоновому окну этой записи. Стрелка показывает прогноз фона в начале и конце сигнала.", "sub", True)
        box.addWidget(self.trend_hint)
        box.addWidget(row(self.all, self.marked, None, self.show_plot))
        box.addWidget(self.grid, 1)
        box.addWidget(self.note)
        box.addWidget(row(label("Выберите каналы с Ctrl или Shift.", "sub"), None,
                          button("Отмена", self.reject), self.apply))
        self.measurement.currentIndexChanged.connect(self.load)
        self.grid.itemSelectionChanged.connect(self.changed)
        self.method.currentIndexChanged.connect(self.changed)
        self.load()

    def load(self):
        self.i = i = self.measurement.currentData()
        item = self.snapshot.items[i]
        times = self.snapshot.trace(i)["time"]
        lo, hi = item["bg"]
        self.rows = self.snapshot.results(i)
        self.keys = list(self.rows)
        self.flagged = warnings(self.rows)
        tip = background_tip(self.rows, self.flagged or None)
        index = self.measurement.currentIndex()
        if self.flagged and self.measurement.itemIcon(index).isNull():
            # Local-only projects calculate previously unvisited records on demand.
            self.measurement.setItemIcon(index, icon("warning"))
            self.measurement.setItemText(index, f"№{i+1}  {item['name']}   ·   {len(self.flagged)}")
        self.measurement.setItemData(index, tip, Qt.ToolTipRole)
        self.measurement.setToolTip(tip)
        self.marked.setEnabled(bool(self.flagged))
        hint = tr("Окно фона") + f"  {times[lo]:.3f}–{times[hi]:.3f} " + tr("с")
        if self.flagged:
            hint += "   ·   " + tr("Проверьте фон") + f"  {len(self.flagged)} / {len(self.keys)}"
        self.message.setText(hint + "\n" + tr("Настройка действует только в выбранном измерении. Остальные каналы сохраняют свой фон."))
        self.message.setToolTip(tip)
        with QSignalBlocker(self.grid):
            self.grid.setRowCount(len(self.rows))
            for j, (c, data) in enumerate(self.rows.items()):
                note = tr(data.get("status", ""))
                if data.get("local_background"):
                    note = tr(_METHODS[data["local_background"]])
                if negative_forecast(data):
                    note = tr("Прогноз фона ниже нуля. Проверьте наклон.")
                detail = channel_tip(c, data)
                for k, text in enumerate((isotope(c), shown(data.get("bg")), "", shown(data.get("net")), "", "", "", note)):
                    cell = QTableWidgetItem(text)
                    cell.setToolTip(detail if k in (0, 7) else text)
                    if 1 <= k <= 6:
                        cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    if k == 0 and c in self.flagged:
                        cell.setIcon(icon("warning"))
                    self.grid.setItem(j, k, cell)
            self.grid.clearSelection()
            current = self.owner.channel
            if self.flagged and current not in self.flagged:
                current = self.flagged[0]
            # Explicitly replace the selection even with Ctrl/Shift held, and
            # include hidden projection columns when switching measurements.
            select_rows(self.grid, [self.keys.index(current) if current in self.keys else 0])
        self.changed()

    def select_alerts(self):
        select_rows(self.grid, [self.keys.index(c) for c in self.flagged])

    def selected(self):
        rows = {index.row() for index in self.grid.selectionModel().selectedIndexes()}
        return [self.keys[j] for j in sorted(rows)]

    def changed(self):
        self.stop()
        self.apply.setEnabled(False)
        selected = self.selected()
        self.show_plot.setEnabled(len(selected) == 1)
        trend = self.method.currentData() == "linear"
        self.trend_hint.setVisible(trend)
        for k in (5, 6):
            self.grid.setColumnHidden(k, not trend)
        for j in range(len(self.keys)):
            self.grid.item(j, 6).setIcon(QIcon())
            for k in (2, 4, 5, 6):
                self.grid.item(j, k).setText("")
                self.grid.item(j, k).setToolTip("")
        self.note.setText(tr("Предпросмотр…") if selected else tr("Выберите каналы одного измерения."))
        if selected:
            self.delay.start()

    def start(self):
        if self.snapshot is not self.owner.a:
            self.note.setText(tr("Данные изменились. Обновите предпросмотр."))
            return
        try:
            choice = self.method.currentData()
            self.draft = self.shell.local_background_draft(self.i, self.selected(), None if choice == "reset" else choice)
            self.future = _WORKER.submit(self.draft.preview_background, self.selected())
            self.poll.start()
        except ValueError as exc:
            self.note.setText(tr(str(exc)))

    def finish_preview(self):
        if self.future is None or not self.future.done():
            return
        self.poll.stop()
        try:
            result = self.future.result()
            changed = self.draft.preview.settings != self.snapshot.settings
            selected = set(self.selected())
            negative = []
            for j, c in enumerate(self.keys):
                if c in selected:
                    if "local_limits" in result[c]:
                        self.grid.item(j, 5).setText(shown(result[c]["local_slope"], 5))
                        self.grid.item(j, 6).setText(forecast(result[c]))
                        self.grid.item(j, 6).setToolTip(channel_tip(c, result[c]))
                        if negative_forecast(result[c]):
                            self.grid.item(j, 6).setIcon(icon("warning"))
                            negative.append(isotope(c))
                    for col, key in ((2, "bg"), (4, "net")):
                        cell = self.grid.item(j, col)
                        cell.setText(shown(result[c].get(key)))
                        cell.setToolTip(shown(result[c].get(key), 12))
            item = self.snapshot.items[self.i]
            info = [tr("Выбрано") + f"  {len(selected)} / {len(self.keys)}"]
            if not changed:
                info.append(tr("Эти настройки уже применены."))
            elif self.i in self.snapshot.references:
                info.append(tr("Это эталон. Изменится калибровка связанных проб."))
            elif selected.intersection(calibration.selected_internals(self.snapshot, self.i)):
                info.append(tr("Выбран ВС. Изменятся зависимые концентрации этой пробы."))
            if item.get("local_background") and self.method.currentData() == "reset":
                info.append(tr("Вернутся настройки серии."))
            if negative:
                info.append(tr("Прогноз фона ниже нуля. Проверьте наклон.") + "  " + ", ".join(negative[:5])
                            + ("…" if len(negative) > 5 else ""))
            lost = [isotope(c) for c in self.keys if c in selected and self.rows[c]["net"] > 0
                    and result[c]["net"] <= 0]
            if lost:
                info.append(tr("Чистый сигнал ≤ 0") + "  " + ", ".join(lost[:5]) + ("…" if len(lost) > 5 else ""))
            self.note.setText("   ·   ".join(info))
            self.apply.setEnabled(changed and self.snapshot is self.owner.a)
        except Exception as exc:
            self.note.setText(tr(str(exc)))

    def stop(self):
        self.delay.stop()
        self.poll.stop()
        if self.future is not None:
            self.future.cancel()
        self.draft = self.future = None

    def done(self, result):
        self.stop()
        super().done(result)

    def locate(self):
        selected = self.selected()
        if len(selected) == 1:
            self.jump = self.i, selected[0]
            self.reject()

    def commit(self):
        try:
            if self.owner.a is not self.snapshot:
                raise ValueError("Данные изменились. Обновите предпросмотр.")
            self.shell.commit_processing(self.draft)
        except ValueError as exc:
            self.note.setText(tr(str(exc)))
            self.apply.setEnabled(False)
            return
        self.accept()


def open_background(w, *, from_results=False, channel=None):
    if not w.a.items:
        return
    dialog = LocalBackgroundDialog(w, from_results=from_results)
    if channel in dialog.keys and dialog.i == w.index:
        select_rows(dialog.grid, [dialog.keys.index(channel)])
    try:
        if dialog.exec():
            w.refresh()
            w.message("Фон применён. Отмена — Ctrl+Z.")
        elif dialog.jump and dialog.snapshot is w.a:
            i, c = dialog.jump
            w.results_dialog.hide()
            w.plots.leave_gallery()
            w.hidden.discard(c)
            w.channel = c
            w.index = i
            w.refresh()
            w.open_raw()
            w.inspector.setCurrentIndex(0)
            w.focus_window("bg")
    finally:
        dialog.deleteLater()
