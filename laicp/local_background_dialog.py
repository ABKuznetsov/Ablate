"""Inspect channel advisories without blocking the rest of the series."""
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import QAbstractItemView, QTableWidgetItem

from . import calibration
from .controls import button, combo, label, lay, row, shown, table
from .dialogs import Dialog
from .language import tr
from .notation import isotope
from .style import icon


_WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ablate-local-bg")
_METHODS = {"mean": "Локальное среднее", "median": "Локальная медиана", "reset": "Как в серии"}


def warnings(rows):
    return [c for c, r in rows.items() if r.get("background_warning")]


def affected(a):
    # Shared backgrounds already require a batch. Never start a reduction to
    # populate a notification, and don't rescan the entire run on each click.
    rows = getattr(a, "_rows", None)
    if rows is None:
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
        self.resize(810, 535)
        self.draft = self.future = self.jump = None
        self.delay = QTimer(self, singleShot=True, interval=125)
        self.delay.timeout.connect(self.start)
        self.poll = QTimer(self, interval=35)
        self.poll.timeout.connect(self.finish_preview)
        self.alerts = affected(owner.a)
        self.measurement = combo({})
        self.measurement.setProperty("keepText", True)
        for i, item in enumerate(owner.a.items):
            if item.get("role") == "blank" or not item.get("included", True) and i != owner.index:
                continue
            name = f"№{i+1}  {item['name']}"
            if i in self.alerts:
                self.measurement.addItem(icon("warning"), name + f"   ·   {len(self.alerts[i])}", i)
            else:
                self.measurement.addItem(name, i)
        first = owner.index
        if from_results and self.alerts and first not in self.alerts:
            first = next(iter(self.alerts))
        self.measurement.setCurrentIndex(max(0, self.measurement.findData(first)))
        self.method = combo(_METHODS, "mean")
        self.message = label("", "sub", True)
        self.message.setProperty("keepText", True)
        self.grid = table([tr(x) for x in ("Канал", "Фон, CPS", "Новый фон", "Чистый, CPS", "Новый чистый", "Проверка")],
                          "background.individual", (78, 99, 99, 108, 99, 230), (5,))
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
        self.marked.setEnabled(bool(self.flagged))
        hint = tr("Окно фона") + f"  {times[lo]:.3f}–{times[hi]:.3f} " + tr("с")
        if self.flagged:
            hint += "   ·   " + tr("Проверьте фон") + f"  {len(self.flagged)} / {len(self.keys)}"
        self.message.setText(hint + "\n" + tr("Настройка действует только в выбранном измерении. Остальные каналы сохраняют свой фон."))
        self.message.setToolTip(", ".join(map(isotope, self.flagged)))
        with QSignalBlocker(self.grid):
            self.grid.setRowCount(len(self.rows))
            for j, (c, data) in enumerate(self.rows.items()):
                note = tr(data.get("status", ""))
                if data.get("local_background"):
                    note = tr(_METHODS[data["local_background"]])
                for k, text in enumerate((isotope(c), shown(data.get("bg")), "", shown(data.get("net")), "", note)):
                    cell = QTableWidgetItem(text)
                    cell.setToolTip(text)
                    if 1 <= k <= 4:
                        cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    if k == 0 and c in self.flagged:
                        cell.setIcon(icon("warning"))
                    self.grid.setItem(j, k, cell)
            self.grid.clearSelection()
            current = self.owner.channel
            if self.flagged and current not in self.flagged:
                current = self.flagged[0]
            self.grid.setCurrentCell(self.keys.index(current) if current in self.keys else 0, 0)
            self.grid.selectRow(self.grid.currentRow())
        self.changed()

    def select_alerts(self):
        from .controls import select_rows
        select_rows(self.grid, [self.keys.index(c) for c in self.flagged])

    def selected(self):
        return [self.keys[v.row()] for v in self.grid.selectionModel().selectedRows()]

    def changed(self):
        self.stop()
        self.apply.setEnabled(False)
        selected = self.selected()
        self.show_plot.setEnabled(len(selected) == 1)
        for j in range(len(self.keys)):
            for k in (2, 4):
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
            self.future = _WORKER.submit(self.draft.compute)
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
            for j, c in enumerate(self.keys):
                if c in selected:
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


def open_background(w, *, from_results=False):
    if not w.a.items:
        return
    dialog = LocalBackgroundDialog(w, from_results=from_results)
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
