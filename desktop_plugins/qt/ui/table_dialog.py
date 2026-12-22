"""Read-only browser for completed Iolite tables attached to a project."""

import csv
import io
import re
import unicodedata
from html import escape

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QLineEdit, QTabBar,
    QTableWidget, QTableWidgetItem,
)

from laicp import notation
from .dialogs import Dialog
from .columns import columns as configure_columns
from .controls import button, frame, label, lay, row


_METADATA = {"id", "source file", "datetime", "date", "time", "duration(s)", "comments", "extrametadata"}
_IOLITE_MASS = re.compile(r"([A-Z][a-z]?)_(ppm|ppb)_m([0-9]{1,3})(?=_|$)", re.I)


def _parameter(text):
    """Only the parameter field denotes a chemical label, never a material or source."""
    typed = notation.isotope(text)
    if typed != text:
        return typed
    if text.endswith(("+", "-")):
        return notation.species(text)
    if re.fullmatch(r"(?:[A-Z][a-z]?[0-9]{0,2}){2,}", text):
        return notation.formula(text)
    return text


def _heading(text):
    """Preserve Iolite result suffixes (including Int2SE) and original export keys."""
    match = _IOLITE_MASS.match(text)
    if match:
        key = match[1].capitalize() + match[3]
        if notation.isotope(key) != key:
            return notation.isotope(key) + "_" + match[2] + text[match.end():]
    key, sep, suffix = text.partition("_")
    return _parameter(key) + sep + suffix


def _text(value):
    if value is None:
        return ""
    if isinstance(value, float):
        return str(value).removesuffix(".0").replace(".", ",")
    return str(value)


def _key(text):
    return "".join(ch for ch in unicodedata.normalize("NFKC", text).casefold() if ch.isalnum())


def _columns(headers, query):
    if not query:
        return set(range(len(headers)))
    key = _key(query)
    exact, partial = set(), set()
    for i, header in enumerate(headers):
        display = _heading(header)
        prefix = notation.plain(display.partition("_")[0])
        match = re.fullmatch(r"([a-z]{1,2})([0-9]{1,3})", prefix, re.I)
        if match:
            element, mass = match[1].casefold(), match[2]
            if key in (element, element + mass, mass + element):
                exact.add(i)
        if (key and (key in _key(header) or key in _key(display))) or query in header.casefold():
            partial.add(i)
    # "Se" should find selenium before the common Int2SE suffix.
    return exact or partial


def _search(name):
    edit = QLineEdit()
    edit.setAccessibleName(name)
    edit.setClearButtonEnabled(True)
    return edit


class TablesDialog(Dialog):
    def __init__(self, tables, export_callback, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Таблицы Iolite")
        self.setMinimumSize(720, 420)
        screen = self.screen().availableGeometry()
        self.resize(min(1160, screen.width() - 50), min(740, screen.height() - 75))
        self.setSizeGripEnabled(True)
        self.tables = tables
        self.names = list(tables)
        self.standards = False
        self.export_button = button("Все листы в Excel…", export_callback, "primary", "download",
                                    "Сохранить полную книгу XLSX без фильтров")
        self.export_button.setEnabled(bool(tables))
        layout = lay(self, 15, 10, True)
        layout.addWidget(row(label("Результаты Iolite", "sampleTitle"),
                             label("Из сохранённого проекта", "sub"), None, self.export_button))
        self.sheets = QTabBar()
        self.sheets.setAccessibleName("Листы результатов")
        self.sheets.setExpanding(False)
        self.sheets.setDrawBase(False)
        self.sheets.setUsesScrollButtons(True)
        for name in self.names:
            self.sheets.addTab(name.replace("&", "&&"))
        layout.addWidget(self.sheets)

        self.row_label = label()
        self.column_label = label()
        self.row_search = _search("Название строки")
        self.column_search = _search("Заголовок столбца")
        self.reset = button("Сбросить", self.clear_filters, "flat", "reset")
        layout.addWidget(row(self.row_label, self.row_search, self.column_label, self.column_search,
                             self.reset, spacing=9))
        panel = frame()
        content = lay(panel, 1, 0, True)
        self.grid = QTableWidget()
        self.grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.grid.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.grid.setAlternatingRowColors(True)
        self.grid.setShowGrid(False)
        self.grid.setWordWrap(False)
        self.grid.setStyleSheet("QTableWidget::item { padding: 0 4px }")
        self.grid.verticalHeader().setDefaultSectionSize(27)
        self.grid.verticalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.grid.verticalHeader().setMaximumWidth(185)
        self.grid.horizontalHeader().setResizeContentsPrecision(60)
        content.addWidget(self.grid)
        self.empty = label("В проекте нет готовых таблиц.", "sub")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content.addWidget(self.empty)
        layout.addWidget(panel, 1)

        self.count = label("", "sub")
        self.headers_check = QCheckBox("С заголовками")
        self.headers_check.setToolTip("При копировании добавить названия строк и столбцов")
        self.copy_button = button("Копировать", self.copy_selection, "", "copy",
                                  "Копировать выделенные ячейки (Ctrl+C)")
        self.copy_button.setEnabled(False)
        layout.addWidget(row(self.count, None, self.headers_check, self.copy_button,
                             button("Закрыть", self.reject)))
        self.copy_shortcut = QShortcut(QKeySequence.StandardKey.Copy, self.grid)
        self.copy_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self.copy_shortcut.activated.connect(self.copy_selection)
        self.grid.itemSelectionChanged.connect(
            lambda: self.copy_button.setEnabled(self.grid.selectionModel().hasSelection()))
        self.sheets.currentChanged.connect(self._load_sheet)
        self.row_search.textChanged.connect(self._filter)
        self.column_search.textChanged.connect(self._filter)
        self._load_sheet(self.sheets.currentIndex())

    def _load_sheet(self, index):
        if index < 0:
            self.grid.hide()
            self.row_search.setEnabled(False)
            self.column_search.setEnabled(False)
            self.reset.setEnabled(False)
            return
        source = self.tables[self.names[index]]
        columns = source[0]
        lower = [s.casefold() for s in columns]
        standards = "стандарт" in lower and "параметр" in lower
        if standards != self.standards:
            self._clear_search()
        self.standards = standards
        self.row_label.setText("Стандарт" if standards else "Образец")
        self.row_search.setPlaceholderText("Например, NIST610" if standards else "Название или ID")
        self.column_label.setText("Параметр" if standards else "Канал")
        self.column_search.setPlaceholderText("Например, Ag" if standards else "Fe57, 77Se или LOD")
        # Show measurements first. The pinned row header keeps the sample name
        # visible while scrolling across the original 100+ analytical columns.
        self.order = sorted(range(len(columns)), key=lambda j: lower[j] in _METADATA)
        self.headers = [columns[j] for j in self.order]
        self.rows = source[1:]
        self.identity = lower.index("source file") if "source file" in lower else 0
        if standards:
            self.identity = lower.index("стандарт")
            self.parameter = lower.index("параметр")
        self.identity_name = columns[self.identity]
        self.lookup = [j for j, s in enumerate(lower) if s in {"source file", "id", "comments"}] or [0]
        self.grid.setUpdatesEnabled(False)
        try:
            self.grid.clear()
            self.grid.setColumnCount(len(columns))
            self.grid.setHorizontalHeaderLabels([_heading(h) for h in self.headers])
            for c, name in enumerate(self.headers):
                if self.grid.horizontalHeaderItem(c).text() != name:
                    self.grid.horizontalHeaderItem(c).setToolTip(name)
            self.grid.setRowCount(len(self.rows))
            for r, values in enumerate(self.rows):
                title = str(r + 1) if standards else _text(values[self.identity]) or str(r + 1)
                self.grid.setVerticalHeaderItem(r, QTableWidgetItem(title))
                for c, j in enumerate(self.order):
                    value = values[j]
                    text = _text(value)
                    if standards and j == self.parameter:
                        text = _parameter(text)
                    item = QTableWidgetItem(text)
                    if isinstance(value, (int, float)):
                        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    if len(text) > 24:
                        item.setToolTip("<qt>" + escape(text) + "</qt>")
                    self.grid.setItem(r, c, item)
            for c in range(len(columns)):
                self.grid.setColumnHidden(c, False)
            self.grid.resizeColumnsToContents()
            widths = [min(340, max(76, self.grid.columnWidth(i))) for i in range(len(columns))]
            configure_columns(self.grid, f"imported.{index}", widths, (), measured=True)
            self._filter()
        finally:
            self.grid.setUpdatesEnabled(True)

    def _clear_search(self):
        for edit in (self.row_search, self.column_search):
            with QSignalBlocker(edit):
                edit.clear()

    def clear_filters(self):
        self._clear_search()
        self._filter()

    def _filter(self):
        self.grid.clearSelection()
        name = self.row_search.text().strip().casefold()
        standard = _key(name) if self.standards else ""
        query = self.column_search.text().strip().casefold()
        parameter = _key(notation.plain(self.column_search.text().strip())) if self.standards else ""
        visible = _columns(self.headers, "" if self.standards else query)
        for c in range(len(self.headers)):
            self.grid.setColumnHidden(c, c not in visible)
        matches = 0
        for r, values in enumerate(self.rows):
            if self.standards:
                raw = _text(values[self.parameter])
                match = (query in raw.casefold() or (bool(parameter) and
                         (parameter in _key(raw) or parameter in _key(_parameter(raw)))))
                show = standard in _key(_text(values[self.identity])) and match
            else:
                show = not name or any(name in _text(values[j]).casefold() for j in self.lookup)
            self.grid.setRowHidden(r, not show)
            matches += show
        self.count.setText(f"Строк {matches} из {len(self.rows)}   ·   Столбцов {len(visible)} из {len(self.headers)}")
        self.reset.setEnabled(bool(name or query))
        found = bool(matches and visible)
        self.grid.setVisible(found)
        self.empty.setVisible(not found)
        self.empty.setText("Совпадений нет. Измените запрос или сбросьте фильтры.")
        self.grid.horizontalScrollBar().setValue(0)
        self.grid.verticalScrollBar().setValue(0)

    def copy_selection(self):
        cells = {(i.row(), i.column()) for i in self.grid.selectedIndexes()
                 if not self.grid.isRowHidden(i.row()) and not self.grid.isColumnHidden(i.column())}
        if not cells:
            return
        lines, columns = (sorted({coord[k] for coord in cells}) for k in (0, 1))
        out = io.StringIO(newline="")
        writer = csv.writer(out, delimiter="\t", lineterminator="\n")

        def safe(value):
            text = _text(value)
            if isinstance(value, str) and re.match(r"^\s*[=+@-].+", text):
                return "'" + text
            return text

        headings = self.headers_check.isChecked()
        add_name = headings and self.identity not in (self.order[c] for c in columns)
        if headings:
            writer.writerow(([safe(self.identity_name)] if add_name else [])
                            + [safe(self.headers[c]) for c in columns])
        for r in lines:
            values = self.rows[r]
            writer.writerow(([safe(values[self.identity])] if add_name else []) +
                            [safe(values[self.order[c]]) if (r, c) in cells else "" for c in columns])
        QApplication.clipboard().setText(out.getvalue().removesuffix("\n"))
