"""Result table navigation, numeric ordering, and safe copying of visible cells."""
import csv
import io
import json
import re
from math import isfinite

from PySide6.QtCore import QSortFilterProxyModel, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QAbstractItemView, QApplication, QComboBox, QLineEdit, QMenu

from laicp import help_model, language, notation, result_help_cells
from .controls import button, row
from laicp.export import csv_bytes


def _needle(text):
    text = text.strip()
    m = re.fullmatch(r"(<=|>=|=|<|>)\s*([+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?)", text)
    if m:
        op, target = m[1], float(m[2].replace(",", "."))
        return lambda x: type(x) in (float, int) and {"<": x < target, ">": x > target,
                               "<=": x <= target, ">=": x >= target, "=": x == target}[op]
    keys = {text.casefold(), notation.isotope(notation.plain(text)).casefold()}
    if m := re.fullmatch(r"([0-9]{1,3})([a-z]{1,2})", text.casefold()):
        keys.add(notation.isotope(m[2].capitalize()+m[1]).casefold())
    if m := re.fullmatch(r"([a-z]{1,2})([0-9]{1,3})", text.casefold()):
        keys.add(notation.isotope(m[1].capitalize()+m[2]).casefold())
    return lambda x: x is not None and any(k in str(x).casefold() for k in keys)


def _key(value):
    return (0, value) if type(value) in (float, int) else (1, str(value).casefold())


class ResultProxy(QSortFilterProxyModel):
    test = None
    col = -1

    @property
    def headers(self):
        return self.sourceModel().headers

    def search(self, text, col):
        self.beginFilterChange()
        self.test, self.col = _needle(text) if text.strip() else None, col
        self.endFilterChange(self.Direction.Rows)

    def filterAcceptsRow(self, r, parent):
        if not self.test:
            return True
        source = self.sourceModel()
        for c in range(source.columnCount()) if self.col < 0 else (self.col,):
            idx = source.index(r, c)
            if self.test(idx.data(Qt.UserRole)) or self.test(idx.data(Qt.DisplayRole)):
                return True
        return False

    def lessThan(self, left, right):
        x, y = left.data(Qt.UserRole), right.data(Qt.UserRole)
        if x is None or y is None:
            return (y is None and x is not None if self.sortOrder() == Qt.AscendingOrder
                    else x is None and y is not None)
        return _key(x) < _key(y)


def _single_value(grid, r, c):
    item = grid.item(r, c)
    if item is None:
        return None
    if c == 0:
        return item.text()
    numeric = item.data(Qt.UserRole)
    if type(numeric) in (float, int):
        return numeric
    try:
        v = float(item.toolTip())
        if isfinite(v):
            return v
    except ValueError:
        pass
    return None


def selection(grid):
    """Preserve the visual order, gaps between selected cells, and original precision."""
    selection = {(idx.row(), idx.column()) for idx in grid.selectedIndexes()
                 if not grid.isRowHidden(idx.row()) and not grid.isColumnHidden(idx.column())}
    if not selection:
        return []
    model = grid.model()
    rows = sorted({r for r, _ in selection}, key=grid.verticalHeader().visualIndex)
    cols = sorted({c for _, c in selection}, key=grid.horizontalHeader().visualIndex)
    result = [[model.headerData(c, Qt.Horizontal, Qt.DisplayRole) for c in cols]]
    for r in rows:
        values = []
        for c in cols:
            if (r, c) not in selection:
                values.append(None)
                continue
            idx = model.index(r, c)
            value = idx.data(Qt.UserRole) if isinstance(model, ResultProxy) else _single_value(grid, r, c)
            values.append(value if type(value) in (float, int) else idx.data(Qt.DisplayRole))
        result.append(values)
    return result


def copy_rows(rows):
    stream = io.StringIO(newline="")
    safe = csv_bytes(rows).decode("utf-8-sig")
    csv.writer(stream, delimiter="\t").writerows(csv.reader(io.StringIO(safe), delimiter=";"))
    QApplication.clipboard().setText(stream.getvalue())


class ResultTools:
    def __init__(self, panel):
        self.panel = panel
        self.owner = panel.owner
        self.search = QLineEdit(placeholderText="Фильтр · текст или > 10")
        self.search.setClearButtonEnabled(True)
        self.search.setToolTip("Выберите столбец. Можно ввести > 10, <= 0,5 или Sr88.")
        self.column = QComboBox()
        self.column.setMinimumContentsLength(11)
        self.column.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.column.setMaximumWidth(185)
        self.copy = button("Выделение", self.copy_selected, "flat", "copy", "Копировать выделение · Ctrl+C")
        self.inspector = button(help_model.label(self.owner.contract.ui["help"]["calculation"], self.owner.ui_language),
                                self.explain)
        self.analysis = button("Аналит по серии…", lambda: self.open("channel"))
        self.menu = button("Ещё", lambda: None)
        extra = QMenu(self.menu)
        extra.addAction("Матрица качества…", lambda: self.open("matrix"))
        extra.addAction("История обработки…", lambda: self.open("history"))
        self.menu.setMenu(extra)
        self.bar = row(self.column, self.search, self.copy, self.inspector, self.analysis, self.menu)
        self.bar.layout().setStretch(1, 1)
        self.search.textChanged.connect(self.filter)
        self.column.currentIndexChanged.connect(self.filter)
        self.single = None
        self.single_sort = -1
        self.single_asc = True
        self.mode = ""
        self.setup(panel.grid)
        self.refresh = QTimer(panel, interval=0, singleShot=True)
        self.refresh.timeout.connect(self._filter_pending)

    def setup(self, grid):
        grid._help_cell = lambda index: self.calculation_cell(grid, index)
        grid.setProperty("helpTopic", "results")
        grid.setSelectionBehavior(QAbstractItemView.SelectItems)
        grid.setSelectionMode(QAbstractItemView.ExtendedSelection)
        key = QShortcut(QKeySequence.Copy, grid, self.copy_selected)
        key.setContext(Qt.WidgetShortcut)
        grid.setContextMenuPolicy(Qt.CustomContextMenu)
        grid.customContextMenuRequested.connect(lambda pos: self.context(grid, pos))

    def attach(self, grid):
        self.single = grid
        self.setup(grid)
        grid.horizontalHeader().setSectionsClickable(True)
        grid.horizontalHeader().sectionClicked.connect(self.sort_single)
        grid.model().dataChanged.connect(self._schedule_filter)
        grid.cellDoubleClicked.connect(lambda r, c: self.explain(grid, grid.model().index(r, c)))

    def _schedule_filter(self):
        # Workbench refreshes and reopening Results both call bind() after filling the grid.
        if (not getattr(self.owner, "refreshing", False) and self.single.isVisible()
                and not self.refresh.isActive() and self.measurement):
            self.refresh.start()

    def _filter_pending(self):
        if self.single.isVisible() and self.measurement:
            self.filter()

    @property
    def measurement(self):
        return self.panel.view == "measurement"

    def context(self, grid, pos):
        idx = grid.indexAt(pos)
        if not idx.isValid():
            return
        if not grid.selectionModel().isSelected(idx):
            grid.setCurrentIndex(idx)
        else:
            grid.selectionModel().setCurrentIndex(idx, grid.selectionModel().NoUpdate)
        menu = QMenu(grid)
        spec = self.owner.contract.ui["help"]["calculation"]
        menu.addAction(help_model.label(spec, self.owner.ui_language), lambda: self.explain(grid, idx))
        menu.addAction(language.tr("Аналит по серии…"), lambda: self.open("channel"))
        menu.addAction(language.tr("Копировать выделение · Ctrl+C"), self.copy_selected)
        menu.exec(grid.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def bind(self):
        grid = self.single if self.measurement else self.panel.grid
        model = grid.model() if grid is not None else None
        valid = bool(model and self.panel.a and self.panel.a.items)
        self.bar.setEnabled(valid)
        if not valid:
            return
        cols = [model.headerData(c, Qt.Horizontal, Qt.DisplayRole) for c in range(model.columnCount())]
        with QSignalBlocker(self.column), QSignalBlocker(self.search):
            selected = self.column.currentIndex()
            if self.mode != self.panel.view:
                self.mode, selected = self.panel.view, 0
                self.search.clear()
            self.column.clear()
            self.column.addItems([language.tr("Все столбцы"), *cols])
            self.column.setCurrentIndex(max(0, min(len(cols), selected)))
        self.filter()

    def sort_single(self, column):
        self.single_asc = column != self.single_sort or not self.single_asc
        self.single_sort = column
        header = self.single.horizontalHeader()
        header.setSortIndicatorShown(True)
        header.setSortIndicator(column, Qt.AscendingOrder if self.single_asc else Qt.DescendingOrder)
        self.filter()

    def filter(self):
        self.refresh.stop()
        text = self.search.text()
        column = self.column.currentIndex()-1
        if self.measurement:
            grid = self.single
            if grid is None:
                return
            test = _needle(text) if text else None
            cols = range(grid.columnCount()) if column < 0 else [column]
            order = list(range(grid.rowCount()))
            if self.single_sort >= 0:
                header = grid.verticalHeader()
                values = {r: _single_value(grid, r, self.single_sort) for r in order}
                ordered = sorted((r for r in order if values[r] is not None), key=lambda r: _key(values[r]),
                                 reverse=not self.single_asc)
                for pos, r in enumerate(ordered + [r for r in order if values[r] is None]):
                    header.moveSection(header.visualIndex(r), pos)
            for r in order:
                grid.setRowHidden(r, bool(test and not any(
                    test(_single_value(grid, r, c)) or test(grid.model().index(r, c).data()) for c in cols)))
        else:
            model = self.panel.grid.model()
            if isinstance(model, ResultProxy):
                model.search(text, column)
                self.panel.note.setText(language.tr("Строк") + f" · {model.rowCount()} / {model.sourceModel().rowCount()}")

    def copy_selected(self):
        grid = self.single if self.measurement else self.panel.grid
        a = self.owner.a
        if grid is None or not self.measurement and not self.panel._current():
            return
        rows = selection(grid)
        if not rows:
            self.search.setFocus()
            return
        if self.owner.confirm_export() and a is self.owner.a:
            copy_rows(rows)

    def calculation_cell(self, grid, index):
        if not index.isValid():
            return dict(topic="results", target=None)
        if grid is self.single:
            item = grid.item(index.row(), 0)
            if item is not None:
                return result_help_cells.measurement(self.owner.a, self.owner.index, item.data(Qt.UserRole),
                                                     index.column(), self.owner.unit)
        elif self.panel.a is self.owner.a and self.panel.report:
            source = grid.model().mapToSource(index)
            return result_help_cells.series(self.owner.a, self.panel.raw_report, source.row(), source.column(),
                                            json.loads(self.panel.key[1]), self.owner.unit)
        return dict(topic="results", target=None)

    def explain(self, grid=None, index=None):
        if grid is None:
            grid = self.single if self.measurement else self.panel.grid
        if index is None:
            index = grid.currentIndex()
        self.owner.context_help.explain(self.calculation_cell(grid, index), self.panel.window(), anchor=grid)

    def open(self, mode):
        from .inspection_ui import open_inspection
        owner = self.owner
        if not owner.a.items or not self.measurement and not self.panel._current():
            return
        index, channel = owner.index, owner.channel
        if not self.measurement:
            current = self.panel.grid.currentIndex()
            if current.isValid():
                index, channel = self.panel.target(current)
                if index is None and mode == "calculation":
                    self.panel.note.setText(language.tr("Для расчёта выберите одно измерение."))
                    return
            elif mode == "calculation":
                self.panel.note.setText(language.tr("Выберите ячейку результата."))
                return
        open_inspection(owner, mode, index=index, channel=channel)
