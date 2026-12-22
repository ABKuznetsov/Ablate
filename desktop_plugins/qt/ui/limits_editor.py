"""Editable method limits. The editor owns a draft, never the active revision."""
from decimal import Decimal

from PySide6.QtCore import Qt, QSignalBlocker, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QAbstractItemView, QApplication, QTableWidgetItem, QWidget

from laicp import limits as method, units
from .controls import button, label, lay, number, row, table
from laicp.notation import isotope
from .notation_qt import NotationDelegate


_HINT = "Оставьте неизвестные пределы пустыми. Для каждого заполненного канала укажите источник."


class LimitsEditor(QWidget):
    changed = Signal()

    def __init__(self, a, unit="ppm", parent=None):
        super().__init__(parent)
        self.a = a
        self._scale = Decimal(str(units.FACTORS[unit]))
        body = lay(self, vertical=True)
        body.addWidget(label(
            "LOD — предел обнаружения, LOQ — предел количественного определения. "
            "Порог выдачи задаётся отдельно. 3 SD фона служат только для диагностики.", wrap=True))
        headers = units.headers_and_rows([["Канал", *method.COLUMNS]], unit)[0]
        self.grid = table(headers, "method-limits", (90, 110, 110, 160, 190), (4,))
        self.grid.setItemDelegateForColumn(0, NotationDelegate(self.grid, isotope))
        self.grid.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.grid.itemChanged.connect(lambda _: self.changed.emit())
        body.addWidget(self.grid, 1)
        self.hint = label(_HINT, "muted", wrap=True)
        self.changed.connect(lambda: self.hint.setText(_HINT))
        body.addWidget(self.hint)
        body.addWidget(row(
            button("Вставить", self._paste,
                   hint="Вставить ячейки из таблицы. Одно значение заполнит выделенные ячейки."),
            button("Очистить выделенное", self._clear), None))
        for key, action in ((QKeySequence.StandardKey.Paste, self._paste),
                            (QKeySequence.StandardKey.Delete, self._clear)):
            shortcut = QShortcut(key, self.grid, action)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self.set_limits(a.settings.get("limits", {}))

    def set_limits(self, limits):
        method.validate(limits)
        self.hint.setText(_HINT)
        self._channels = method.channels(self.a, limits)
        self._original = {}
        with QSignalBlocker(self.grid):
            self.grid.clearContents()
            self.grid.setRowCount(len(self._channels))
            for r, channel in enumerate(self._channels):
                rule = limits.get(channel, {})
                name = QTableWidgetItem(channel)
                name.setToolTip(isotope(channel))
                name.setFlags(name.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.grid.setItem(r, 0, name)
                for col, field in enumerate(method.FIELDS, 1):
                    value = rule.get(field)
                    text = "" if value is None else format((Decimal(str(value)) * self._scale).normalize(), "f")
                    cell = QTableWidgetItem(text)
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self.grid.setItem(r, col, cell)
                    self._original[r, col] = text, value
                self.grid.setItem(r, 4, QTableWidgetItem(rule.get("source", "")))
            if self._channels:
                self.grid.setCurrentCell(0, 1)

    def limits(self):
        limits = {}
        for r, channel in enumerate(self._channels):
            rule = {}
            for col, field in enumerate(method.FIELDS, 1):
                cell = self.grid.item(r, col)
                text = cell.text().strip()
                if not text:
                    continue
                original, value = self._original[r, col]
                if text != original:
                    try:
                        # Decimal scaling keeps an entry exactly on LOD or LOQ
                        # at that boundary, even for weight percent.
                        value = float(Decimal(str(number(cell))) / self._scale)
                    except ValueError as exc:
                        raise ValueError(f"{channel} · {exc}") from exc
                rule[field] = value
            source = self.grid.item(r, 4).text()
            if source.strip() or rule:
                limits[channel] = dict(rule, source=source)
        method.validate(limits)
        return limits

    def _apply(self, changes):
        modified = False
        with QSignalBlocker(self.grid):
            for cell, text in changes:
                if cell.column() and cell.text() != text:
                    cell.setText(text)
                    modified = True
        if modified:
            self.changed.emit()

    def _clear(self):
        self._apply((cell, "") for cell in self.grid.selectedItems())

    def _paste(self):
        data = QApplication.clipboard().text().rstrip("\r\n")
        if not data:
            return
        if "\t" not in data and "\n" not in data:
            self._apply((cell, data) for cell in self.grid.selectedItems())
            return
        values = [line.split("\t") for line in data.splitlines()]
        start = self.grid.currentRow()
        col = max(1, self.grid.currentColumn())
        if start < 0 or start + len(values) > len(self._channels) or any(
                col + len(line) > self.grid.columnCount() for line in values):
            self.hint.setText("Выберите начальную ячейку. Вставляемый диапазон выходит за границы таблицы.")
            return
        self._apply((self.grid.item(r, j), text) for r, line in enumerate(values, start)
                    for j, text in enumerate(line, col))
