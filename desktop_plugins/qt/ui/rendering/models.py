"""Qt table models for indexed data owned by a host application."""
from collections.abc import Callable, Mapping, Sequence

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt


class RowTableModel(QAbstractTableModel):
    """A read-only view over a sequence, including virtual or paged sequences.

    The model holds the sequence by reference. A role renderer receives one row
    and the requested column. Unhandled roles never touch the sequence. Replace
    the sequence when its shape/order changes and invalidate only affected cells
    for in-place value changes. As with all Qt view models, update on the GUI thread.
    """

    def __init__(self, headers: Sequence[str], display: Callable, *, rows: Sequence = (),
                 roles: Mapping[int, Callable] | None = None, parent=None):
        super().__init__(parent)
        self._headers = tuple(headers)
        self._render = dict(roles or {})
        self._render[Qt.DisplayRole] = display
        self._rows = rows

    @property
    def rows(self):
        return self._rows

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._headers)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole or section < 0:
            return None
        if orientation == Qt.Horizontal:
            return self._headers[section] if section < len(self._headers) else None
        return section + 1 if section < len(self._rows) else None

    def data(self, index, role=Qt.DisplayRole):
        renderer = self._render.get(role)
        if renderer is None or not index.isValid():
            return None
        row, column = index.row(), index.column()
        if row >= len(self._rows) or column >= len(self._headers):
            return None
        return renderer(self._rows[row], column)

    def set_rows(self, rows: Sequence):
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()

    def invalidate(self, first: int, last: int, first_column=0, last_column=None, roles=()):
        """Emit one notification for an inclusive rectangle without clearing selection."""
        if last_column is None:
            last_column = len(self._headers) - 1
        if not (0 <= first <= last < len(self._rows) and
                0 <= first_column <= last_column < len(self._headers)):
            raise IndexError("Cell range outside the model")
        self.dataChanged.emit(self.index(first, first_column), self.index(last, last_column), list(roles))
