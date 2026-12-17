"""Mass fractions are stored as ppm. Units are a reversible display choice."""
from math import isfinite
from numbers import Real
import re

UNITS = {"ppm": "ppm", "ppb": "ppb", "wt": "мас. %", "gt": "г/т"}
FACTORS = {"ppm": 1, "ppb": 1000, "wt": .0001, "gt": 1}


def title(unit):
    return UNITS[unit]


def convert(value, unit):
    if value is None or FACTORS[unit] == 1:
        return value
    result = value * FACTORS[unit]
    if not isfinite(result):
        raise ValueError("Концентрация вне численного диапазона.")
    return result


def from_display(value, unit):
    return None if value is None else value / FACTORS[unit]


def iter_converted(rows, unit):
    rows = iter(rows)
    header = next(rows, None)
    if header is None:
        return
    header = list(header)
    fields = []
    if unit != "ppm":
        for i, key in enumerate(header):
            if (isinstance(key, str) and re.search(r"(?:^| )ppm$", key)
                    and key not in ("Пар для ppm", "Источник ppm", "Все ВС в ppm")):
                fields.append(i)
                header[i] = key[:-3] + title(unit)
    yield header
    for values in rows:
        row = list(values)
        for i in fields:
            if i < len(row) and isinstance(row[i], Real) and not isinstance(row[i], bool):
                row[i] = convert(row[i], unit)
        yield row


def headers_and_rows(rows, unit):
    return list(iter_converted(rows, unit))
