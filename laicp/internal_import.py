"""Import sample IS concentrations. Oxide columns require explicit channel choices."""
import csv
import io
from dataclasses import dataclass
import re

from . import notation, units
from .reader import _decode
from .series import positive
from .standard_import import formula_label, normalize_key
from .standard_xlsx import standard_sheets


# CIAAW 2024, abridged atomic weights, https://ciaaw.org/abridged-atomic-weights.htm
_MASS = dict(O=15.999, Mg=24.305, Cr=51.996, Fe=55.845, Si=28.085, Al=26.982, Ca=40.078, Ti=47.867)
_OXIDES = {"MgO": ("Mg", 1, 1), "Cr2O3": ("Cr", 2, 3), "FeO": ("Fe", 1, 1),
           "SiO2": ("Si", 1, 2), "Al2O3": ("Al", 2, 3), "CaO": ("Ca", 1, 1), "TiO2": ("Ti", 1, 2)}
LIMIT = 8 * 1024**2


@dataclass(frozen=True)
class Entry:
    index: int
    channel: str
    ppm: float
    value: float
    oxide: str


def fraction(formula):
    element, n, oxygen = _OXIDES[notation.plain(formula)]
    mass = n * _MASS[element]
    return mass / (mass + oxygen * _MASS["O"])


def sheets(payload):
    if len(payload) > LIMIT:
        raise ValueError("Размер таблицы ВС не должен превышать 8 МБ.")
    if payload.startswith(b"PK\x03\x04"):
        source = standard_sheets(payload, prefer_standards=False)
    else:
        text = _decode(payload)
        first = next((line for line in text.splitlines() if line.strip()), "")
        sep = next((s for s in ("\t", ";", ",") if s in first), ",")
        source = {"": csv.reader(io.StringIO(text, newline=""), delimiter=sep, strict=True)}
    out = {}
    remaining = 250_000
    for key, rows in source.items():
        table = []
        for row in rows:
            remaining -= len(row)
            if remaining < 0 or len(row) > 512:
                raise ValueError("Слишком большая таблица ВС.")
            values = ["" if v is None else str(v).strip() for v in row]
            if any(values):
                table.append(values)
        if table:
            out[key] = table
    if not out:
        raise ValueError("Нет содержаний ВС для импорта.")
    return out


def columns(header, internals):
    """Return possible (formula, channels) pairs. No automatic choice for oxides."""
    if len(header) < 2 or header[0].casefold() not in {
            "проба", "образец", "измерение", "имя", "name", "sample", "sample id", "measurement"}:
        raise ValueError("Нужны заголовки «Проба» и коды выбранных ВС, например ⁴³Ca или Ca43.")
    result = {}
    for col, field in enumerate(header[1:], 1):
        simple = "".join(field.split())
        if not re.search("[⁰¹²³⁴⁵⁶⁷⁸⁹]", simple):
            simple = notation.plain(simple)
        formula = re.sub(r"[,\[(]?(?:wt\.?|мас\.?)?%[\])]?$", "", simple, flags=re.I)
        if formula in _OXIDES:
            symbol = _OXIDES[formula][0]
            result[col] = (formula, [c for c in internals if re.fullmatch(symbol + r"\d+", c)])
        else:
            key = normalize_key(field)
            result[col] = ("", [c for c in internals if c == key or c.casefold() == field.casefold()])
    return result


def column_label(title, oxide, channels):
    """Only known analytical columns are eligible for typographic labels."""
    if oxide:
        # Columns can contain extra spaces, for example "Cr 2 O 3 (wt. %)".
        match = re.match(r"(?:\s*\S){" + str(len(oxide)) + "}", title)
        return notation.formula(oxide) + title[match.end():] if match else title
    key = channels[0] if channels else normalize_key(title)
    return notation.isotope(key) if key else formula_label(title)


def plan(a, indices, internals, unit, table, targets=None):
    header = table[0]
    options = columns(header, internals)
    if targets is None and any(formula for formula, _ in options.values()):
        raise ValueError("Выберите каналы для пересчёта оксидов в элементы.")
    if targets is None:
        targets = {col: channels[0] if channels else "" for col, (_, channels) in options.items()}
    chosen = set()
    for col, channel in targets.items():
        if col not in options or channel not in options[col][1] or channel in chosen:
            display = column_label(header[col], *options[col]) if col in options else col
            raise ValueError(f"Канал ВС не выбран или указан дважды — {display}")
        chosen.add(channel)
    samples = {}
    for i in indices:
        samples.setdefault(a.items[i]["name"].strip().casefold(), []).append(i)
    seen, entries = set(), []
    for line, row in enumerate(table[1:], 2):
        if len(row) != len(header):
            raise ValueError(f"Неверное число столбцов в строке {line}.")
        ids = samples.get(row[0].casefold(), [])
        if not row[0] or len(ids) != 1 or ids[0] in seen:
            raise ValueError(f"Проба не найдена или имя повторяется — {row[0]}")
        i = ids[0]
        seen.add(i)
        for col, c in targets.items():
            if not row[col]:
                continue
            if c not in a.trace(i)["channels"]:
                raise ValueError(f"{row[0]} · {notation.isotope(c)} — канал не измерен.")
            oxide = options[col][0]
            try:
                value = float(row[col].replace(",", "."))
                ppm = units.from_display(value * fraction(oxide), "wt") if oxide else units.from_display(value, unit)
                if not positive(ppm):
                    raise ValueError
            except ValueError:
                raise ValueError(f"{row[0]} · {notation.isotope(c)} — введите положительное число.") from None
            if oxide and value > 100:
                raise ValueError(f"{row[0]} · {notation.formula(oxide)} — содержание оксида больше 100 мас. %.")
            entries.append(Entry(i, c, ppm, value, oxide))
    if not entries:
        raise ValueError("Нет содержаний ВС для импорта.")
    return entries
