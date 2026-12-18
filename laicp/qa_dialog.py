"""Session QA/QC. One metric, channel and comparable group per chart."""
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QLineEdit,
                               QTableWidgetItem, QToolTip)

from .controls import button, combo, label, lay, number, row, shown, table
from .dialogs import Dialog
from .drift_plot import _limits
from .figure import _linear
from .language import tr
from . import notation
from .panels import split
from .plot import _Graph, _line
from .qa_overview import KINDS, METRICS, ROLES
from .quality import eligible_indices
from .style import isotope


_WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ablate-qa")
_HINTS = {
    "observed": "Среднее исходного фона до фильтрации. Для бланка используется выбранный участок или вся запись.",
    "applied": "Среднее значение вычтенного фона на участке сигнала.",
    "net": "Средний чистый сигнал с применёнными поправками.",
    "internal": "Каждый назначенный внутренний стандарт (ВС) показан отдельно.",
    "sensitivity": "Чистый сигнал эталона до поправки чувствительности делится на заданную концентрацию в ppm.",
    "recovery": "Recovery = 100 × измеренная концентрация / значение в карточке. Выбирайте повторы одного материала.",
}
_EMPTY = {
    "internal": "Назначьте внутренний стандарт в калибровке.",
    "sensitivity": "В калибровке укажите концентрацию для измеренного канала внешнего эталона.",
    "recovery": "Выберите отложенные измерения и проверочную карточку.",
}


class _Chart(_Graph):
    activated = Signal(int)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(360, 185)
        self.setMouseTracking(True)
        self.set_data(None, False)

    def set_data(self, group, clock, limits=()):
        self.group, self.clock, self.limits = group, clock, limits
        self.positions = {}
        self.update()

    def paintEvent(self, event):
        self.positions = {}
        with QPainter(self) as p:
            p.fillRect(self.rect(), Qt.white)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QColor("#263752"))
            self._axis_font(p, 12, True)
            g = self.group
            if not g or not g["n"]:
                p.drawText(self.rect(), Qt.AlignCenter, tr("Нет значений для графика"))
                return
            title = isotope(g["channel"]) + "  ·  " + tr(METRICS[g["metric"]])
            p.drawText(QPointF(12, 18*self._space), p.fontMetrics().elidedText(
                title, Qt.ElideRight, self.width()-24))
            left, top = 86*self._space, 29*self._space
            area = QRectF(left, top, self.width()-left-22, self.height()-top-44*self._space)
            points = g["points"]
            lo, hi = _limits([r["x"] for r in points], .035)
            a, b = _limits([r["value"] for r in points if r["value"] is not None] + list(self.limits), .13)

            def px(x):
                return area.left() + area.width()*(x-lo)/(hi-lo)

            def py(y):
                return area.bottom() - area.height()*(y-a)/(b-a)

            self._axis_font(p, 11)
            for y in _linear(a, b, max(3, area.height()/(26*self._space))):
                self._y_tick(p, area, py(y), y)
            ticks = _linear(lo, hi, area.width()/(90*self._space))
            if not self.clock:
                stride = max(1, round((hi-lo)*90*self._space/area.width()))
                ticks = range(points[0]["x"], points[-1]["x"]+1, stride)
            for x in ticks:
                if self._grid:
                    _line(p, px(x), area.top(), px(x), area.bottom(), "#e4ebf1")
                self._x_tick(p, area, px(x), x)
            self._x_title(p, area, "Время от начала серии, с" if self.clock else "№ исходной записи")
            _line(p, area.left(), area.bottom(), area.right(), area.bottom(), "#70849c", False)
            _line(p, area.left(), area.top(), area.left(), area.bottom(), "#70849c", False)
            _line(p, area.left(), py(g["mean"]), area.right(), py(g["mean"]), "#008577", True, 1.4)
            for v in self.limits:
                _line(p, area.left(), py(v), area.right(), py(v), "#b35319", False, 1.3)
            # A duplicate integration is not a new acquisition on the control chart.
            connect = g["role"] != "sample" and len({r["trace"] for r in points}) == len(points)
            previous = None
            for n, r in enumerate(points):
                if r["value"] is None:
                    previous = None
                    continue
                pos = self.positions[n] = QPointF(px(r["x"]), py(r["value"]))
                if previous is not None and connect and previous.x() < pos.x():
                    p.setPen(QPen(QColor("#bea0dd"), self._line_width))
                    p.drawLine(previous, pos)
                previous = pos
            p.setPen(QPen(QColor("white"), 1))
            p.setBrush(QColor("#7434a7"))
            for pos in self.positions.values():
                p.drawEllipse(pos, 4.5, 4.5)

    def _hit(self, pos):
        distance, n = min((((point-pos).manhattanLength(), n) for n, point in self.positions.items()),
                          default=(100, None))
        return n if distance <= 10 else None

    def mouseMoveEvent(self, event):
        n = self._hit(event.position())
        self.setCursor(Qt.PointingHandCursor if n is not None else Qt.ArrowCursor)
        if n is None:
            QToolTip.hideText()
        else:
            p = self.group["points"][n]
            QToolTip.showText(event.globalPosition().toPoint(),
                              f'№ {p["index"]+1} · {p["name"]} · {shown(p["value"])}', self)

    def mousePressEvent(self, event):
        n = self._hit(event.position())
        if n is not None and event.button() == Qt.LeftButton:
            self.activated.emit(n)


class QualityDashboard(Dialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner, self.a = owner, owner.a
        self.needs_intervals = any(item.get("unmarked") for item in self.a.items) and not any(
            item.get("included", True) and item.get("role") != "blank" for item in self.a.items)
        self.setWindowTitle("Контрольные карты · QA/QC")
        self.setSizeGripEnabled(True)
        screen = self.screen().availableGeometry()
        self.resize(min(1100, screen.width()-40), min(760, screen.height()-60))
        self.report = self.current = self.future = None
        self.guides = {}
        self.timer = QTimer(self, interval=40)
        self.timer.timeout.connect(self._finish)
        self.finished.connect(self._stop)

        col = lay(self, 14, 8, True)
        self.metric_box = combo(METRICS)
        self.channel, self.group = QComboBox(), QComboBox()
        for box, title, size in ((self.metric_box, "Показатель", 20), (self.channel, "Канал", 6),
                                 (self.group, "Группа", 22)):
            box.setAccessibleName(title)
            box.setMinimumContentsLength(size)
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        filters = lay()
        for box, stretch in ((self.metric_box, 4), (self.channel, 1), (self.group, 4)):
            filters.addWidget(box, stretch)
        col.addLayout(filters)
        self.hint, self.note = label("", "sub", True), label("", "teal", True)
        col.addWidget(self.hint)
        panel = getattr(owner, "results_panel", None)
        if panel is not None and panel.a is self.a:
            self.indices, self.record = list(panel.indices), panel.record
        else:
            self.indices, self.record = [], None
        self.pick = button("Выбрать измерения…", self._pick_spectra)
        self.card = button("Карточка эталона…", self._pick_card)
        self.qc = row(self.pick, self.card, None)
        self.qc.setEnabled(not self.needs_intervals)
        self.qc.hide()
        col.addWidget(self.qc)
        self.stats = label("", "heading", True)
        col.addWidget(self.stats)
        self.chart = _Chart()
        self.chart.activated.connect(self._open)
        self.grid = table(["№", "Измерение", "№ записи", "Время, с", "Значение", "Примечание"],
                          "qa.chart", (60, 170, 95, 105, 120, 200), (1, 5))
        self.grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.grid.cellActivated.connect(self._open)
        self.lower, self.upper = QLineEdit(), QLineEdit()
        for field, text in ((self.lower, "Нижний предел"), (self.upper, "Верхний предел")):
            field.setAccessibleName(text)
            field.setPlaceholderText(text)
            field.setMaximumWidth(145)
            field.textChanged.connect(self._limits)
        self.limit_warning = label("", "sub", True)
        self.limits = row("Ориентиры лаборатории", self.lower, self.upper,
                          self.limit_warning, None, "Пунктир — среднее")
        self.limits.setToolTip("Только для этой карты до закрытия окна. Пределы не влияют на расчёты.")
        area = lay(vertical=True)
        area.addWidget(self.chart, 1)
        area.addWidget(self.limits)
        col.addWidget(split("qa.chart", (area, self.grid), (380, 185), vertical=True), 1)
        col.addWidget(self.note)
        footer = lay()
        footer.addWidget(label("Щелчок по точке или двойной щелчок по строке откроет измерение.", "sub", True), 1)
        footer.addWidget(button("Матрица качества…", self.open_matrix))
        footer.addWidget(button("Закрыть", self.reject))
        col.addLayout(footer)
        self.metric_box.currentIndexChanged.connect(self._channels)
        self.channel.currentIndexChanged.connect(self._groups)
        self.group.currentIndexChanged.connect(self._show)
        self._calculate()

    def open_matrix(self):
        from .inspection_ui import open_inspection
        self.accept()
        open_inspection(self.owner, "matrix", channel=self.channel.currentData())

    def _stop(self):
        self.timer.stop()
        if self.future:
            self.future.cancel()

    def _calculate(self):
        self._stop()
        self.report = None
        self._channels()
        if not any(item.get("included", True) for item in self.a.items):
            return
        self.note.setText("Выполняется расчёт…")
        options = dict(indices=self.indices, record=self.record) if self.indices and self.record else {}
        worker = self.a.fork(self.a.settings)
        self.future = _WORKER.submit(worker.analytics, self.owner.index, "qa_overview", options)
        self.timer.start()

    def _finish(self):
        if not self.future.done():
            return
        self.timer.stop()
        try:
            self.report, self.checkpoint = self.future.result()
        except Exception as exc:
            self.note.setText(str(exc))
            return
        self._channels()

    def _pick_spectra(self):
        from .spectrum_picker import SpectrumPicker
        blocked = set(range(len(self.a.items))) - set(eligible_indices(self.a))
        dlg = SpectrumPicker(self.a, blocked, self, control=True)
        if dlg.exec():
            self.indices = list(dlg.selection)
            self._calculate()
        dlg.deleteLater()

    def _pick_card(self):
        from .library_dialog import LibraryDialog
        try:
            channels = list(dict.fromkeys(c for i in self.indices for c in self.a.trace(i)["channels"]))
            dlg = LibraryDialog(self.a.raw, channels or list(self.owner.colors), self, choose=True,
                                initial=self.record)
            dlg.use.setText("Выбрать для проверки")
            if dlg.exec():
                self.record = dlg.selected_record
                self.guides.clear()
                self._calculate()
            dlg.deleteLater()
        except (ValueError, OSError) as exc:
            self.note.setText(str(exc))

    def _channels(self):
        metric = self.metric_box.currentData()
        self.hint.setText(_HINTS[metric])
        self.qc.setVisible(metric == "recovery")
        self.pick.setText(f"Выбрано измерений · {len(self.indices)}" if self.indices else "Выбрать измерения…")
        self.card.setText(self.record["name"][:40] if self.record else "Карточка эталона…")
        self.groups = [g for g in (self.report or {}).get("groups", []) if g["metric"] == metric]
        with QSignalBlocker(self.channel):
            previous = self.channel.currentData() or self.owner.channel
            self.channel.clear()
            for c in dict.fromkeys(g["channel"] for g in self.groups):
                self.channel.addItem(isotope(c), c)
            if self.channel.findData(previous) >= 0:
                self.channel.setCurrentIndex(self.channel.findData(previous))
        self._groups()

    def _groups(self):
        with QSignalBlocker(self.group):
            previous = self.group.currentText()
            self.group.clear()
            selected = -1
            for j, g in enumerate(self.groups):
                if g["channel"] != self.channel.currentData():
                    continue
                parts = (tr(ROLES[g["role"]]), g["material"], tr(KINDS[g["kind"]]), notation.channels(g["internal"]))
                self.group.addItem(" · ".join(filter(None, parts)), j)
                if any(p["index"] == self.owner.index for p in g["points"]):
                    selected = self.group.count() - 1
            if self.group.findText(previous) >= 0:
                self.group.setCurrentText(previous)
            elif selected >= 0:
                self.group.setCurrentIndex(selected)
        self._show()

    def _show(self):
        j = self.group.currentData()
        self.channel.setEnabled(bool(self.groups))
        self.group.setEnabled(self.group.count() > 0)
        self.group.setToolTip(self.group.currentText())
        self.current = self.groups[j] if j is not None else None
        self.grid.setRowCount(0)
        self.stats.clear()
        self.chart.set_data(None, False)
        self.limits.setEnabled(False)
        self.limit_warning.clear()
        self.note.clear()
        g = self.current
        if not g:
            self.lower.clear()
            self.upper.clear()
            metric = self.metric_box.currentData()
            if self.needs_intervals:
                self.note.setText(tr("Сначала задайте фон и сигнал."))
            elif metric == "recovery" and self.report and self.indices and self.record:
                self.note.setText(" ".join(tr(notation.channels(note)) for note in self.report["warnings"]))
            else:
                self.note.setText(_EMPTY.get(metric, "Нет включённых измерений."))
            return
        clock = self.report["clock"]
        self.limits.setEnabled(bool(g["n"]))
        self.key = tuple(g[k] for k in ("metric", "channel", "role", "kind", "material", "internal"))
        with QSignalBlocker(self.lower), QSignalBlocker(self.upper):
            lower, upper = self.guides.get(self.key, ("", ""))
            self.lower.setText(lower)
            self.upper.setText(upper)
        self._limits()
        self.grid.setColumnHidden(3, not clock)
        self.grid.setRowCount(len(g["points"]))
        for n, p in enumerate(g["points"]):
            cells = (p["index"]+1, p["name"], p["trace"]+1, shown(p["x"]), shown(p["value"]), tr(p["status"]))
            for k, value in enumerate(cells):
                cell = QTableWidgetItem(str(value))
                cell.setToolTip(str(value))
                if k == 0:
                    cell.setTextAlignment(Qt.AlignCenter)
                elif k not in (1, 5):
                    cell.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.grid.setItem(n, k, cell)
        stats = [f'{tr("Записей")}  {g["n"]}', f'{tr("Среднее")}  {shown(g["mean"])}',
                 f'SD  {shown(g["sd"])}', f'RSD, %  {shown(g["rsd"], 4)}']
        notes = []
        if not clock:
            notes.append("Время серии условное. По оси X показан номер исходной записи.")
        if len(set(p["trace"] for p in g["points"])) < len(g["points"]):
            notes.append("Для статистики интервалы одной записи усреднены.")
        if g["role"] == "sample":
            notes.append("Разброс разных образцов не характеризует повторяемость.")
        if g["metric"] == "recovery":
            notes.extend(self.report["warnings"])
            if g["mean"] is not None:
                stats.append(f'{tr("Смещение, %")}  {shown(g["mean"]-100)}')
        if g["n"] == 1:
            notes.append("Для SD нужны хотя бы две записи.")
        self.stats.setText("     ·     ".join(stats))
        self.note.setText(" ".join(tr(notation.channels(note)) for note in notes))

    def _limits(self):
        if not self.current:
            return
        self.guides[self.key] = (self.lower.text(), self.upper.text())
        values = ()
        self.limit_warning.clear()
        try:
            low, high = number(self.lower), number(self.upper)
            if low is not None and high is not None and low >= high:
                raise ValueError
            if any(abs(v) > 1e300 for v in (low, high) if v is not None):
                raise ValueError
            values = tuple(v for v in (low, high) if v is not None)
        except ValueError:
            self.limit_warning.setText("Проверьте пределы")
        self.chart.set_data(self.current, self.report["clock"], values)

    def _open(self, n):
        if self.current and self.owner.a is self.a and self.isVisible():
            i = self.current["points"][n]["index"]
            self.accept()
            self.owner.open_measurement(i, self.current["channel"])
