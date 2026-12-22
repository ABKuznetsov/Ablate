"""Series results and links back to the existing single-measurement inspector."""
from laicp.workload import Worker
import json
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QEvent, QModelIndex, QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QFileDialog,
                               QStackedWidget, QTabBar, QTableView, QWidget, QListWidget, QListWidgetItem)

from laicp import folders, language, notation, units, result_columns
from .controls import Dialog, button, combo, label, lay, row, shown
from .columns import columns
from laicp.export import csv_bytes
from laicp.quality import eligible_indices
from .result_tools import ResultProxy, ResultTools, copy_rows
from laicp.series_results import VIEWS, PRIMARY_VIEWS, EXTRA_VIEWS, filter_choices, display_rows, marked_rows
from laicp.workbook import xlsx


_WORKER = Worker("foreground")


def _compute(a, view, options):
    data, checkpoint = a.batch("series_sheet", 0, None, 0, view=view, options=options)
    return json.loads(data), checkpoint


class _Grid(QAbstractTableModel):
    def __init__(self, report, statuses, parent):
        super().__init__(parent)
        self.report, self.statuses = report, statuses
        self.rows = display_rows(report)
        self.headers = [*self.rows[0], "Проверка измерений"]

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows) - 1

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, i, orientation, role):
        if role == Qt.DisplayRole:
            if orientation == Qt.Horizontal:
                return language.tr(notation.channels(self.headers[i]))
            return str(i + 1)

    def data(self, index, role):
        if not index.isValid() or role not in (Qt.DisplayRole, Qt.ToolTipRole, Qt.TextAlignmentRole, Qt.UserRole):
            return None
        n, col = index.row(), index.column()
        if role == Qt.ToolTipRole and col == 1 and self.report.get("coverage"):
            from laicp.review import coverage_text
            detail = self.report["coverage"].get(str(self.report["ids"][n][0]))
            if detail:
                return self.rows[n+1][col] + "\n" + language.tr(notation.channels(coverage_text(detail)))
        if col == len(self.headers) - 1:
            val = " · ".join(dict.fromkeys(self.statuses[i] for i in self.report["ids"][n]))
        else:
            val = self.rows[n + 1][col]
        if role == Qt.UserRole:
            return val
        if role == Qt.TextAlignmentRole:
            if type(val) in (float, int):
                return Qt.AlignRight | Qt.AlignVCenter
            return None
        if role == Qt.ToolTipRole:
            note = self.report.get("cell_notes", {}).get(f"{n}-{col}")
            if note:
                value = str(val) if val is not None else language.tr(self.report["missing"].get(f"{n}-{col}", "—"))
                return self.headerData(col, Qt.Horizontal, Qt.DisplayRole) + "  " + value + "\n" + language.tr(note)
        if val is None:
            reason = self.report.get("missing", {}).get(f"{n}-{col}")
            if reason:
                return language.tr(reason)
            return "—"
        if isinstance(val, float) and role == Qt.DisplayRole:
            return shown(val, 6)
        if self.headers[col] in ("Канал", "ВС", "Канал отношения", "Заданные значения",
                                 "Требуемые аналиты", "Без расчёта", "Замечания к расчёту"):
            val = notation.channels(str(val))
        if self.headers[col] in ("Проверка измерений", "Роль", "Тип", "Статус", "Примечание", "Выдача", "Применено",
                                  "Полнота расчёта", "Замечания к расчёту",
                                  "Предупреждение", "Вклады", "Тип измерения", "Источник ppm",
                                  "Выбран для калибровки", "Условия для u"):
            return language.tr(str(val))
        return str(val)


class _ResultGrid(QTableView):
    """Keep the two identifiers visible over a horizontally scrolled sheet."""

    def __init__(self):
        super().__init__()
        self._pin = False
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.pinned = side = QTableView(self)
        side.hide()
        side.setAlternatingRowColors(True)
        side.setFocusPolicy(Qt.NoFocus)
        side.setFrameShape(QTableView.NoFrame)
        side.verticalHeader().hide()
        side.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        side.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        side.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        side.setSelectionMode(QAbstractItemView.ExtendedSelection)
        side.setEditTriggers(QAbstractItemView.NoEditTriggers)
        side.doubleClicked.connect(self.doubleClicked)
        header = side.horizontalHeader()
        header.setSectionsClickable(True)
        header.setMinimumSectionSize(32)
        header.sectionClicked.connect(self._sort)
        header.sectionResized.connect(self._resize_main)
        header.sectionHandleDoubleClicked.connect(self.resizeColumnToContents)
        self.horizontalHeader().sortIndicatorChanged.connect(self._sort_indicator)
        self.horizontalHeader().sectionResized.connect(self._resize_side)
        self.horizontalScrollBar().valueChanged.connect(self._place)
        self.verticalScrollBar().valueChanged.connect(side.verticalScrollBar().setValue)
        side.verticalScrollBar().valueChanged.connect(self.verticalScrollBar().setValue)
        self.viewport().installEventFilter(self)

    def pin_identifiers(self, enabled):
        side = self.pinned
        self._pin = False
        side.hide()
        side.setModel(self.model() if enabled else None)
        if not enabled:
            return
        side.setSelectionModel(self.selectionModel())
        for col in range(2, self.model().columnCount()):
            side.hideColumn(col)
        for col in (0, 1):
            side.setColumnWidth(col, self.columnWidth(col))
        header = self.horizontalHeader()
        self._sort_indicator(header.sortIndicatorSection(), header.sortIndicatorOrder())
        # Share drag/double-click persistence with the real header.
        layout = header._column_layout
        side.horizontalHeader().viewport().installEventFilter(layout)
        self._pin = True
        self._place()

    def _sort_indicator(self, col, order):
        header = self.pinned.horizontalHeader()
        header.setSortIndicatorShown(0 <= col < 2)
        header.setSortIndicator(col, order)

    def _sort(self, col):
        header = self.horizontalHeader()
        reverse = header.sortIndicatorSection() == col and header.sortIndicatorOrder() == Qt.AscendingOrder
        self.sortByColumn(col, Qt.DescendingOrder if reverse else Qt.AscendingOrder)

    def _resize_main(self, col, old, size):
        if self._pin and col < 2 and self.columnWidth(col) != size:
            self.setColumnWidth(col, size)

    def _resize_side(self, col, old, size):
        if self._pin and col < 2:
            self.pinned.setColumnWidth(col, size)
            self._place()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize and obj is self.viewport():
            self._place()
        return super().eventFilter(obj, event)

    def _place(self, *_):
        side = self.pinned
        if not self._pin or not self.horizontalScrollBar().value():
            side.hide()
            return
        rect = self.viewport().geometry()
        width = self.columnWidth(0) + self.columnWidth(1)
        if width + 140 > rect.width():
            side.hide()
            return
        height = self.horizontalHeader().height()
        side.horizontalHeader().setFixedHeight(height)
        side.verticalHeader().setDefaultSectionSize(self.verticalHeader().defaultSectionSize())
        side.setGeometry(rect.x(), rect.y()-height, width, rect.height()+height)
        side.show()
        side.raise_()
        side.verticalScrollBar().setValue(self.verticalScrollBar().value())

    def scrollTo(self, index, hint=QAbstractItemView.EnsureVisible):
        super().scrollTo(index, hint)
        if self._pin and index.isValid() and index.column() >= 2 and not self.pinned.isHidden():
            x = self.columnViewportPosition(index.column())
            if x < self.pinned.width():
                bar = self.horizontalScrollBar()
                bar.setValue(bar.value()+x-self.pinned.width())


class ResultsPanel(QWidget):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.a = self.report = self.raw_report = self.future = self.checkpoint = None
        self.cache = {}
        self.indices = []
        self._return_cell = None
        self.group = []
        self.record = None
        self.timer = QTimer(self, interval=40)
        self.timer.timeout.connect(self._finish)
        col = lay(self, 0, 8, True)
        self._extra_view = None
        self.views = QTabBar()
        self.views.setDrawBase(False)
        self.views.setUsesScrollButtons(True)
        self.views.setExpanding(False)
        self.tab_keys = list(PRIMARY_VIEWS)
        for key, title in PRIMARY_VIEWS.items():
            self.views.setTabData(self.views.addTab(title), key)
        self.views.setCurrentIndex(self.tab_keys.index("ppm"))
        self.filters = {}
        self.external = button("Внешние эталоны", lambda: self.choose("reference_ids"))
        self.internal = button("Внутренние стандарты", lambda: self.choose("internal_ids"))
        self.extra_title = label("", "heading")
        col.addWidget(self.views)
        self.extras = {}
        self.metric_box = button("Столбцы…", self.choose_columns, symbol="table")
        self.metric_box.setProperty("keepText", True)
        self.views.setAccessibleName("Лист результатов")
        self.status = label("", "teal", True)
        self.unit_box = combo(units.UNITS, getattr(owner, "unit", "ppm"))
        self.unit_box.setMaximumWidth(110)
        self.unit_box.setAccessibleName("Единицы концентрации")
        self.unit_box.activated.connect(lambda: owner.change_unit(self.unit_box.currentData()))
        self.review_bg = button("", self.review_background, symbol="warning")
        self.review_bg.setProperty("keepText", True)
        self.review_bg.hide()
        self.jump = combo({})
        self.jump.setAccessibleName("К изотопу…")
        self.jump.setMinimumContentsLength(12)
        self.jump.activated.connect(self._jump)
        self.jump.hide()
        col.addWidget(row(self.extra_title, self.metric_box, self.unit_box, self.external, self.internal,
                          None, self.jump))
        self.stack = QStackedWidget()
        col.addWidget(self.stack, 1)
        footer = row(self.status, self.review_bg)
        footer.layout().setStretch(0, 1)
        col.addWidget(footer)
        page = QWidget()
        self.stack.addWidget(page)
        box = lay(page, 0, 7, True)
        self.pick = button("Выбрать измерения…", self.pick_spectra)
        self.card = button("Карточка эталона…", self.pick_card)
        self.repeat = QCheckBox("Повторяемость")
        self.qc = row(self.pick, self.card, None, self.repeat)
        box.addWidget(self.qc)
        self.pairs = QCheckBox("Показать расчёт по парам стандартов")
        box.addWidget(self.pairs)
        self.hint = label("", "sub", True)
        box.addWidget(self.hint)
        self.grid = _ResultGrid()
        self.grid.setAlternatingRowColors(True)
        self.grid.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        self.grid.setSortingEnabled(True)
        self.grid.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.grid.horizontalHeader().setResizeContentsPrecision(60)
        self.grid.horizontalHeader().setMinimumSectionSize(46)
        self.grid.verticalHeader().hide()
        self.grid.doubleClicked.connect(self._open)
        box.addWidget(self.grid, 1)
        self.note = label("", "sub", True)
        self.group_button = button("Сводка выделенных…", self.group_selected)
        self.group_button.setToolTip("Выделите повторы одного образца. Точки и профили будут рассчитаны отдельно.")
        self.reset = button("Все образцы", self.all_samples)
        self.copy = button("Копировать лист", lambda: self.export("copy"), "flat", "copy")
        self.csv = button("CSV…", lambda: self.export("csv"))
        self.excel = button("Excel…", lambda: self.export("xlsx"), "primary", "download")
        self.origin = button("OriginPro…", self.export_origin)
        self.exports = row(self.copy, self.csv, self.origin, self.excel)
        box.addWidget(row(self.note, self.group_button, self.reset, None, self.exports))
        self.tools = ResultTools(self)
        self.tools.setup(self.grid.pinned)
        extra = self.tools.menu.menu()
        extra.addSeparator()
        for key, title in EXTRA_VIEWS.items():
            extra.addAction(title, lambda checked=False, k=key: self.set_view(k))
        col.insertWidget(2, self.tools.bar)
        self.repeat.toggled.connect(self.refresh)
        self.pairs.toggled.connect(self.refresh)
        self.views.currentChanged.connect(self._activate)
        self.views.tabBarClicked.connect(self._same_tab)
        self.exports.setEnabled(False)

    def _activate(self, _index):
        self._extra_view = None
        self.refresh()

    def _same_tab(self, index):
        if self._extra_view and index == self.views.currentIndex():
            self._activate(index)

    @property
    def view(self):
        return self._extra_view or self.tab_keys[self.views.currentIndex()]

    def attach_details(self, container):
        self.stack.addWidget(container)
        self.tab_keys.append("measurement")
        self.views.setTabData(self.views.addTab("Выбранное измерение"), "measurement")
        if hasattr(self.owner, "table"):
            self.tools.attach(self.owner.table)

    def set_view(self, key):
        if key not in self.tab_keys and key not in EXTRA_VIEWS:
            return
        old = self.view
        self._extra_view = key if key in EXTRA_VIEWS else None
        with QSignalBlocker(self.views):
            self.views.setCurrentIndex(self.tab_keys.index("details" if self._extra_view else key))
        if old != key and not self.views.signalsBlocked():
            self.refresh()

    def _filters(self, view):
        choices = filter_choices(self.a)
        for field, names, widget, title, visible in (
                ("reference_ids", choices[0], self.external, "Внешние эталоны", view == "ppm"),
                ("internal_ids", choices[1], self.internal, "Внутренние стандарты", view in ("ppm", "normalized"))):
            widget.setVisible(visible)
            widget.setEnabled(bool(names))
            selected = self.filters.get(field)
            caption = language.tr("Все") if names else "—"
            labels = [notation.channels(language.tr(names[k])) for k in (selected or names)]
            if selected:
                caption = labels[0] if len(labels) == 1 else f"{len(labels)} / {len(names)}"
            widget.setText(language.tr(title) + " · " + (caption if len(caption) < 22 else caption[:19] + "…") + " ▾")
            widget.setToolTip("\n".join(labels))

    def choose(self, field):
        a = self.a
        names = filter_choices(a)[int(field == "internal_ids")]
        dlg = Dialog(self, layout_key="results." + field)
        dlg.setWindowTitle(language.tr("Внутренние стандарты" if field == "internal_ids" else "Внешние эталоны"))
        dlg.resize(440, 380)
        layout = lay(dlg, 12, 9, True)
        listing = QListWidget()
        listing.setAlternatingRowColors(True)
        checks = {}
        for k, name in names.items():
            check = checks[k] = QListWidgetItem(notation.channels(language.tr(name)), listing)
            check.setCheckState(Qt.Checked if k in self.filters.get(field, names) else Qt.Unchecked)
        def select(state):
            for check in checks.values():
                check.setCheckState(state)
        def selection():
            return [k for k, check in checks.items() if check.checkState() == Qt.Checked]
        apply = button("Применить", dlg.accept, "primary")
        listing.itemChanged.connect(lambda: apply.setEnabled(bool(selection())))
        layout.addWidget(row(button("Все", lambda: select(Qt.Checked)),
                             button("Снять все", lambda: select(Qt.Unchecked)), None))
        layout.addWidget(listing, 1)
        layout.addWidget(row(None, button("Отмена", dlg.reject), apply))
        if dlg.exec() and a is self.owner.a and selection():
            keys = selection()
            if len(keys) == len(names):
                self.filters.pop(field, None)
            else:
                self.filters[field] = keys
            self.refresh()
        dlg.deleteLater()

    def choose_columns(self):
        view = self.view
        lang = getattr(self.owner, "ui_language", "ru")
        tr = language.tr
        dlg = Dialog(self, layout_key="results.columns." + view)
        dlg.setWindowTitle(tr("Столбцы для каждого изотопа"))
        col = lay(dlg, 15, 9, True)
        col.addWidget(label(tr("Добавить к значению"), "heading"))
        checks = {}
        for key, (code, ru, en) in result_columns.FIELDS[view].items():
            check = checks[key] = QCheckBox(code + "   ·   " + (ru if lang == "ru" else en))
            check.setChecked(key in self.extras.get(view, []))
            col.addWidget(check)
        col.addWidget(label(tr(result_columns.HINT[view]), "sub", True))
        def clear():
            for check in checks.values():
                check.setChecked(False)
        col.addWidget(row(button("Только значения", clear), None, button("Отмена", dlg.reject),
                          button("Применить", dlg.accept, "primary")))
        dlg.setMinimumWidth(420)
        if dlg.exec():
            self.extras[view] = [k for k, check in checks.items() if check.isChecked()]
            self.refresh()
        dlg.deleteLater()

    def show_details(self):
        self.set_view("measurement")

    def _jump(self, n):
        col = self.jump.itemData(n)
        model = self.grid.model()
        if col is None or model is None or not model.rowCount():
            return
        row = self.grid.currentIndex().row()
        idx = model.index(row if row >= 0 else max(0, self.grid.rowAt(0)), col)
        self.grid.setCurrentIndex(idx)
        bar = self.grid.horizontalScrollBar()
        left = self.grid.columnWidth(0)+self.grid.columnWidth(1)
        if left+140 > self.grid.viewport().width():
            left = 0
        bar.setValue(bar.value()+self.grid.columnViewportPosition(col)-left)
        self.grid.setFocus()
        self.jump.setCurrentIndex(0)

    def _channel_start(self):
        headers = self.report["rows"][0]
        return 6 if "Внешний эталон" in headers else 5 if self.view == "normalized" else 4

    def _navigation(self):
        wide = self.view in ("ppm", "net", "normalized")
        self.grid.pin_identifiers(wide)
        self.jump.clear()
        if wide:
            self.jump.addItem(language.tr("К изотопу…"))
            seen = set()
            headers = self.report["rows"][0]
            for col in range(self._channel_start(), len(headers)-1):
                name = headers[col].split(",")[0]
                if name not in seen:
                    seen.add(name)
                    self.jump.addItem(notation.isotope(name), col)
        self.jump.setVisible(self.jump.count() > 1)

    def target(self, index):
        source = self.grid.model().mapToSource(index)
        r, c = source.row(), source.column()
        members = self.report["ids"][r]
        headers = self.report["rows"][0]
        channel = None
        first = self._channel_start()
        if self.view in ("ppm", "net", "normalized") and first <= c < len(headers)-1:
            channel = headers[c].split(",")[0]
        elif "Канал" in headers:
            channel = self.report["rows"][r+1][headers.index("Канал")]
        return (members[0] if len(members) == 1 else None), channel

    def _open(self, index):
        if self._current():
            member, channel = self.target(index)
            if member is not None:
                if hasattr(self.owner, "open_measurement"):
                    record = getattr(getattr(self.owner, "nav", None), "record_cell", None)
                    if record:
                        record(self.capture_cell(index))
                    self.owner.open_measurement(member, channel)
                else:
                    self.owner.select_region(member)
                    self.show_details()

    def capture_cell(self, index):
        """Store a source row, never a sorted proxy index or a Qt object."""
        proxy = self.grid.model()
        member, channel = self.target(index)
        return dict(view=self.view, filters=self.filters.copy(), extras=self.extras.get(self.view, []).copy(), row=proxy.mapToSource(index).row(), column=index.column(),
                    member=member, channel=channel, series=id(self.a.raw),
                    trace=self.a.items[member]["trace"] if member is not None else None,
                    sort=proxy.sortColumn(), descending=proxy.sortOrder() == Qt.DescendingOrder,
                    filter=self.tools.search.text(), field=self.tools.column.currentIndex(),
                    pairs=self.pairs.isChecked(), repeat=self.repeat.isChecked(),
                    group=self.group.copy(), indices=self.indices.copy(), record=self.record)

    def restore_cell(self, state):
        if not state or state["series"] != id(self.owner.a.raw):
            return
        self._return_cell = None
        with QSignalBlocker(self.views), QSignalBlocker(self.pairs), QSignalBlocker(self.repeat), QSignalBlocker(self.metric_box):
            self.extras[state["view"]] = state.get("extras", []).copy()
            self.filters = state.get("filters", {}).copy()
            self.set_view(state["view"])
            self.pairs.setChecked(state["pairs"])
            self.repeat.setChecked(state["repeat"])
            self.group, self.indices, self.record = state["group"].copy(), state["indices"].copy(), state["record"]
        self.refresh()
        self._return_cell = state
        if not self.future:
            self._restore_ready()

    def _restore_ready(self):
        state, self._return_cell = self._return_cell, None
        proxy = self.grid.model()
        if not state or not proxy or state["view"] != self.view or state["series"] != id(self.a.raw):
            return
        with QSignalBlocker(self.tools.search), QSignalBlocker(self.tools.column):
            self.tools.search.setText(state["filter"])
            self.tools.column.setCurrentIndex(state["field"])
        self.tools.filter()
        self.grid.sortByColumn(state["sort"], Qt.DescendingOrder if state["descending"] else Qt.AscendingOrder)
        source = proxy.sourceModel()
        idx = proxy.mapFromSource(source.index(state["row"], state["column"]))
        if (idx.isValid() and state["member"] is not None
                and self.target(idx) == (state["member"], state["channel"])
                and self.a.items[state["member"]]["trace"] == state["trace"]):
            self.grid.setCurrentIndex(idx)
            self.grid.scrollTo(idx, QAbstractItemView.EnsureVisible)
            self.grid.setFocus()
        else:
            self.note.setText(language.tr("Исходная ячейка недоступна после изменений."))

    def group_selected(self):
        if not self._current():
            return
        self.group = list(dict.fromkeys(self.target(idx)[0] for idx in self.grid.selectedIndexes()))
        if not self.group or any(i in self.a.references or self.a.items[i].get("role", "sample") != "sample"
                                 for i in self.group):
            self.group = []
            self.note.setText("Для сводки выберите только включённые образцы.")
            return
        self.set_view("summary")

    def all_samples(self):
        self.group = []
        self.refresh()

    def pick_spectra(self):
        from .spectrum_picker import SpectrumPicker
        a = self.a
        blocked = set(range(len(a.items))) - set(eligible_indices(a))
        dlg = SpectrumPicker(a, blocked, self, control=True)
        if dlg.exec() and a is self.owner.a:
            self.indices = list(dlg.selection)
            self.refresh()
        dlg.deleteLater()

    def pick_card(self):
        from .library_dialog import LibraryDialog
        a = self.a
        try:
            channels = list(dict.fromkeys(c for i in self.indices for c in a.trace(i)["channels"]))
            dlg = LibraryDialog(a.raw, channels or list(self.owner.colors), self, choose=True, initial=self.record)
            dlg.use.setText("Выбрать для проверки")
            if dlg.exec() and a is self.owner.a:
                self.record = dlg.selected_record
                self.refresh()
            dlg.deleteLater()
        except (OSError, ValueError) as exc:
            self.note.setText(str(exc))

    def _clear(self):
        self.timer.stop()
        self._return_cell = None
        if self.future:
            self.future.cancel()
        self.future = self.report = self.raw_report = self.checkpoint = None
        self.exports.setEnabled(False)
        self.group_button.setEnabled(False)
        old = self.grid.model()
        self.jump.hide()
        self.grid.pin_identifiers(False)
        self.grid.setModel(None)
        if old is not None:
            old.deleteLater()
        self.hint.clear()
        self.note.clear()
        self.tools.bar.setEnabled(False)

    def review_background(self):
        from .local_background_dialog import open_background
        open_background(self.owner, from_results=True)

    def refresh(self):
        from .local_background_dialog import affected, background_tip
        a, view = self.owner.a, self.view
        alerts = affected(a, self.owner)
        self.review_bg.setVisible(bool(alerts))
        if alerts:
            self.review_bg.setText(language.tr("Проверить фон") + f" · {len(alerts)}")
            cached = getattr(a, "_rows", None)
            tips = [f"№{i+1}\n" + background_tip(cached[i] if cached is not None else self.owner.rows,
                                                alerts[i], limit=2)
                    for i in list(alerts)[:3]]
            if len(alerts) > 3:
                tips.append("… +" + str(len(alerts)-3) + "  " + language.tr("Откройте измерение для проверки фона."))
            self.review_bg.setToolTip("\n\n".join(tips))
        else:
            self.review_bg.setToolTip("")
        if a is not self.a:
            self._clear()
            self.cache.clear()
            self.filters.clear()
            self.a, self.record, self.indices, self.group = a, None, [], []
        self.status.setText(self.owner.result_label() if a.items else "")
        if a.items and view == "measurement" and hasattr(self.owner, "review"):
            from laicp.review import coverage_text
            detail = self.owner.review.details.get(self.owner.index)
            if detail:
                self.status.setText(self.status.text() + "  ·  " + language.tr(coverage_text(detail)))
        self.stack.setCurrentIndex(int(view == "measurement"))
        self.qc.setVisible(view == "quality")
        self.pairs.setVisible(view == "details")
        self._filters(view)
        self.extra_title.setVisible(bool(self._extra_view))
        self.extra_title.setText(language.tr(VIEWS[view]) if self._extra_view else "")
        self.metric_box.setVisible(view in ("ppm", "net", "normalized"))
        self.unit_box.setVisible(view not in ("net", "normalized"))
        self.group_button.setVisible(view in ("ppm", "net"))
        self.reset.setVisible(view == "summary" and bool(self.group))
        pending = sum(bool(item.get("unmarked")) for item in a.items)
        self.qc.setEnabled(True)
        if pending:
            ready = [item for item in a.items if item.get("included", True)]
            # Blank runs have whole-record diagnostics even before the first integration.
            if view == "measurement":
                wait = a.items[self.owner.index].get("unmarked")
            else:
                wait = not ready or (view not in ("detection", "limits", "details", "blanks")
                                     and all(item.get("role") == "blank" for item in ready))
            if wait:
                self._clear()
                self.qc.setEnabled(False)
                self.status.setText(language.tr("Сначала задайте фон и сигнал."))
                return
            self.status.setText(self.status.text() + "   ·   " + language.tr("Без разметки") + f" · {pending}")
        if not a.items or view == "measurement":
            self._clear()
            self.tools.bind()
            return
        options = {}
        if view in ("ppm", "net", "normalized"):
            if view == "ppm":
                options.update(self.filters)
            elif view == "normalized" and "internal_ids" in self.filters:
                options["internal_ids"] = self.filters["internal_ids"]
            extras = self.extras.get(view, [])
            if extras:
                options["extras"] = extras
            self.metric_box.setText(result_columns.caption(view, extras, getattr(self.owner, "ui_language", "ru")))
        elif view == "quality":
            self.pick.setText(f"Выбрано измерений · {len(self.indices)}" if self.indices else "Выбрать измерения…")
            self.card.setText(self.record["name"][:30] if self.record else "Карточка эталона…")
            if not self.indices or not self.record:
                self._clear()
                self.hint.setText("Выберите отложенные измерения одного материала и независимую проверочную карточку.")
                return
            options = dict(indices=self.indices, record=self.record, repeatability=self.repeat.isChecked())
        elif view == "details":
            options = dict(pairs=self.pairs.isChecked())
        elif view == "summary":
            options = dict(indices=self.group)
        key = (view, json.dumps(options, sort_keys=True))
        if self.future and key == self.key:
            return
        if self.report and key == self.key:
            if self.grid.model():
                self.grid.model().sourceModel().statuses = self._statuses()
                self.grid.viewport().update()
                if self.tools.search.text():
                    self.tools.filter()
            return
        self._clear()
        self.key = key
        if view in self.cache and self.cache[view][0] == key:
            self._show(*self.cache[view][1:])
        else:
            self.note.setText("Расчёт по всей серии…")
            self.future = _WORKER.submit(_compute, a, view, options)
            self.timer.start()

    def _statuses(self):
        from laicp.review import LABELS
        return [LABELS[state] for state in self.owner.review_status()]

    def _finish(self):
        if not self.future or not self.future.done():
            return
        self.timer.stop()
        future, self.future = self.future, None
        if self.a is not self.owner.a:
            self.refresh()
            return
        try:
            report, checkpoint = future.result()
            self.cache[self.view] = self.key, report, checkpoint
            self._show(report, checkpoint)
            if self.view == "ppm" and self.a is self.owner.a:
                self.owner.results_ready(report["calculated"])
                self.refresh()
        except Exception as exc:
            self._clear()
            self.note.setText(str(exc))

    def _show(self, report, checkpoint):
        self.raw_report = report
        unit = getattr(self.owner, "unit", "ppm")
        if unit != "ppm":
            report = dict(report, rows=units.headers_and_rows(report["rows"], unit),
                          note=report["note"].replace("ppm", units.title(unit)))
        self.report, self.checkpoint = report, checkpoint
        hint = language.tr(notation.channels(report["note"]))
        if report.get("coverage") and "Внешний эталон" not in report["rows"][0]:
            details = report["coverage"].values()
            total = sum(len(d["required"]) for d in details)
            done = total - sum(len(d["missing"]) for d in details)
            if total:
                hint = language.tr("Каналов рассчитано") + f"  {done}/{total}   ·   " + hint
        if self.view == "ppm" and "Внешний эталон" in report["rows"][0]:
            count = sum(1 for line in report["rows"][1:] if line[4])
            if not count:
                hint = language.tr("Нет проб с выбранной парой. Проверьте привязки.") + "  " + hint
        self.hint.setText(hint)
        if len(report["rows"]) < 2:
            self.note.setText("На листе нет данных для экспорта.")
            return
        model = ResultProxy(self.grid)
        model.setSourceModel(_Grid(report, self._statuses(), model))
        old = self.grid.model()
        self.grid.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        self.grid.setModel(model)
        if old is not None:
            old.deleteLater()
        self.grid.resizeColumnsToContents()
        key = self.view
        if self.view == "ppm" and "Внешний эталон" in report["rows"][0]:
            key += ".by-pair"
        if key == "details" and self.pairs.isChecked():
            key += ".pairs"
        if key == "quality" and self.repeat.isChecked():
            key += ".repeatability"
        if self.extras.get(key.split(".")[0]):
            key += "." + "-".join(self.extras[self.view])
        widths = [min(self.grid.columnWidth(i) + 10, 480) for i in range(model.columnCount())]
        columns(self.grid, "results." + key, widths, measured=True)
        self.note.setText(f"Строк · {model.rowCount()}")
        self.exports.setEnabled(True)
        self.group_button.setEnabled(True)
        self.tools.bind()
        self._navigation()
        self._restore_ready()

    def _current(self):
        if self.a is not self.owner.a:
            self.refresh()
            self.note.setText("Проект изменился. Дождитесь нового расчёта.")
            return False
        return bool(self.report and self.exports.isEnabled())

    def export_origin(self):
        if self._current():
            from .origin_dialog import open_export
            rows = marked_rows(self.report, self._statuses(), self.owner.result_label(),
                               self.a.settings["name"], self.a.raw.get("demo"))
            open_export(self.owner, list(rows))

    def export(self, kind):
        if not self._current():
            return
        a, report, view = self.a, self.report, self.view
        label = self.owner.result_label()
        statuses = self._statuses()
        if not self.owner.confirm_export():
            return
        if kind != "copy":
            tag = "-" + "-".join(self.extras[view]) if self.extras.get(view) else ""
            dest = folders.last("export") / f"results-{view}{tag}.{kind}"
            name, _ = QFileDialog.getSaveFileName(self, "Сохранить лист", str(dest),
                                                  f"{kind.upper()} (*.{kind})")
            if not name:
                return
        if (a is not self.owner.a or report is not self.report or label != self.owner.result_label()
                or statuses != self._statuses()):
            self.refresh()
            self.note.setText("Проект изменился. Повторите экспорт.")
            return
        try:
            rows = marked_rows(report, statuses, label, a.settings["name"], a.raw.get("demo"))
            if kind == "copy":
                copy_rows(rows)
                self.note.setText("Лист скопирован.")
            else:
                from .window import save_file
                path = Path(name)
                if path.suffix.casefold() != "." + kind:
                    path = Path(name + "." + kind)
                    if path.exists():
                        raise ValueError("Файл уже существует. Выберите полное имя с расширением.")
                title = VIEWS[view].replace("ppm", units.title(getattr(self.owner, "unit", "ppm"))).replace("/", "-")
                data = xlsx({title: rows}) if kind == "xlsx" else csv_bytes(rows)
                save_file(path, data)
                folders.remember("export", path)
                self.note.setText("Сохранено · " + str(path))
        except (ValueError, OSError) as exc:
            self.note.setText(str(exc))
