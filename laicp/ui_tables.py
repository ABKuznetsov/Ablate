"""Common table search, clipboard and export behavior."""
from .export import csv_bytes


ACTIONS = {
    "copy": ("Копировать", "Copy"),
    "export": ("CSV…", "CSV…"),
    "close": ("Закрыть", "Close"),
}


def matching_rows(rows, query):
    term = query.strip().casefold()
    return [i for i, row in enumerate(rows) if not term or term in "  ".join(map(str, row)).casefold()]


def output(rows, indices, *, copy=False):
    data = [rows[0], *(rows[i+1] for i in indices)]
    if copy:
        return "\n".join("\t".join("" if value is None else str(value) for value in row) for row in data)
    return csv_bytes(data)

