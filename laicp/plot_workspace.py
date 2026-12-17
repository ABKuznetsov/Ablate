"""Signal plot layouts. Editing stays in the workbench's single session."""
from dataclasses import replace

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QCheckBox, QMenu, QScrollArea, QWidget

from .controls import button, combo, label, lay, row
from .dialogs import Dialog
from .language import tr
from .notation import isotope
from .panels import split
from .plot import Plot
from .plot_reference import reference
from .shell import FULL_SIGNAL_STAGES, SIGNAL_STAGES
from .signal_gallery import Gallery, SCALES


LAYOUTS = {1: "Один график", 2: "Два графика", 4: "Четыре графика"}
MODES = {key: title for key, title in SIGNAL_STAGES.items() if key in FULL_SIGNAL_STAGES}


def add_plot_menu(owner, menu):
    """The menu is built before the central chart exists."""
    sub = menu.addMenu("Графики измерений")
    def add(text, fn):
        owner.action(sub, text, lambda: fn(owner.plots) if owner.a.items else None)
    add("Галерея измерений", lambda w: w.show_gallery(True))
    add("Временная шкала серии", lambda w: w.show_gallery(False))
    sub.addSeparator()
    for n, title in LAYOUTS.items():
        add(title, lambda w, n=n: w.set_count(n))
    add("Отдельное окно сигнала", lambda w: w.detach())
    sub.addSeparator()
    add("Закрепить для сравнения", lambda w: w.pin())
    add("Закрепить медиану группы", lambda w: w.pin(True))
    add("Снять закрепление", lambda w: w.unpin())
    add("Блокировка масштаба X", lambda w: w.lock_x.toggle())
    add("Блокировка масштаба Y", lambda w: w.lock_y.toggle())


def _compact(box, title, size=6):
    box.setAccessibleName(title)
    box.setMinimumContentsLength(size)
    box.setSizeAdjustPolicy(box.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.currentTextChanged.connect(box.setToolTip)
    box.setToolTip(box.currentText())
    return box


class SignalPanel(QWidget):
    """One secondary plot. Data and windows are projected by Shell.chart."""
    def __init__(self, workspace, mode):
        super().__init__()
        self.work = workspace
        self.channel = _compact(combo({}), "Канал графика", 4)
        self.mode = _compact(combo(MODES, mode), "Стадия обработки графика", 8)
        self.log = QCheckBox("Лог Y")
        self.plot = Plot()
        self.plot.logToggleRequested.connect(self.log.toggle)
        self.plot.windowsChanged.connect(workspace.owner.set_windows)
        self.plot.windowsPreviewed.connect(workspace.owner.show_intervals)
        workspace.connect_plot(self.plot)
        self.wanted = None
        self.keys = ()
        self.channel.currentIndexChanged.connect(self._select)
        self.mode.currentIndexChanged.connect(self.refresh)
        self.log.toggled.connect(self.refresh)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.plot)
        layout = lay(self, 0, 3, True)
        tools = row(self.channel, self.mode, self.log, spacing=3)
        tools.layout().setStretch(1, 1)
        layout.addWidget(tools)
        layout.addWidget(self.scroll, 1)

    def _select(self):
        self.wanted = self.channel.currentData()
        self.refresh()

    def refresh(self):
        w, view = self.work.owner, self.work.view
        if not view or view.index != w.index or not w.a.items or w.refreshing:
            return
        keys = tuple(w.trace["channels"])
        if self.keys != keys:
            self.keys = keys
            with QSignalBlocker(self.channel):
                self.channel.clear()
                self.channel.addItem(tr("Видимые"), "")
                for c in keys:
                    self.channel.addItem(isotope(c), c)
                default = w.channel if self.wanted is None else self.wanted
                self.channel.setCurrentIndex(max(0, self.channel.findData(default)))
                self.channel.setToolTip(self.channel.currentText())
        c = self.channel.currentData()
        mode = self.mode.currentData()
        sub = replace(view, mode=mode, channels=(c,) if c else view.channels,
                      channel=c or w.channel, log=self.log.isChecked(), separate=False, full_record=True)
        self.plot.intervals_locked = w.plot.intervals_locked
        try:
            chart = w.shell.chart(sub)
            chart.pop("missing", None)
            self.plot.set_data(colors=w.colors, masks=w.item.get("masks"), **chart)
            self.plot.linked_zoom(w.plot._zoom)
        except (ValueError, ArithmeticError) as exc:
            self.plot.set_data([], {}, {}, "", "", error=str(exc))

    def state(self):
        return dict(channel=self.wanted, mode=self.mode.currentData(), log=self.log.isChecked())

    def restore(self, state):
        if not isinstance(state, dict):
            return
        with QSignalBlocker(self.mode), QSignalBlocker(self.log):
            key, mode = state.get("channel"), state.get("mode")
            self.keys = ()
            self.wanted = key if isinstance(key, str) and len(key) <= 16 else None
            if isinstance(mode, str) and mode in MODES:
                self.mode.setCurrentIndex(self.mode.findData(mode))
            self.log.setChecked(state.get("log") is True)


class PlotWorkspace(QWidget):
    def __init__(self, owner, scroll):
        super().__init__()
        self.owner = owner
        self.owner._extra_plot = None
        self.view = self._raw = self._identity = None
        self._gallery = False
        self._pinned = ()
        self._count = 1
        self._detached = None
        self._tab = -1
        self.layout_box = _compact(combo(LAYOUTS), "Количество графиков", 8)
        self.layout_box.currentIndexChanged.connect(lambda: self.set_count(self.layout_box.currentData()))
        self.gallery_button = button("Галерея", lambda: self.show_gallery(not self._gallery), "flat", "panels")
        self.pin_button = button("Закрепить", lambda: self.unpin() if self._pinned else self.pin(),
                                 "flat", "ref", "Закрепить для сравнения")
        self.pin_button.setCheckable(True)
        self.pin_more = button("", lambda: None, "tiny", "down", "Выбрать способ сравнения")
        menu = QMenu(self.pin_more)
        menu.addAction("Закрепить для сравнения", lambda: self.pin())
        menu.addAction("Закрепить медиану группы", lambda: self.pin(True))
        menu.addAction("Снять закрепление", self.unpin)
        self.pin_more.setMenu(menu)
        self.lock_x, self.lock_y = QCheckBox("X"), QCheckBox("Y")
        for box, name in ((self.lock_x, "Блокировка масштаба X"), (self.lock_y, "Блокировка масштаба Y")):
            box.setAccessibleName(name)
            box.setToolTip(name)
            box.toggled.connect(self._lock)
        self.external = button("↗", self.detach, "tiny", hint="Отдельное окно сигнала")
        self.signal_tools = row(self.layout_box, self.pin_button, self.pin_more, spacing=3)
        self.scale_tools = row(label("Фиксировать", "sub"), self.lock_x, self.lock_y, spacing=4)
        self.toolbar = row(self.gallery_button, self.signal_tools, None, self.scale_tools, self.external, spacing=5)
        self.note = label("", "sub", True)
        self.note.setProperty("keepText", True)
        self.note.hide()
        self.gallery = Gallery(owner)
        self.gallery.canvas.activated.connect(self._open)
        self.gallery.hide()
        self.connect_plot(owner.plot)
        self.panels = [SignalPanel(self, mode) for mode in ("background_net", "filtered", "net")]
        self.top = split("signal.row1", [scroll, self.panels[0]], [500, 500])
        self.bottom = split("signal.row2", self.panels[1:], [500, 500])
        self.grid = split("signal.grid", [self.top, self.bottom], [325, 325], vertical=True)
        for group in (self.top, self.bottom, self.grid):
            group.setStretchFactor(1, 1)
        self.panels[0].hide()
        self.bottom.hide()
        layout = lay(self, 0, 4, True)
        layout.addWidget(self.toolbar)
        layout.addWidget(self.note)
        layout.addWidget(self.grid, 1)
        layout.addWidget(self.gallery, 1)

    def connect_plot(self, plot):
        plot.viewportChanged.connect(lambda: self._sync(plot, "linked_zoom", plot._zoom))
        plot.cursorChanged.connect(lambda x: self._sync(plot, "linked_cursor", x))
        plot.windowsPreviewed.connect(lambda data: self._sync(plot, "linked_windows", data))

    @property
    def pinned(self):
        return bool(self._pinned)

    def _active_panels(self):
        return self.panels[:self._count-1] + ([self._detached] if self._detached else [])

    def _sync(self, source, operation, value):
        if self.view is None:
            return
        for other in [self.owner.plot, *(s.plot for s in self._active_panels())]:
            if other is not source and not other._error and other._x == source._x:
                getattr(other, operation)(value)

    def _lock(self):
        for plot in [self.owner.plot, *(p.plot for p in self._active_panels())]:
            plot.lock_axes(self.lock_x.isChecked(), self.lock_y.isChecked())

    def clear(self):
        self.view = self._raw = self._identity = None
        self._pinned = ()
        self._gallery = False
        self.gallery.clear()
        self.gallery.canvas.current = -1
        self.pin_button.setChecked(False)
        self.note.hide()
        self.lock_x.setChecked(False)
        self.lock_y.setChecked(False)
        for panel in self.panels:
            panel.plot.set_data([], {}, {}, "", "")
        if self.owner._extra_plot:
            self.owner._extra_plot.reject()

    def begin(self, tab):
        """Return True when the gallery has rendered and a timeline isn't needed."""
        w = self.owner
        if self._raw is not w.a.raw:
            if self._raw is not None:
                self.clear()
            self._raw = w.a.raw
        self._tab, self.view = tab, None
        gallery = tab == 0 and self._gallery
        full = tab == 1 and w.mode.currentData() in FULL_SIGNAL_STAGES
        editable = full and not w.separate.isChecked() and not w.heatmap.isChecked()
        self._count = self.layout_box.currentData() if editable else 1
        self.gallery_button.setVisible(tab == 0)
        self.gallery_button.setText(tr("Временная шкала" if gallery else "Галерея"))
        self.signal_tools.setVisible(tab == 1)
        self.layout_box.setEnabled(editable)
        self.pin_button.setEnabled(editable or bool(self._pinned))
        self.pin_more.setEnabled(editable)
        self.scale_tools.setVisible(not gallery)
        self.lock_y.setEnabled(not w.separate.isChecked() and not w.heatmap.isChecked())
        self.note.setVisible(bool(self._pinned) and tab == 1)
        if not editable and self._pinned:
            self.note.setText(tr("Закрепление видно на совмещённом графике сигнала по времени."))
        self.panels[0].setVisible(self._count > 1)
        self.bottom.setVisible(self._count == 4)
        self.grid.setVisible(not gallery)
        self.gallery.setVisible(gallery)
        w.graph_tools.setVisible(tab != 2 and not gallery)
        if hasattr(w, "channel_bar"):
            w.channel_bar.setVisible(tab != 2 and not gallery)
        w.legend.setVisible(tab != 2 and not gallery)
        w.profile_opts.setVisible(tab != 2 and not gallery)
        if self._detached and w._extra_plot:
            w._extra_plot.setVisible(full)
        if gallery:
            self.gallery.refresh()
            return True
        if self.gallery._key is not None:
            self.gallery.clear()
        return False

    def update_charts(self, view):
        w = self.owner
        if self._tab != 1 or view.mode not in FULL_SIGNAL_STAGES:
            return
        self.view = view
        for panel in self._active_panels():
            panel.refresh()
        if self._detached and w._extra_plot:
            w._extra_plot.setWindowTitle(tr("Сигнал") + " · " + w.item["name"])
        self._lock()
        if self._pinned and not w.plot._separate:
            self._overlay()

    def _open(self, index):
        self.owner.open_measurement(index, self.gallery.channel.currentData())

    @property
    def gallery_active(self):
        return self._gallery and self.owner.tabs.currentIndex() == 0

    def leave_gallery(self):
        if self._gallery:
            self._gallery = False
            if self.owner.tabs.currentIndex() == 0:
                self.owner.view_change()

    def show_gallery(self, enabled=True):
        self._gallery = enabled
        if self.owner.tabs.currentIndex():
            self.owner.tabs.setCurrentIndex(0)
        else:
            self.owner.view_change()

    def _signal(self):
        w = self.owner
        if w.mode.currentData() not in FULL_SIGNAL_STAGES:
            w.mode.setCurrentIndex(0)
        if w.heatmap.isChecked():
            w.heatmap.setChecked(False)
        if w.separate.isChecked():
            w.separate.setChecked(False)
        w.tabs.setCurrentIndex(1)

    def set_count(self, count):
        if count not in LAYOUTS:
            return
        with QSignalBlocker(self.layout_box):
            self.layout_box.setCurrentIndex(self.layout_box.findData(count))
        self._signal()
        self.owner.view_change()

    def detach(self):
        w = self.owner
        self._signal()
        def create():
            dlg = Dialog(w, layout_key="signal.external")
            dlg.resize(880, 500)
            self._detached = SignalPanel(self, "raw")
            lay(dlg, 8, 4, True).addWidget(self._detached)
            dlg.finished.connect(lambda: setattr(self, "_detached", None))
            return dlg
        w.show_tool("_extra_plot", create)
        w.draw()

    def pin(self, group=False):
        w = self.owner
        self._signal()
        indices = [w.index]
        if group:
            ids = {}
            for i in w.group_indices():
                item = w.a.items[i]
                if (item.get("included", True) and item["kind"] == w.item["kind"]
                        and item.get("role") == w.item.get("role")):
                    ids.setdefault(item["trace"], i)
            indices = list(ids.values())
            if len(indices) < 2:
                self.pin_button.setChecked(bool(self._pinned))
                w.message("Для медианы нужны два разных включённых измерения одного типа и роли.")
                return
        self._pinned = tuple(indices)
        self._identity = tuple(item["trace"] for item in w.a.items)
        self.pin_button.setChecked(True)
        w.draw()

    def unpin(self):
        self._pinned = ()
        self.pin_button.setChecked(False)
        self.note.hide()
        self.owner.plot.set_reference(None)

    def _overlay(self):
        w, view = self.owner, self.view
        if self._identity != tuple(item["trace"] for item in w.a.items):
            self.unpin()
            return
        c = w.channel if w.channel in view.channels else next(iter(view.channels), "")
        try:
            ref = reference(w.a, w.index, self._pinned, c, view.mode, view.periods or 0, view.smooth)
        except (ValueError, ArithmeticError):
            ref = None
        w.plot.set_reference(ref)
        if not ref:
            text = tr("Нет сопоставимого сигнала. Проверьте канал, стадию обработки и ВС.")
        elif len(self._pinned) == 1:
            i = self._pinned[0]
            text = tr("Пунктир") + f" · {isotope(c)} · № {i+1} {w.a.items[i]['name']}"
        else:
            text = tr("Пунктир и полоса") + f" · {isotope(c)} · " + tr("Медиана и 25–75 %") + f" · N = {ref['count']}"
        if ref:
            text += "   ·   " + tr("Совмещение по началу записи" if w.blank else "Совмещение по началу сигнала")
        self.note.setText(text)
        self.note.setToolTip(text)

    def snapshot(self, title):
        if self._tab == 0 and self._gallery:
            canvas = self.gallery.canvas
            if canvas.width()*canvas.height()*canvas.devicePixelRatioF()**2 > 40_000_000:
                raise ValueError("Для такого размера снимка выберите меньше измерений.")
            image = canvas.grab().toImage()
            if image.isNull():
                raise ValueError("Недостаточно памяти для снимка графика.")
            image.setDevicePixelRatio(1.)
            height = round(34*canvas.devicePixelRatioF())
            output = QImage(image.width(), image.height()+height, QImage.Format_RGB32)
            if output.isNull():
                raise ValueError("Недостаточно памяти для снимка графика.")
            output.fill(Qt.white)
            with QPainter(output) as p:
                p.drawImage(0, height, image)
                p.setPen(Qt.black)
                font = self.font()
                font.setPixelSize(round(height*.44))
                font.setBold(True)
                p.setFont(font)
                caption = "  ·  ".join((self.gallery.channel.currentText(), self.gallery.mode.currentText(),
                                         self.gallery.scale.currentText()))
                p.drawText(8, round(height*.7), caption)
            return output
        if self._tab == 1 and self._pinned:
            title += "   ·   " + self.note.text()
        if self._count == 1:
            return self.owner.plot.snapshot(title)
        panels = self.panels[:self._count-1]
        images = [self.owner.plot.snapshot(title)]
        for p in panels:
            images.append(p.plot.snapshot(p.mode.currentText()))
        width, height = max(i.width() for i in images), max(i.height() for i in images)
        if width*height*len(images) > 160_000_000:
            raise ValueError("Для такого размера снимка выберите меньше каналов.")
        out = QImage(width*2, height*(len(images)//2), QImage.Format_RGB32)
        if out.isNull():
            raise ValueError("Недостаточно памяти для снимка графика.")
        out.fill(Qt.white)
        with QPainter(out) as p:
            for n, image in enumerate(images):
                p.drawImage(n%2*width, n//2*height, image)
        return out

    def state(self):
        return dict(count=self.layout_box.currentData(), gallery=self._gallery,
                    scale=self.gallery.scale.currentData(), panels=[p.state() for p in self.panels])

    def restore(self, state):
        if not isinstance(state, dict):
            return
        count, scale = state.get("count"), state.get("scale")
        with QSignalBlocker(self.layout_box), QSignalBlocker(self.gallery.scale):
            if type(count) is int and count in LAYOUTS:
                self.layout_box.setCurrentIndex(self.layout_box.findData(count))
            if isinstance(scale, str) and scale in SCALES:
                self.gallery.scale.setCurrentIndex(self.gallery.scale.findData(scale))
        self._gallery = state.get("gallery") is True
        if type(state.get("panels")) is list:
            for p, values in zip(self.panels, state["panels"]):
                p.restore(values)
