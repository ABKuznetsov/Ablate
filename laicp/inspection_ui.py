"""Explore analytical results without changing the displayed series or reordering the project."""
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPointF, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QColor, QKeySequence, QPen, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QInputDialog,
                               QLineEdit, QStyledItemDelegate, QTableView)

from . import calibration, inspection_data as data, notation, units
from .columns import columns
from .controls import button, combo, label, lay, row, shown
from .dialogs import Dialog
from .language import tr
from .result_tools import ResultProxy, copy_rows, selection
from .standards import matched_key

_MODES = {"matrix": "Матрица качества", "channel": "Аналит по серии",
          "calculation": "Показать расчёт", "history": "История обработки"}
_WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ablate-inspection")
_MARKS = {"ok": "✓", "warning": "!", "error": "×", "assigned": "◆", "skip": "—"}
_FILL = {"ok": "#d8efe8", "warning": "#ffe5af", "error": "#facbd2", "assigned": "#e5d7fa", "skip": "#e2e5eb"}


def open_inspection(owner, mode="matrix", index=None, channel=None):
    if not owner.a.items:
        owner.message(tr("Сначала импортируйте измерения."))
        return
    dialog = InspectionWorkspace(owner, mode, index, channel)
    dialog.exec()
    dialog.deleteLater()


class _Thumb(QStyledItemDelegate):
    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        blocks = index.data(Qt.UserRole+1)
        if not blocks:
            return
        painter.save()
        area = option.rect.adjusted(3, 3, -3, -3)
        painter.setClipRect(area)
        painter.fillRect(area, QColor("white"))
        painter.setPen(QPen(QColor("#783eb8"), 1.15))
        lo, hi = min(v[0] for v in blocks), max(v[1] for v in blocks)
        scale = max(hi-lo, 1e-20)
        last = None
        for n, (low, high) in enumerate(blocks):
            x = area.left() + n*max(1, area.width()-1)/max(1, len(blocks)-1)
            y = area.bottom() - (low-lo)*(area.height()-1)/scale
            top = area.bottom() - (high-lo)*(area.height()-1)/scale
            painter.drawLine(QPointF(x, y), QPointF(x, top))
            centre = QPointF(x, (y+top)/2)
            if last is not None:
                painter.drawLine(last, centre)
            last = centre
        painter.restore()


class _Model(QAbstractTableModel):
    def __init__(self, mode, report, unit, parent):
        super().__init__(parent)
        self.mode, self.rows = mode, report["rows"]
        if mode == "matrix":
            self.headers = ["№", "Измерение", *map(notation.isotope, report["channels"])]
            self.widths = [58, 150] + [68]*len(report["channels"])
        elif mode == "channel":
            self.headers = ["№", "Измерение", "Сигнал", unit, "Фон, CPS", "Чистый, CPS", "S, CPS/ppm",
                            "Эталон", "ВС", "Проверка", "Роль", "Среднее, CPS", "Множитель"]
            self.widths = [52, 120, 115, 93, 93, 103, 105, 118, 77, 220, 99, 110, 105]
        elif mode == "history":
            self.headers = ["№ записи", "Измерение", "Канал", "A · "+unit, "B · "+unit, "Δ · "+unit,
                            "Δ, %", "Примечание"]
            self.widths = [80, 148, 85, 108, 108, 110, 95, 206]
        else:
            self.headers = ["Параметр", "Значение", "Единицы / источник"]
            self.widths = [290, 330, 195]

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, i, orientation, role):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return tr(self.headers[i])

    def data(self, idx, role):
        if not idx.isValid():
            return
        r, c = idx.row(), idx.column()
        entry = self.rows[r]
        diagnosis = None
        if self.mode == "matrix" and c >= 2:
            diagnosis = entry["cells"][c-2]
        elif self.mode == "channel" and c == 0:
            diagnosis = entry["cells"][0]
        if diagnosis:
            code, reason, _ = diagnosis
            if role == Qt.BackgroundRole:
                return QColor(_FILL[code])
            if role == Qt.ForegroundRole:
                return QColor("#211c37")
            if role in (Qt.ToolTipRole, Qt.AccessibleTextRole):
                return tr(reason)
            if self.mode == "matrix":
                if role == Qt.TextAlignmentRole:
                    return Qt.AlignCenter
                if role == Qt.UserRole:
                    return tr(reason)
                if role == Qt.DisplayRole:
                    return _MARKS[code]
                return
        if self.mode == "channel" and c == 2:
            if role == Qt.UserRole+1:
                return entry["signal"]
            if role == Qt.ToolTipRole:
                return tr("Исходный сигнал · индивидуальная шкала")
            return
        if role not in (Qt.UserRole, Qt.DisplayRole, Qt.ToolTipRole, Qt.TextAlignmentRole):
            return
        if self.mode in ("matrix", "channel"):
            val = entry["index"]+1 if c == 0 else entry["name"] if c == 1 else entry["values"][c-3]
            translate = c in (9, 10) and self.mode == "channel"
        else:
            val = entry[c]
            translate = c == 7 if self.mode == "history" else c == 0 or entry[0] in (
                "Роль", "Проверка", "Модель фона серии", "Локальный фон", "Нормализация", "Статус пары",
                "Модель дрейфа чувствительности", "Ограничения оценки")
        if role == Qt.UserRole:
            return val
        if role == Qt.TextAlignmentRole:
            return Qt.AlignVCenter | Qt.AlignRight if type(val) in (float, int) else None
        if val is None or val == "":
            return "—"
        if type(val) is float and role == Qt.DisplayRole:
            return shown(val, 9)
        return tr(str(val)) if translate else str(val)


class _Proxy(ResultProxy):
    warnings = False

    def filterAcceptsRow(self, r, parent):
        src = self.sourceModel()
        if self.warnings and src.mode in ("matrix", "channel"):
            if not any(cell[0] in ("warning", "error") for cell in src.rows[r]["cells"]):
                return False
        return super().filterAcceptsRow(r, parent)


class InspectionWorkspace(Dialog):
    def __init__(self, owner, mode="matrix", index=None, channel=None):
        super().__init__(owner, layout_key="inspection.workspace")
        self.owner, self.a = owner, owner.a
        self.unit = getattr(owner, "unit", "ppm")
        self.history = owner.session.history
        self.index = owner.index if index is None else index
        self.channel = channel or owner.channel
        self.report = self.future = self.audit = self.proxy = None
        self.timer = QTimer(self, interval=40)
        self.timer.timeout.connect(self.finish)
        self.finished.connect(self.stop)
        self.setWindowTitle("Контроль и происхождение результатов")
        self.resize(1120, 660)
        self.setSizeGripEnabled(True)
        body = lay(self, 14, 9, True)
        self.mode_box = combo(_MODES, mode)
        self.channel_box = QComboBox()
        self.channel_box.setAccessibleName("Канал")
        self.channel_box.setMinimumWidth(105)
        self.find = QLineEdit(placeholderText="Найти в таблице")
        self.find.setClearButtonEnabled(True)
        self.warnings = QCheckBox("Только замечания")
        self.copy = button("Выделение", self.copy_selected, "flat", "copy", "Копировать выделение")
        body.addWidget(row(self.mode_box, self.channel_box, self.find, self.warnings, self.copy))
        self.versions = [QComboBox(), QComboBox()]
        for box in self.versions:
            box.setProperty("keepText", True)
            box.setMinimumContentsLength(18)
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.add = button("Сохранить точку…", self.add_point, "primary")
        self.point_bar = row("A", self.versions[0], "→ B", self.versions[1], self.add)
        self.point_bar.layout().setStretch(1, 1)
        self.point_bar.layout().setStretch(3, 1)
        body.addWidget(self.point_bar)
        self.title = label("", "heading", True)
        self.title.setTextFormat(Qt.PlainText)
        self.hint = label("", "sub", True)
        body.addWidget(self.title)
        body.addWidget(self.hint)
        self.badges = {}
        for key in data.LABELS:
            badge = self.badges[key] = label()
            badge.setStyleSheet(f"QLabel {{color: #211c37;background: {_FILL[key]};padding: 4px 8px;border-radius:4px}}")
        self.legend = row(*self.badges.values(), None)
        body.addWidget(self.legend)
        self.grid = QTableView()
        self.grid.setAlternatingRowColors(True)
        self.grid.verticalHeader().hide()
        self.grid.setShowGrid(False)
        self.grid.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.thumb = _Thumb(self.grid)
        self.grid.doubleClicked.connect(self.activate)
        self.copy_key = QShortcut(QKeySequence.Copy, self.grid, self.copy_selected)
        self.copy_key.setContext(Qt.WidgetShortcut)
        body.addWidget(self.grid, 1)
        self.note = label("", "teal", True)
        self.note.setTextFormat(Qt.PlainText)
        body.addWidget(self.note)
        self.raw = button("Сигнал", lambda: self.jump("signal"))
        self.cal = button("Калибровка", lambda: self.jump("calibration"))
        self.source = button("Источник значения…", lambda: self.jump("source"))
        self.why = button("Показать расчёт…", lambda: self.switch("calculation"), "primary")
        self.series = button("Аналит по серии…", lambda: self.switch("channel"))
        self.log = button("История…", lambda: self.switch("history"))
        self.links = row(self.raw, self.cal, self.source, self.why, self.series, self.log)
        body.addWidget(row(self.links, None, button("Закрыть", self.reject)))
        self.mode_box.currentIndexChanged.connect(self.change_mode)
        self.channel_box.currentIndexChanged.connect(self.choose_channel)
        self.find.textChanged.connect(self.filter)
        self.warnings.toggled.connect(self.filter)
        for box in self.versions:
            box.currentIndexChanged.connect(self.calculate)
        self.change_mode()

    @property
    def mode(self):
        return self.mode_box.currentData()

    def switch(self, key):
        self.mode_box.setCurrentIndex(self.mode_box.findData(key))

    def stop(self):
        self.timer.stop()
        if self.future:
            self.future.cancel()
            self.future = None

    def change_mode(self):
        mode = self.mode
        with QSignalBlocker(self.find):
            self.find.clear()
        self.warnings.setVisible(mode in ("matrix", "channel"))
        self.legend.setVisible(mode == "matrix")
        self.point_bar.setVisible(mode == "history")
        self.links.setVisible(mode != "history")
        self.why.setVisible(mode != "calculation")
        self.series.setVisible(mode != "channel")
        with QSignalBlocker(self.channel_box):
            self.channel_box.clear()
            if mode == "history":
                self.channel_box.addItem(tr("Все каналы"), "")
            for c in data.keys(self.a):
                self.channel_box.addItem(notation.isotope(c), c)
            self.channel_box.setCurrentIndex(0 if mode == "history" else max(0, self.channel_box.findData(self.channel)))
        if mode == "history":
            self.points()
        self.calculate()

    def points(self):
        points = self.history.processing_points()
        right = self.history.selected_settings
        left = max((i for i in points if i < right), default=max(points))
        for box, selected in zip(self.versions, (left, right)):
            with QSignalBlocker(box):
                box.clear()
                for n, name in points.items():
                    text = f"R{n}" + (" · " + name if name else "")
                    if n == right:
                        text += " · " + tr("Текущая")
                    box.addItem(text, n)
                box.setCurrentIndex(box.findData(selected))

    def add_point(self):
        name, ok = QInputDialog.getText(self, tr("Контрольная точка"), tr("Название версии обработки"))
        if not ok or not self.current():
            return
        try:
            data.checkpoint(self.owner.session, name)
        except ValueError as exc:
            self.note.setText(tr(str(exc)))
            return
        self.a = self.owner.a
        self.owner.refresh()
        self.points()
        self.calculate()

    def current(self):
        if self.owner.a is not self.a or self.owner.session.history is not self.history:
            self.note.setText(tr("Проект изменился. Откройте окно заново."))
            return False
        return True

    def choose_channel(self):
        c = self.channel_box.currentData()
        if c:
            self.channel = c
        if self.mode == "matrix" and self.proxy:
            r = max(0, self.grid.currentIndex().row())
            self.grid.setCurrentIndex(self.proxy.index(r, self.channel_box.currentIndex()+2))
        else:
            self.calculate()

    def calculate(self):
        self.stop()
        if self.proxy:
            self.grid.setModel(None)
            self.proxy.deleteLater()
        self.report = self.proxy = self.audit = None
        self.links.setEnabled(False)
        self.copy.setEnabled(False)
        self.note.clear()
        self.hint.clear()
        self.title.clear()
        if not self.current():
            return
        current = self.history.selected_settings
        previous = None
        args = {"unit": self.unit}
        if self.mode != "matrix":
            args["channel"] = self.channel_box.currentData() or None
        if self.mode == "history":
            previous, current = [box.currentData() for box in self.versions]
            self.hint.setText(tr("Только рассчитанные аналиты в пробах. Сопоставление по исходной записи. "
                                 "При нескольких окнах должны совпасть и границы сигнала. Δ = B − A."))
            if current == previous:
                self.note.setText(tr("Выберите две разные версии. В истории сохраняются каждое изменение и именованные точки."))
                return
        if self.mode == "calculation":
            args["index"] = self.index
        self.note.setText(tr("Выполняется расчёт…"))
        self.future = _WORKER.submit(data.run, self.history, self.mode, current, previous, **args)
        self.timer.start()

    def finish(self):
        if not self.future or not self.future.done():
            return
        self.timer.stop()
        future, self.future = self.future, None
        if not self.current():
            return
        try:
            self.report, self.audit = future.result()
        except Exception as exc:
            self.note.setText(tr(str(exc)))
            return
        model = self.proxy = _Proxy(self.grid)
        source = _Model(self.mode, self.report, units.title(self.unit), model)
        model.setSourceModel(source)
        self.grid.setSortingEnabled(False)
        self.grid.setItemDelegateForColumn(2, self.thumb if self.mode == "channel" else None)
        self.grid.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        self.grid.setModel(model)
        self.grid.setSortingEnabled(self.mode != "calculation")
        self.grid.verticalHeader().setDefaultSectionSize(46 if self.mode == "channel" else 29)
        columns(self.grid, "inspection." + self.mode, source.widths,
                {"calculation": (1,), "channel": (9,), "history": (1, 7)}.get(self.mode, range(2, source.columnCount())))
        self.grid.selectionModel().currentChanged.connect(self.selected)
        if self.mode == "matrix":
            from collections import Counter
            counts = Counter(cell[0] for entry in source.rows for cell in entry["cells"])
            for key, badge in self.badges.items():
                badge.setText(tr(data.LABELS[key]) + f"  {counts[key]}")
            self.hint.setText(tr("Двойной щелчок откроет сигнал, калибровку или источник. Это диагностика расчёта, а не приёмка серии."))
        elif self.mode == "channel":
            self.hint.setText(tr("Исходные сигналы в индивидуальном масштабе. S — отклик эталона до поправки чувствительности. "
                                 "Значения эталонов и ВС заданы."))
        elif self.mode == "calculation":
            result = self.report["result"]
            self.title.setText(self.caption() + "   ·   " + shown(result, 9) + " " + units.title(self.unit))
            self.hint.setText(tr(self.report["reason"]))
        else:
            a, b = [box.currentData() for box in self.versions]
            self.title.setText(f"R{a} → R{b}   ·   " + tr("Изменения концентраций"))
        self.filter()

    def filter(self):
        if not self.proxy or not self.report:
            return
        self.proxy.warnings = self.warnings.isChecked()
        self.proxy.search(self.find.text(), -1)
        count = self.proxy.rowCount()
        self.copy.setEnabled(bool(count))
        self.links.setEnabled(bool(count))
        self.note.setText(tr("Строк") + f" · {count}" if count else tr("Нет подходящих строк."))
        if count:
            r, c = 0, 0
            if self.mode in ("matrix", "channel"):
                r = max(0, self.proxy.mapFromSource(self.proxy.sourceModel().index(self.index, 0)).row())
                c = self.channel_box.currentIndex()+2 if self.mode == "matrix" else 1
            self.grid.setCurrentIndex(self.proxy.index(r, c))
            self.selected(self.grid.currentIndex())

    def caption(self):
        return f"№{self.index+1}   ·   {self.a.items[self.index]['name']}   ·   {notation.isotope(self.channel)}"

    def selected(self, idx, *_):
        if not idx.isValid() or self.mode not in ("matrix", "channel") or not self.report:
            return
        r = self.proxy.mapToSource(idx).row()
        self.index = self.report["rows"][r]["index"]
        if self.mode == "matrix" and idx.column() >= 2:
            self.channel = self.report["channels"][idx.column()-2]
            with QSignalBlocker(self.channel_box):
                self.channel_box.setCurrentIndex(idx.column()-2)
        col = self.channel_box.currentIndex() if self.mode == "matrix" else 0
        code, reason, _ = self.report["rows"][r]["cells"][col]
        self.title.setText(self.caption())
        self.note.setText(tr(data.LABELS[code]) + ("  ·  " + tr(reason) if reason != data.LABELS[code] else ""))

    def activate(self, idx):
        if self.mode not in ("matrix", "channel") or not self.proxy or not idx.isValid():
            return
        self.selected(idx)
        r = self.proxy.mapToSource(idx).row()
        c = self.channel_box.currentIndex() if self.mode == "matrix" else 0
        self.jump(self.report["rows"][r]["cells"][c][2])

    def jump(self, target):
        if not self.current():
            return
        owner, i, c = self.owner, self.index, self.channel
        if target == "source":
            refs = [i] if i in self.a.references else calibration.assigned(self.a, i, c)
            records = self.a.cal.get("library", {})
            cards = [records.get(self.a.materials[j]) for j in refs]
            doc = next((v for v in cards if v and not matched_key(v["values"], c)), None)
            doc = doc or next((v for v in cards if v), None)
            if doc:
                from .library_dialog import LibraryDialog
                try:
                    inspector = LibraryDialog(self.a.raw, [c], self, initial=doc)
                    key = matched_key(doc["values"], c)
                    grid = inspector.editor.grid
                    for r in range(grid.rowCount()):
                        if grid.item(r, 0).text() == key:
                            grid.setCurrentCell(r, 0)
                            break
                    inspector.exec()
                    inspector.deleteLater()
                except (ValueError, OSError) as exc:
                    self.note.setText(tr(str(exc)))
                return
            target = "calibration"
        self.accept()
        owner.open_measurement(i, c)
        if target == "calibration":
            owner.calibration()

    def copy_selected(self):
        if not self.current() or not self.proxy:
            return
        rows = selection(self.grid)
        if rows and self.owner.confirm_export() and self.current():
            copy_rows(rows)
