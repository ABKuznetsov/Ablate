"""Independent, read-only plots with an editable selection of measurements per plot."""
from concurrent.futures import ThreadPoolExecutor
from copy import copy
from math import ceil

from PySide6.QtCore import QEvent, QIODevice, QRectF, QSaveFile, QSignalBlocker, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QFrame, QLineEdit, QListView, QListWidget,
                               QListWidgetItem, QMenu, QScrollArea, QSizePolicy, QStyledItemDelegate, QWidget)

from . import calibration, folders, units
from .comparison_data import compare, _display_grid, overlay
from .controls import button, combo, label, lay, row
from .dialogs import Dialog
from .language import tr
from .navigation import bound_x
from .panels import Panels, split
from .plot import Plot
from .shell import KINDS, PERIODS, ROLES, SIGNAL_STAGES, Shell
from .style import PALETTE, isotope


_WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ablate-compare")


def _swatch(color):
    block = QPixmap(11, 11)
    block.fill(QColor(color))
    return QIcon(block)


class _CheckRow(QStyledItemDelegate):
    """The name as well as the checkbox toggles a curve. Keep native keyboard events."""
    def editorEvent(self, event, model, option, index):
        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            state = Qt.Unchecked if index.data(Qt.CheckStateRole) == Qt.Checked.value else Qt.Checked
            return model.setData(index, state.value, Qt.CheckStateRole)
        return super().editorEvent(event, model, option, index)


def _tile_counts(n, width, height, min_width, min_height):
    """Fit the largest readable plots and share a short last row across the grid."""
    width, height = max(1, width), max(1, height)
    def score(rows):
        cols = ceil(n / rows)
        fits = (cols * min_width + (cols-1)*6 <= width and
                rows * min_height + (rows-1)*6 <= height)
        return fits, min(width / (cols * 1.35), height / rows), -(rows * cols - n)
    rows = max(range(1, n + 1), key=score)
    per_row, extra = divmod(n, rows)
    return tuple(per_row + (r < extra) for r in range(rows))


class _ComparisonPlot(Plot):
    tiled = False
    tile_scale = 0

    def _read_options(self, options):
        super()._read_options(options)
        self.base_axis = options.get("axis_scale", getattr(self, "base_axis", self._axis_scale))
        self.base_line = options.get("line_width", getattr(self, "base_line", self._line_width))

    def _size_for_axes(self):
        if not self.tiled:
            self._axis_scale, self._line_width = self.base_axis, self.base_line
            self._space = max(1., self.base_axis)
            super()._size_for_axes()
            return
        # Work from preferences, never from a previous resize. Scaling the
        # visual elements must not change the trace, zoom or integration.
        factor = self.tile_scale or max(.75, min(1., self.width() / 480, self.height() / 295))
        self._axis_scale = max(.75, self.base_axis * factor)
        self._line_width = self.base_line * factor
        self._space = max(.8, self._axis_scale)
        self._left, self._bottom = round(84 * self._space), round(44 * self._space)
        self._top = round(12 * self._space)
        self.setMinimumSize(self._left + 92, self._top + self._bottom + 33)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.tiled:
            self._size_for_axes()
            self._refresh()

    def set_tiled(self, tiled, scale):
        if (self.tiled, self.tile_scale) != (tiled, scale):
            self.tiled, self.tile_scale = tiled, scale
            self._top = 31
            self._layer = None
            self._y_title_rect = QRectF()
            self._size_for_axes()
            self._refresh()


class _PlotCard(QFrame):
    def __init__(self, dialog, indices, channel, mode, log, average):
        super().__init__()
        self.dialog = dialog
        self.setObjectName("comparePane")
        self.indices = tuple(indices)
        self.average = average
        self.future = self.report = None
        self.timer = QTimer(self, interval=40)
        self.timer.timeout.connect(self.poll)
        self.plot = _ComparisonPlot()
        self.plot.intervals_locked = True
        self.title = button("", self.activate, "bar")
        self.title.setCheckable(True)
        self.title.setProperty("keepText", True)
        self.channel = combo(dialog.channels, channel)
        self.channel.setAccessibleName("Канал")
        self.mode = combo(dialog.modes(), mode)
        self.mode.setProperty("keepText", True)
        self.mode.setAccessibleName("Вид сигнала")
        self.mode.setSizeAdjustPolicy(self.mode.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.mode.setMinimumContentsLength(11)
        self.mode.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.log = QCheckBox("Лог Y")
        self.log.setChecked(log)
        self.log.setToolTip("Логарифмическая шкала скрывает неположительные значения")
        self.remove = button("", lambda: dialog.remove_graph(self), "flat", "trash", "Удалить график")
        self.fit = button("", self.plot.reset_zoom, "flat", "fit", "Вписать график")
        self.more = button("…", self.options, "bar", hint="Действия с графиком")
        self.more.hide()
        self.legend = QListWidget()
        self.legend.setProperty("keepText", True)
        self.legend.setFlow(QListView.LeftToRight)
        self.legend.setWrapping(False)
        self.legend.setSelectionMode(QListWidget.NoSelection)
        self.legend.setHorizontalScrollMode(QListWidget.ScrollPerPixel)
        self.legend.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.legend.setFrameShape(QFrame.NoFrame)
        self.legend.setFixedHeight(self.fontMetrics().height() + 26)
        layout = lay(self, 8, 3, True)
        self.toolbar = row(self.title, self.channel, self.mode, self.log, self.fit, self.remove, self.more, spacing=4)
        layout.addWidget(self.toolbar)
        layout.addWidget(self.legend)
        layout.addWidget(self.plot, 1)
        self.plot.installEventFilter(self)
        self.legend.viewport().installEventFilter(self)
        self.plot.logToggleRequested.connect(self.log.toggle)
        self.plot.viewportChanged.connect(lambda: dialog.link_zoom(self))
        self.plot.cursorChanged.connect(lambda x: dialog.link_cursor(self, x))
        for box in (self.mode, self.channel):
            box.currentIndexChanged.connect(self.configure)
        self.log.toggled.connect(self.toggle_log)

    def options(self):
        self.activate()
        menu = QMenu(self)
        if self.mode.isHidden():
            modes = menu.addMenu(tr("Вид сигнала"))
            for i in range(self.mode.count()):
                action = modes.addAction(self.mode.itemText(i))
                action.setCheckable(True)
                action.setChecked(i == self.mode.currentIndex())
                action.triggered.connect(lambda checked, index=i: self.mode.setCurrentIndex(index))
        scale = menu.addAction(self.log.text())
        scale.setCheckable(True)
        scale.setChecked(self.log.isChecked())
        scale.triggered.connect(self.log.toggle)
        menu.addAction(self.fit.toolTip(), self.plot.reset_zoom)
        menu.addSeparator()
        delete = menu.addAction(self.remove.toolTip(), self.remove.click)
        delete.setEnabled(self.remove.isEnabled())
        menu.popup(self.more.mapToGlobal(self.more.rect().bottomLeft()))
        menu.aboutToHide.connect(menu.deleteLater)

    def set_tiled(self, enabled):
        self.plot.set_tiled(enabled, self.dialog.tile_scale.currentData())
        margin = 3 if enabled else 8
        self.layout().setContentsMargins(margin, margin, margin, margin)
        self.mode.setSizePolicy(QSizePolicy.Ignored if enabled else QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.toolbar.layout().setStretch(2, int(enabled))
        self.compact_controls()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.compact_controls()

    def compact_controls(self):
        compact = self.plot.tiled
        narrow = compact and self.width() < 465 * max(1., self.fontMetrics().height() / 16)
        # Move the mode to the actions menu before its label becomes unreadable.
        available = self.width() - self.title.sizeHint().width() - self.channel.sizeHint().width()
        self.mode.setVisible(not narrow or available > self.more.sizeHint().width() + 118)
        self.more.setVisible(narrow)
        for widget in (self.log, self.fit, self.remove):
            widget.setVisible(not narrow)
        self.legend.setFixedHeight(self.fontMetrics().height() + (8 if compact else 26))
        self.legend.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff if compact else Qt.ScrollBarAsNeeded)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonPress:
            self.activate()
        return super().eventFilter(obj, event)

    def activate(self):
        self.dialog.activate(self)

    def configure(self):
        if self.mode.currentData() == "ppm" and isinstance(self.average, int):
            self.average = 0
        self.activate()
        self.load()

    def toggle_log(self):
        self.activate()
        if self.report:
            self.draw()

    def spec(self):
        return self.indices, self.channel.currentData(), self.mode.currentData(), self.log.isChecked(), self.average

    def update_modes(self):
        current = self.mode.currentData()
        with QSignalBlocker(self.mode):
            self.mode.clear()
            for code, text in self.dialog.modes().items():
                self.mode.addItem(text, code)
            if self.mode.findData(current) < 0 and current.startswith("ratio:"):
                self.mode.addItem(tr("Отношение к ВС") + " · " + isotope(current.partition(":")[2]), current)
            self.mode.setCurrentIndex(max(0, self.mode.findData(current)))

    def cancel(self):
        self.timer.stop()
        if self.future is not None:
            self.future.cancel()
            self.future = None

    def load(self):
        self.cancel()
        self.report = None
        self.mode.setToolTip(self.mode.currentText())
        if self.indices:
            periods = int(self.average[1:]) if isinstance(self.average, str) else 0
            self.future = _WORKER.submit(compare, self.dialog.shell, self.indices, self.channel.currentData(),
                                         self.mode.currentData(), align=self.dialog.origin.currentData() == "aligned",
                                         unit=self.dialog.unit, periods=periods, smooth=0 if periods else self.average)
            self.timer.start()
        self.draw()

    def poll(self):
        if self.future is None or not self.future.done():
            return
        self.timer.stop()
        job, self.future = self.future, None
        try:
            self.report = job.result()
        except Exception as exc:
            self.report = {"series": {}, "skipped": {}, "error": str(exc) or "Нет данных для выбранных каналов."}
        self.draw()

    def draw(self):
        data = self.report or {}
        skipped = data.get("skipped", {})
        names = {i: self.dialog.sample_name(i) for i in self.indices}
        self.legend.clear()
        for i, name in names.items():
            color = "#969696" if i in skipped else self.dialog.color(i)
            entry = QListWidgetItem(_swatch(color), name + ("  ⚠" if i in skipped else ""), self.legend)
            entry.setToolTip(name + ("\n" + tr(skipped[i]) if i in skipped else ""))
        if data.get("series"):
            values = {str(i): y for i, y in data["series"].items()}
            self.plot.set_data(data["x"], values, {str(i): self.dialog.color(i) for i in data["series"]},
                               data["xlabel"], data["ylabel"], self.log.isChecked(),
                               series_labels={str(i): names[i] for i in data["series"]})
            self.dialog.restore_zoom(self)
        else:
            error = "Выберите образцы слева." if not self.indices else "Подготовка графика…"
            error = data.get("error") or next(iter(skipped.values()), error)
            self.plot.set_data([], {}, {}, "", "", error=error)
        self.dialog.update_status()


class CompareDialog(Dialog):
    def __init__(self, owner, indices):
        super().__init__(owner)
        self.owner = owner
        self.cards = []
        self.active = None
        self.zoom = None
        self._colors = {}
        self.setWindowTitle("Сравнение измерений")
        self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        area = self.screen().availableGeometry()
        self.resize(min(1200, area.width()-36), min(800, area.height()-50))
        self.bind()
        self.channels = {c: isotope(c) for i in range(len(self.a.items)) for c in self.a.trace(i)["channels"]}
        body = lay(self, 12, 8, True)
        self.add = button("Добавить график", self.add_graph, "primary", "plus")
        self.origin = combo({"native": "Исходное время", "aligned": "Совместить начало сигнала"})
        self.layout_mode = combo({"rows": "Друг под другом", "columns": "Рядом", "tiles": "Плиткой"})
        self.link = QCheckBox("Связать X")
        self.link.setChecked(True)
        self.export = button("Сохранить PNG…", self.save_png, "", "save")
        self.fit_all = button("Вписать все", self.reset_all, "bar", "fit")
        body.addWidget(row(self.add, self.origin, self.layout_mode, self.link, self.fit_all, None, self.export))
        side = lay(vertical=True)
        self.average = combo({})
        self.average.setAccessibleName("Усреднение")
        self.average.setProperty("keepText", True)
        self.average.currentIndexChanged.connect(self.change_average)
        self.heading = label("", "heading")
        self.heading.setProperty("keepText", True)
        side.addWidget(self.heading)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Найти измерение")
        side.addWidget(self.search)
        self.all = button("Все", lambda: self.bulk(True), "flat")
        self.clear = button("Снять", lambda: self.bulk(False), "flat")
        self.selection = button("Из выделения", self.add_selection, "flat", hint="Добавить выделенные в проекте")
        self.selection.setVisible(hasattr(owner, "selected_indices"))
        side.addWidget(row(self.all, self.clear, None, self.selection, spacing=2))
        self.samples = QListWidget()
        self.samples.setItemDelegate(_CheckRow(self.samples))
        self.samples.setProperty("keepText", True)
        self.samples.setAlternatingRowColors(True)
        self.samples.setUniformItemSizes(True)
        side.addWidget(self.samples, 1)
        self.copy_button = button("Образцы на все графики", self.copy_samples)
        side.addWidget(self.copy_button)
        side.addWidget(row(label("Усреднение", "sub"), self.average))
        self.tile_scale = combo({0: "Авто", .75: "75 %", .9: "90 %", 1.: "100 %", 1.15: "115 %"})
        self.tile_scale.setAccessibleName("Масштаб осей")
        self.tile_scale.setToolTip("Размер подписей и толщина линий в плитках")
        self.scale_row = row(label("Масштаб осей", "sub"), self.tile_scale)
        side.addWidget(self.scale_row)
        self.stack = Panels("compare.stack", vertical=True)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidget(self.stack)
        self.scroll.setMinimumWidth(280)
        self.tiles = QWidget(self)
        self.tiles.hide()
        self.tile_box = lay(self.tiles, spacing=6, vertical=True)
        self.tile_rows = []
        self.scroll.viewport().installEventFilter(self)
        body.addWidget(split("compare.main", [side, self.scroll], [310, 860], stretch=1), 1)
        self.status = label("", "sub", True)
        self.status.setProperty("keepText", True)
        footer = row(self.status, button("Закрыть", self.accept))
        footer.layout().setStretch(0, 1)
        body.addWidget(footer)
        self.samples.itemChanged.connect(self.select)
        self.search.textChanged.connect(self.filter)
        self.populate()
        ids = tuple(dict.fromkeys(i for i in indices if 0 <= i < len(self.a.items)))
        saved = getattr(owner, "_comparison_state", None)
        if saved and saved["project"] == self.project:
            self.origin.setCurrentIndex(saved["origin"])
            self.link.setChecked(saved["linked"])
            self.layout_mode.setCurrentIndex(saved["layout"])
            self.tile_scale.setCurrentIndex(saved.get("tile_scale", 0))
            self._colors = saved["colors"].copy()
            for spec in saved["graphs"]:
                self.create(*spec)
            self.activate(self.cards[saved["active"]])
            self.include(ids)
        else:
            channel = getattr(owner, "channel", None)
            mode = owner.mode.currentData() if hasattr(owner, "mode") else "raw"
            log = hasattr(owner, "log") and owner.log.isChecked()
            control = getattr(owner, "periods" if mode == "ppm" else "signal_average", None)
            average = (control.currentData() or 0) if control is not None else 0
            if mode == "ppm" and average:
                average = "p" + str(average)
            self.create(ids, channel, mode, log, average)
        self.origin.currentIndexChanged.connect(self.reload)
        self.link.toggled.connect(self.toggle_link)
        self.layout_mode.currentIndexChanged.connect(self.arrange)
        self.tile_scale.currentIndexChanged.connect(self.scale_tiles)
        self.finished.connect(self.finish)

    def bind(self):
        session = copy(self.owner.session)
        self.a = session.analysis
        self.project = self.identity(self.a)
        self.unit = getattr(self.owner, "unit", "ppm")
        session.analysis = self.a.fork(self.a.settings)
        self.shell = Shell(session)

    @staticmethod
    def identity(a):
        return id(a.raw), tuple(s["trace"] for s in a.items)

    def modes(self):
        result = {k: tr(v).replace("ppm", units.title(self.unit)) for k, v in SIGNAL_STAGES.items() if k != "ratio"}
        for i in range(len(self.a.items)):
            if internal := calibration.primary(self.a, i):
                result["ratio:"+internal] = tr("Отношение к ВС") + " · " + isotope(internal)
        if not any(k.startswith("ratio:") for k in result):
            result["ratio"] = tr("Отношение к ВС")
        result["relative"] = tr("Относительная интенсивность, %")
        return result

    def color(self, i):
        if i not in self._colors:
            n = len(self._colors)
            self._colors[i] = PALETTE[n] if n < len(PALETTE) else QColor.fromHsv(n*137 % 360, 185, 183).name()
        return self._colors[i]

    def sample_name(self, i):
        item = self.a.items[i]
        kind = tr(KINDS[item["kind"]])
        role = item["role"]
        if role == "blank":
            kind = tr(ROLES[role])
        elif role == "reference":
            kind += " · " + tr(ROLES[role])
        return f"№{i+1}  {item['name']}  ·  {kind}"

    def populate(self):
        with QSignalBlocker(self.samples):
            self.samples.clear()
            for i in range(len(self.a.items)):
                name = self.sample_name(i)
                item = QListWidgetItem(name, self.samples)
                item.setSizeHint(self.samples.fontMetrics().size(Qt.TextSingleLine, name) + QSize(56, 10))
                item.setData(Qt.UserRole, i)
                item.setToolTip(name)
                item.setCheckState(Qt.Unchecked)
        self.filter()

    def filter(self):
        query = self.search.text().casefold().split()
        for i in range(self.samples.count()):
            item = self.samples.item(i)
            item.setHidden(any(word not in item.text().casefold() for word in query))

    def averages(self, card):
        choices = {0: tr("Без усреднения")}
        if card.mode.currentData() != "ppm":
            choices.update({n: tr("3 отсчёта" if n == 3 else f"{n} отсчётов") for n in (3, 5, 11, 21)})
        if isinstance(card.average, str) or any(self.a.items[i].get("laser") for i in card.indices):
            choices.update({"p"+str(n): tr(text + " лазера") for n, text in PERIODS.items() if n})
        return choices

    def change_average(self):
        self.active.average = self.average.currentData()
        self.active.load()

    def create(self, ids, channel, mode, log, average):
        if channel not in self.channels:
            channel = next(iter(self.channels))
        modes = self.modes()
        if mode == "ratio" and mode not in modes:
            mode = next(("ratio:" + internal for i in ids if (internal := calibration.primary(self.a, i))),
                        next(k for k in modes if k.startswith("ratio:")))
        if mode not in modes:
            mode = "raw"
        card = _PlotCard(self, ids, channel, mode, log, average)
        self.cards.append(card)
        if self.layout_mode.currentData() != "tiles":
            self.stack.addWidget(card)
            card.show()
        self.activate(card)
        self.arrange()
        card.load()

    def add_graph(self):
        ids, current, mode, log, average = self.active.spec()
        # Prefer an unused channel measured on every selected sample.
        common = set(self.channels)
        for i in ids:
            common.intersection_update(self.a.trace(i)["channels"])
        used = {c.channel.currentData() for c in self.cards}
        channel = next((k for k in self.channels if k in common and k not in used), current)
        self.create(ids, channel, mode, log, average)

    def remove_graph(self, card):
        if len(self.cards) == 1:
            return
        i = self.cards.index(card)
        self.cards.remove(card)
        card.cancel()
        card.setParent(None)
        card.deleteLater()
        self.activate(self.cards[min(i, len(self.cards)-1)] if self.active is card else self.active)
        self.arrange()

    def eventFilter(self, obj, event):
        if (event.type() == QEvent.Resize and hasattr(self, "scroll") and obj is self.scroll.viewport()
                and self.scroll.widget() is self.tiles and self.cards):
            self.arrange_tiles()
        return super().eventFilter(obj, event)

    def reset_all(self):
        self.zoom = None
        for card in self.cards:
            with QSignalBlocker(card.plot):
                card.plot.reset_zoom()

    def scale_tiles(self):
        if self.layout_mode.currentData() == "tiles":
            for card in self.cards:
                card.plot.set_tiled(True, self.tile_scale.currentData())
            self.arrange_tiles()

    def arrange_tiles(self):
        area = self.scroll.maximumViewportSize()
        # The compact controls depend on font, language and DPI. Do not
        # prefer a wider grid that forces a scrollbar when another fits.
        card = self.cards[-1]
        widgets = (card.title, card.channel, card.more)
        width = 16 + sum(w.minimumSizeHint().width() for w in widgets)
        height = 22 + card.fontMetrics().height() + max(w.minimumSizeHint().height() for w in widgets)
        scale = max(.8, card.plot.base_axis * (self.tile_scale.currentData() or .75))
        counts = _tile_counts(len(self.cards), area.width(), area.height(),
                              max(width, round(84 * scale) + 100), height + round(56 * scale) + 33)
        if tuple(map(len, self.tile_rows)) == counts and all(
                c.parentWidget() is self.tiles for c in self.cards):
            return
        while self.tile_box.count():
            line = self.tile_box.takeAt(0).layout()
            while line.count():
                line.takeAt(0)
            line.deleteLater()
        self.tile_rows = []
        start = 0
        for count in counts:
            line = lay(spacing=6)
            self.tile_box.addLayout(line, 1)
            cards = self.cards[start:start+count]
            self.tile_rows.append(cards)
            for card in cards:
                line.addWidget(card, 1)
                card.show()
            start += count

    def arrange(self):
        multiple = len(self.cards) > 1
        self.link.setEnabled(multiple)
        self.layout_mode.setEnabled(multiple)
        self.copy_button.setEnabled(multiple)
        for card in self.cards:
            card.remove.setEnabled(multiple)
        layout = self.layout_mode.currentData()
        tiled = layout == "tiles"
        self.scale_row.setVisible(tiled)
        target = self.tiles if tiled else self.stack
        if self.scroll.widget() is not target:
            old = self.scroll.takeWidget()
            old.hide()
            old.setParent(self)
            self.scroll.setWidget(target)
            target.show()
        for card in self.cards:
            card.set_tiled(tiled)
        if tiled:
            self.arrange_tiles()
            return
        self.tile_rows = []
        for card in self.cards:
            if card.parentWidget() is not self.stack:
                self.stack.addWidget(card)
                card.show()
        self.stack.setOrientation(Qt.Vertical if layout == "rows" else Qt.Horizontal)
        self.stack.key = f"panels/v1/compare.stack/{layout}/{len(self.cards)}"
        self.stack.setMinimumSize(0, 0)
        self.stack.setMinimumSize(self.stack.minimumSizeHint())
        self.stack.initialize([500] * len(self.cards))
        QTimer.singleShot(0, self, self.scroll_to_active)

    def scroll_to_active(self):
        if self.active:
            self.scroll.ensureWidgetVisible(self.active, 0, 0)

    def activate(self, card):
        self.active = card
        for n, other in enumerate(self.cards, 1):
            other.title.setText(f"{tr('График')} {n}")
            active = card is other
            other.title.setChecked(active)
            if other.property("active") != active:
                other.setProperty("active", active)
                other.style().unpolish(other)
                other.style().polish(other)
        self.show_selection()
        self.update_status()

    def show_selection(self):
        with QSignalBlocker(self.average):
            self.average.clear()
            for code, text in self.averages(self.active).items():
                self.average.addItem(text, code)
            self.average.setCurrentIndex(max(0, self.average.findData(self.active.average)))
            self.average.setEnabled(self.average.count() > 1)
        ids = set(self.active.indices)
        self.heading.setText(f"{tr('Образцы')}  ·  {self.active.title.text()}  ({len(ids)})")
        with QSignalBlocker(self.samples):
            for i in range(self.samples.count()):
                item = self.samples.item(i)
                item.setCheckState(Qt.Checked if i in ids else Qt.Unchecked)
                item.setIcon(_swatch(self.color(i)) if i in ids else QIcon())

    def select(self):
        self.replace(i for i in range(self.samples.count()) if self.samples.item(i).checkState() == Qt.Checked)

    def bulk(self, checked):
        visible = {i for i in range(self.samples.count()) if not self.samples.item(i).isHidden()}
        if checked:
            self.include(sorted(visible))
        else:
            self.replace(i for i in self.active.indices if i not in visible)

    def add_selection(self):
        self.include(self.owner.selected_indices() or [self.owner.index])

    def include(self, indices):
        self.replace((*self.active.indices, *indices))

    def replace(self, indices):
        ids = tuple(dict.fromkeys(i for i in indices if 0 <= i < len(self.a.items)))
        if self.active.indices != ids:
            self.active.indices = ids
            self.show_selection()
            self.active.load()

    def copy_samples(self):
        for card in self.cards:
            if card.indices != self.active.indices:
                card.indices = self.active.indices
                card.load()

    def link_cursor(self, source, x):
        for card in self.cards:
            if card is not source:
                card.plot.linked_cursor(x if self.link.isChecked() else None)

    def toggle_link(self, checked):
        self.link_cursor(None, None)
        self.zoom = None
        if checked:
            self.link_zoom(self.active)

    def link_zoom(self, source):
        if self.link.isChecked() and not source.plot._error:
            self.zoom = source.plot._zoom
            for card in self.cards:
                if card is not source:
                    self.restore_zoom(card)

    def restore_zoom(self, card):
        if self.link.isChecked() and not card.plot._error:
            region = self.zoom
            if region:
                region = bound_x(region[0], region[1]-region[0], card.plot._extent)
            card.plot.linked_zoom(region)

    def update_status(self):
        self.export.setEnabled(bool(self.cards) and all(c.report and not c.plot._error for c in self.cards))
        data = self.active.report or {}
        count = f"{len(data.get('series', {}))} / {len(self.active.indices)}"
        missing = data.get("skipped", {})
        if missing:
            note = tr("Пропущено") + "  ·  " + "   ".join(dict.fromkeys(map(tr, missing.values())))
        elif self.active.plot._error:
            note = tr(self.active.plot._error)
        elif self.active.mode.currentData() == "relative":
            note = tr("100 % — максимум в интервале сигнала после исключения отмеченных отсчётов и усреднения.")
        else:
            note = tr("Между отсчётами линии интерполированы только для отображения.")
        self.status.setText(f"{count}  ·  {note}")

    def reload(self):
        self.zoom = None
        for card in self.cards:
            card.load()

    def sync_project(self):
        a = self.owner.session.analysis
        unit = getattr(self.owner, "unit", "ppm")
        if a is self.a and self.unit == unit:
            return
        if self.identity(a) != self.project:
            self.reject()
            self.owner._comparison_state = None
            return
        self.bind()
        self.populate()
        self.show_selection()
        for card in self.cards:
            card.update_modes()
            card.load()

    def sync_language(self):
        self.populate()
        self.activate(self.active)
        for card in self.cards:
            card.update_modes()
            card.draw()

    def finish(self):
        for card in self.cards:
            card.cancel()
        self.owner._comparison_state = dict(project=self.project, colors=self._colors.copy(),
                                            graphs=[c.spec() for c in self.cards], active=self.cards.index(self.active),
                                            origin=self.origin.currentIndex(), linked=self.link.isChecked(),
                                            tile_scale=self.tile_scale.currentIndex(), layout=self.layout_mode.currentIndex())

    def snapshot(self):
        if not self.export.isEnabled():
            raise ValueError("Нет данных для выбранных каналов.")
        rows = self.tile_rows or ([self.cards] if self.stack.orientation() == Qt.Horizontal else [[c] for c in self.cards])
        offsets = {}
        width = height = 0
        for row_cards in rows:
            x = row_height = 0
            for card in row_cards:
                offsets[card] = x, height
                w, h = card.plot.snapshot_size()
                x += w
                row_height = max(row_height, h)
            width = max(width, x)
            height += row_height
        if width * height > 50_000_000:
            raise ValueError("Слишком большой рисунок. Уменьшите окно или число графиков.")
        result = QImage(width, height, QImage.Format_RGB32)
        if result.isNull():
            raise ValueError("Недостаточно памяти для снимка графика.")
        result.fill(Qt.white)
        with QPainter(result) as painter:
            for card in self.cards:
                title = card.channel.currentText() + "  ·  " + card.mode.currentText()
                if card.average:
                    title += "  ·  " + self.averages(card)[card.average]
                if self.a.raw.get("demo"):
                    title += "  ·  DEMO"
                image = card.plot.snapshot(title)
                painter.drawImage(*offsets[card], image)
        return result

    def save_png(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("Сохранить PNG…"),
                                              str(folders.last("figures") / "comparison.png"), "PNG (*.png)")
        if not path:
            return
        try:
            image = self.snapshot()
            target = QSaveFile(path)
            if not (target.open(QIODevice.WriteOnly) and image.save(target, "PNG") and target.commit()):
                raise OSError(target.errorString())
            folders.remember("figures", path)
            self.status.setText(path)
        except (ValueError, OSError) as exc:
            self.status.setText(tr(str(exc)))
