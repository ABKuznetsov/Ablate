"""Qt adapter for the element-plot workspace."""
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QIODevice, QSaveFile, QSignalBlocker, QSizeF, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog, QFileDialog, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QRubberBand, QSizePolicy, QFrame, QComboBox,
                               QDoubleSpinBox, QSpinBox, QTabWidget, QScrollArea, QWidget)

from laicp import element_patterns as ep, folders, notation, pattern_style as fmt
from .controls import button, combo, label, lay, row
from .dialogs import Dialog
from .panels import split
from .publication import _Preview, _render_to


def _check(listing, key, text, checked):
    item = QListWidgetItem(text, listing)
    item.setData(Qt.UserRole, key)
    item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
    return item


def _checked(listing):
    return [listing.item(j).data(Qt.UserRole) for j in range(listing.count())
            if listing.item(j).checkState() == Qt.Checked]


class _PatternPreview(_Preview):
    def __init__(self, dialog):
        super().__init__()
        self.dialog = dialog
        self.setMouseTracking(True)
        self.outline = QRubberBand(QRubberBand.Rectangle, self)
        self.grab_offset = None

    def viewport(self):
        return self.dialog.fig.project(self.width(), self.height(), 14)

    def mousePressEvent(self, event):
        fig = self.dialog.fig
        if fig and event.button() == Qt.LeftButton:
            self.grab_offset = fig.grab(*event.position().toTuple(), self.viewport())
            self.start_pos = event.position()

    def mouseMoveEvent(self, event):
        fig = self.dialog.fig
        if not fig:
            return
        xy = event.position().toTuple()
        if self.grab_offset:
            _, box = fig.drag(*xy, self.viewport(), self.grab_offset)
            self.outline.setGeometry(*map(round, box))
            self.outline.show()
        self.setCursor(Qt.SizeAllCursor if self.grab_offset or fig.grab(*xy, self.viewport()) else Qt.ArrowCursor)

    def mouseReleaseEvent(self, event):
        grab, self.grab_offset = self.grab_offset, None
        self.outline.hide()
        d = self.dialog
        if grab and d.fig and (event.position()-self.start_pos).manhattanLength() > 3:
            d.legend_position, _ = d.fig.drag(*event.position().toTuple(), self.viewport(), grab)
            with QSignalBlocker(d.legend):
                d.legend.setCurrentIndex(d.legend.findData("manual"))
            d.queue()


class _Appearance(QFrame):
    def __init__(self, dialog):
        super().__init__()
        self.dialog = dialog
        self.setMinimumWidth(264)
        self.setObjectName("panel")
        self.custom = fmt.load()
        self.fields = {}
        t = dialog.t
        layout = lay(self, 9, 7, True)
        layout.addWidget(row(label(t("Оформление", "Appearance"), "heading"), None,
                             button(t("Сбросить", "Reset"), lambda: self.apply(fmt.defaults()), "flat")))
        self.preset = combo(fmt.preset_names(t, self.custom))
        self.preset.setAccessibleName(t("Формат рисунка", "Figure preset"))
        self.preset.activated.connect(self.select)
        layout.addWidget(self.preset)
        self.tabs = QTabWidget()
        self.tabs.tabBar().setObjectName("inspectorTabs")
        layout.addWidget(self.tabs, 1)
        options = fmt.options(t)
        defaults = fmt.defaults()
        for tab, groups in fmt.pages(t):
            page = QWidget()
            stack = lay(page, 8, 6, True)
            scroll = QScrollArea()
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            self.tabs.addTab(scroll, tab)
            for title, items in groups:
                group = lay(vertical=True, spacing=6)
                group.addWidget(label(title, "teal"))
                for key, text in items:
                    val = defaults[key]
                    if key in fmt.RANGES:
                        widget = QSpinBox() if type(val) is int else QDoubleSpinBox()
                        if type(val) is float:
                            widget.setDecimals(1)
                        lo, hi, step = fmt.RANGES[key]
                        widget.setRange(lo, hi)
                        widget.setSingleStep(step)
                        widget.setValue(val)
                        widget.setKeyboardTracking(False)
                        widget.valueChanged.connect(self.changed)
                    elif key in options:
                        widget = combo(options[key], val)
                        widget.currentIndexChanged.connect(self.changed)
                    elif type(val) is bool:
                        widget = QCheckBox(text)
                        widget.setChecked(val)
                        widget.toggled.connect(self.changed)
                    else:
                        widget = QLineEdit()
                        widget.setPlaceholderText(t("Авто", "Auto") if key in ("y_min","y_max") else text)
                        widget.setMaxLength(130)
                        widget.textChanged.connect(self.changed)
                    widget.setAccessibleName(text)
                    widget.setFocusPolicy(Qt.StrongFocus)
                    widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
                    widget.installEventFilter(self)
                    self.fields[key] = widget
                    if type(val) is bool or key in ("title", "x_label", "y_label"):
                        group.addWidget(widget)
                    else:
                        caption = label(text)
                        caption.setMinimumWidth(round(caption.fontMetrics().height() * 6.1))
                        item = row(caption, widget)
                        item.layout().setStretch(1, 1)
                        widget.setMinimumWidth(85)
                        group.addWidget(item)
                    if key == "y_max":
                        group.addWidget(button(t("Автомасштаб Y", "Auto Y range"),
                                               lambda: self.apply({"y_min":"", "y_max":""}), "flat"))
                    if key == "marker":
                        group.addWidget(label(t("0 скрывает маркеры. Цвет и форму выберите слева для выделенных измерений.",
                                                "0 hides markers. Set color and shape for selected measurements on the left."), "sub", True))
                stack.addLayout(group)
                stack.addSpacing(6)
            stack.addStretch()
        layout.addWidget(button(t("Сохранить как мой формат", "Save as my preset"), self.remember,
                                hint=t("Сохранить настройки оформления без заголовков и диапазона Y.",
                                       "Save formatting without titles and Y limits.")))

    def eventFilter(self, target, event):
        if event.type() == QEvent.Wheel and isinstance(target, (QComboBox, QSpinBox, QDoubleSpinBox)) and not target.hasFocus():
            event.ignore()
            return True
        return super().eventFilter(target,event)

    def values(self):
        return {k:(w.isChecked() if isinstance(w,QCheckBox) else w.text() if isinstance(w,QLineEdit)
                   else w.currentData() if isinstance(w,QComboBox) else w.value()) for k,w in self.fields.items()}

    def changed(self, *_):
        vals = self.values()
        self.preset.setCurrentIndex(self.preset.findData(fmt.matching(vals, self.custom)))
        self.fields["stroke"].setEnabled(vals["connect"] != "none")
        self.fields["grid_style"].setEnabled(vals["grid_x"] or vals["grid_y"] or vals["minor_y"])
        self.dialog.queue()

    def select(self, *_):
        name = self.preset.currentData()
        if name != "custom":
            self.apply(fmt.preset(name,self.custom))

    def apply(self, values):
        for k,v in values.items():
            w = self.fields[k]
            with QSignalBlocker(w):
                if isinstance(w,QCheckBox):
                    w.setChecked(v)
                elif isinstance(w,QLineEdit):
                    w.setText(v)
                elif isinstance(w,QComboBox):
                    w.setCurrentIndex(w.findData(v))
                else:
                    w.setValue(v)
        self.changed()

    def remember(self):
        try:
            self.custom = fmt.save(self.values())
            self.preset.clear()
            for k, text in fmt.preset_names(self.dialog.t, self.custom).items():
                self.preset.addItem(text, k)
            self.preset.setCurrentIndex(self.preset.findData("saved"))
        except OSError as exc:
            QMessageBox.warning(self, "Ablate", str(exc))


class PatternDialog(Dialog):
    def __init__(self, owner):
        super().__init__(owner, layout_key="analysis.elements")
        self.owner = owner
        self.book = b = ep.Book(owner.a, owner.ui_language, owner.index, owner.selected_indices(), owner.unit)
        self.finished.connect(self.shutdown)
        self.t = t = b.t
        self.setWindowTitle(t("Анализ по элементам", "Element plots"))
        self.resize(1390, 810)
        self.setSizeGripEnabled(True)
        self.future = self.fig = None
        self.delay = QTimer(self, singleShot=True, interval=95)
        self.delay.timeout.connect(self.calculate)
        self.timer = QTimer(self, interval=45)
        self.timer.timeout.connect(self.finish)
        main = lay(self, 12, 9, True)
        self.mode = combo({k: t(*v) for k, v in ep.MODES.items()}, b.mode)
        self.norm = combo({k: notation.isotope(k) for k in b.channels}, b.denominator)
        self.pair = combo(b.pairs)
        self.pair.setMaximumWidth(360)
        self.pair.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.pair.setMinimumWidth(180)
        self.appearance = _Appearance(self)
        fields = self.appearance.fields
        self.log = fields["log"]
        self.format_button = button(t("Оформление", "Appearance"), lambda: None, "bar")
        self.format_button.setCheckable(True)
        self.format_button.setChecked(True)
        self.format_button.toggled.connect(self.appearance.setVisible)
        self.norm_title = label(t("Делить на", "Divide by"))
        self.pair_title = label(t("Калибровка", "Calibration"))
        main.addWidget(row(label(t("Величина", "Quantity"), "heading"), self.mode, self.norm_title,
                           self.norm, self.pair_title, self.pair, None, self.format_button, spacing=10))

        samples = lay(vertical=True)
        self.samples, self.channels = QListWidget(), QListWidget()
        self.samples.setAlternatingRowColors(True)
        self.channels.setAlternatingRowColors(True)
        self.samples.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.sample_count = label("", "sub")
        self.channel_count = label("", "sub")
        def controls(title, listing, count):
            return row(label(title, "heading"), count, None,
                       button(t("Все", "All"), lambda: self.check(listing, True), "flat"),
                       button(t("Снять", "Clear"), lambda: self.check(listing, False), "flat"))
        samples.addWidget(controls(t("Измерения", "Measurements"), self.samples, self.sample_count))
        self.search = QLineEdit(placeholderText=t("Найти измерение", "Find measurement"))
        self.search.setClearButtonEnabled(True)
        samples.addWidget(self.search)
        for i in b.names:
            item = _check(self.samples, i, "", i in b.selected)
            self.decorate(item)
        samples.addWidget(self.samples, 1)
        self.name = QLineEdit(placeholderText=t("Подпись в легенде", "Legend label"))
        self.name.setMaxLength(120)
        self.shape = combo(dict(enumerate(ep.SHAPES)))
        self.color = button(t("Цвет", "Color"), self.pick_color)
        samples.addWidget(row(self.name, self.shape, self.color))
        samples.addWidget(label(t("Ctrl / Shift — общий цвет или маркер для выделенных.",
                                  "Ctrl / Shift to set a shared color or marker."), "sub", True))
        channel_box = lay(vertical=True)
        channel_box.addWidget(controls(t("Каналы X", "X channels"), self.channels, self.channel_count))
        visible = set(owner.colors).difference(owner.hidden)
        for key in b.channels:
            _check(self.channels, key, notation.isotope(key), True)
        self.channels.setDragDropMode(QAbstractItemView.InternalMove)
        self.channels.setDefaultDropAction(Qt.MoveAction)
        channel_box.addWidget(self.channels, 1)
        channel_box.addWidget(row(button(t("С графика", "From plot"), lambda: self.check(self.channels, visible)),
                                  None, button("↑", lambda: self.move_channel(-1)),
                                  button("↓", lambda: self.move_channel(1))))
        left = split("analysis.elements.side", [samples, channel_box], [380, 275], vertical=True)
        left.setMinimumWidth(252)
        right = lay(vertical=True)
        self.title = fields["title"]
        self.legend, self.legend_size = fields["legend"], fields["legend_size"]
        self.legend_position = (.97, .04)
        self.preview = _PatternPreview(self)
        self.preview.setMinimumSize(310, 205)
        right.addWidget(self.preview, 1)
        self.status = label("", "sub", True)
        right.addWidget(self.status)
        self.panes = split("analysis.elements", [left, right, self.appearance], [269, 788, 291], stretch=1)
        main.addWidget(self.panes, 1)
        self.downloads = {k: button(title, lambda k=k: self.save(k), "primary" if k == "svg" else "")
                          for k, title in (("csv", t("Данные CSV…", "Data CSV…")), ("pdf", "PDF…"),
                                            ("png", "PNG · 600 dpi…"), ("svg", "SVG…"), ("origin", "OriginPro…"))}
        main.addWidget(row(label(owner.result_label(), "sub", True), None, *self.downloads.values(),
                           button(t("Закрыть", "Close"), self.reject)))
        for widget in (self.mode, self.norm, self.pair):
            widget.currentIndexChanged.connect(self.queue)
        for listing in (self.samples, self.channels):
            listing.itemChanged.connect(self.queue)
        self.channels.model().rowsMoved.connect(self.queue)
        self.search.textChanged.connect(self.find_sample)
        self.samples.itemSelectionChanged.connect(self.style_controls)
        self.name.textEdited.connect(lambda text: self.change(name=text))
        self.shape.activated.connect(lambda _: self.change(shape=self.shape.currentData()))
        if b.selected:
            self.samples.setCurrentRow(list(b.names).index(min(b.selected)))
        self.style_controls()
        self.appearance.changed()

    def find_sample(self, text):
        for j in range(self.samples.count()):
            item = self.samples.item(j)
            item.setHidden(text.strip().casefold() not in item.text().casefold())

    def decorate(self, item):
        i = item.data(Qt.UserRole)
        line = self.book.styles[i]
        icon = QPixmap(11, 11)
        icon.fill(QColor(line.color))
        item.setIcon(QIcon(icon))
        item.setText(f"{ep.SHAPES[line.shape]}  №{i+1}   {line.name or self.book.names[i]}")
        item.setToolTip(self.book.names[i])

    def style_controls(self):
        items = self.samples.selectedItems()
        self.name.setEnabled(len(items) == 1)
        for widget in (self.shape, self.color):
            widget.setEnabled(bool(items))
        first = self.book.styles[items[0].data(Qt.UserRole)] if items else None
        self.name.setText(first.name if len(items) == 1 else "")
        self.shape.setCurrentIndex(first.shape if first else 0)

    def change(self, **fields):
        with QSignalBlocker(self.samples):
            for item in self.samples.selectedItems():
                i = item.data(Qt.UserRole)
                line = replace(self.book.styles[i], **fields)
                self.book.styles[i] = line if line.name.strip() else replace(line, name=self.book.names[i])
                self.decorate(item)
        self.queue()

    def pick_color(self):
        items = self.samples.selectedItems()
        if items:
            color = QColorDialog.getColor(QColor(self.book.styles[items[0].data(Qt.UserRole)].color), self)
            if color.isValid():
                self.change(color=color.name())

    def check(self, listing, state):
        with QSignalBlocker(listing):
            for j in range(listing.count()):
                item = listing.item(j)
                if item.isHidden():
                    continue
                on = item.data(Qt.UserRole) in state if isinstance(state, set) else state
                item.setCheckState(Qt.Checked if on else Qt.Unchecked)
        self.queue()

    def move_channel(self, delta):
        j = self.channels.currentRow()
        target = j + delta
        while 0 <= target < self.channels.count() and self.channels.item(target).isHidden():
            target += delta
        if j >= 0 and 0 <= target < self.channels.count():
            self.channels.insertItem(target, self.channels.takeItem(j))
            self.channels.setCurrentRow(target)
            self.queue()

    def spec(self):
        values = self.appearance.values()
        return self.book.spec(_checked(self.samples), _checked(self.channels), self.mode.currentData(),
                              self.norm.currentData() or "", self.pair.currentData(), self.log.isChecked(),
                              False, self.legend.currentData(), self.title.text(),
                              values["width"], self.legend_size.currentData(), self.legend_position, fmt.style(values))

    def queue(self, *_):
        spec = self.spec()
        self.downloads["png"].setText(f"PNG · {spec.style.dpi} dpi…")
        ratio = spec.mode in ep.RATIOS
        for widget in (self.norm_title, self.norm):
            widget.setVisible(ratio)
        for widget in (self.pair_title, self.pair):
            widget.setVisible(spec.mode == "ppm")
        with QSignalBlocker(self.channels):
            for j in range(self.channels.count()):
                item = self.channels.item(j)
                item.setHidden(item.data(Qt.UserRole) == spec.denominator)
        self.sample_count.setText(f"{len(spec.lines)} / {self.samples.count()}")
        self.channel_count.setText(str(len(set(spec.channels) - {spec.denominator})))
        self.fig = None
        for btn in self.downloads.values():
            btn.setEnabled(False)
        self.status.setText(self.t("Построение…", "Preparing plot…"))
        self.delay.start()

    def shutdown(self, _):
        self.delay.stop()
        self.timer.stop()
        self.book.close()

    def calculate(self):
        if self.future:
            self.future.cancel()
        self.future = self.book.pool.submit(self.book.compute, self.spec())
        self.timer.start()

    def finish(self):
        if not self.future or not self.future.done():
            return
        self.timer.stop()
        job, self.future = self.future, None
        if self.delay.isActive():
            return
        old = self.preview.renderer
        self.preview.renderer = None
        if old is not None:
            old.deleteLater()
        try:
            fig = job.result()
            renderer = QSvgRenderer(QByteArray(fig.svg()), self.preview)
            if not renderer.isValid():
                raise ValueError(self.t("Ошибка SVG.", "Invalid SVG."))
            self.preview.renderer = renderer
            self.fig = fig
            self.status.setText(fig.status(self.book.lang))
            for btn in self.downloads.values():
                btn.setEnabled(True)
        except Exception as exc:
            self.preview.error = str(exc)
            self.status.clear()
        self.preview.update()

    def write(self, path, kind):
        if not self.fig or self.owner.a is not self.book.a:
            raise ValueError(self.t("Обновите рисунок.", "Refresh the plot."))
        target = QSaveFile(str(path))
        if not target.open(QIODevice.WriteOnly):
            raise OSError(target.errorString())
        try:
            if kind in ("png", "pdf"):
                mm = self.fig.width_mm
                _render_to(target, self.preview.renderer, QSizeF(mm, mm*self.fig.height/self.fig.width), kind, self.spec().style.dpi)
            else:
                data = self.fig.svg() if kind == "svg" else self.fig.csv
                if target.write(data) != len(data):
                    raise OSError(target.errorString())
        except Exception:
            target.cancelWriting()
            raise
        if not target.commit():
            raise OSError(target.errorString())

    def save(self, kind):
        if not self.fig or self.owner.a is not self.book.a:
            return
        if kind == "origin":
            from .origin_dialog import open_graph
            return open_graph(self.owner, self.fig.origin(), self)
        if not self.owner.confirm_export():
            return
        stem = "elements-" + (self.spec().denominator or self.spec().mode) + ("-log" if self.log.isChecked() else "")
        path, _ = QFileDialog.getSaveFileName(self, self.windowTitle(), str(folders.last("figures") / (stem+"."+kind)),
                                               f"{kind.upper()} (*.{kind})")
        if not path:
            return
        try:
            if Path(path).suffix.lower() != "." + kind:
                raise ValueError(self.t("Ожидается расширение ", "Expected extension ") + "." + kind)
            self.write(path, kind)
            folders.remember("figures", Path(path))
            self.status.setText(self.t("Сохранено — ", "Saved — ") + Path(path).name)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
