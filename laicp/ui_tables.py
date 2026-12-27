"""Common table search, clipboard and export behavior."""
import operator
import re

from . import notation
from .export import csv_bytes


ACTIONS = {
    "copy": ("Копировать", "Copy"),
    "export": ("CSV…", "CSV…"),
    "close": ("Закрыть", "Close"),
}


_NUMBER = re.compile(r"(<=|>=|=|<|>)\s*([+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?)")
_COMPARE = {"<": operator.lt, ">": operator.gt, "<=": operator.le, ">=": operator.ge, "=": operator.eq}


def cell_filter(text):
    text = text.strip()
    if m := _NUMBER.fullmatch(text):
        compare, target = _COMPARE[m[1]], float(m[2].replace(",", "."))
        return lambda x: type(x) in (float, int) and compare(x, target)
    keys = {text.casefold(), notation.isotope(notation.plain(text)).casefold()}
    if m := re.fullmatch(r"([0-9]{1,3})([a-z]{1,2})", text.casefold()):
        keys.add(notation.isotope(m[2].capitalize()+m[1]).casefold())
    if m := re.fullmatch(r"([a-z]{1,2})([0-9]{1,3})", text.casefold()):
        keys.add(notation.isotope(m[1].capitalize()+m[2]).casefold())
    def matches(value):
        text = str(value).casefold()
        return value is not None and any(k in text for k in keys)
    return matches


def matching_rows(rows, query, *, table=None):
    if not query.strip():
        return list(range(len(rows)))
    test = cell_filter(query)
    if _NUMBER.fullmatch(query.strip()):
        return [i for i, row in enumerate(rows) if any(map(test, table[i+1] if table else row))]
    return [i for i, row in enumerate(rows) if test("  ".join(map(str, row)))]


def output(rows, indices, *, copy=False):
    data = [rows[0], *(rows[i+1] for i in indices)]
    if copy:
        return "\n".join("\t".join("" if value is None else str(value) for value in row) for row in data)
    return csv_bytes(data)

