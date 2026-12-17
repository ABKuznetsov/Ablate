"""Read GeoReM Preferred Values HTML snapshots. No HTTP, Qt or live library access."""
from collections import Counter, defaultdict
from html.parser import HTMLParser
import re

from . import notation
from .glass_matrix import element_ppm
from .standard_import import _number, _scale
from .standards import validate_record


_ORIGIN = "GeoReM Preferred Values · "
_URL = "https://georem.earth/sample_query_pref.asp"
_HEADERS = ("item", "less/more", "value", "uncertainty", "uncertainty type", "unit", "georem-id", "comment")
_FIELDS = ("item", "qualifier", "value", "uncertainty", "uncertainty_type", "unit", "georem_id", "comment")
_TITLE = re.compile(r"^([^:\n]{1,160}):\s*GeoReM\s+preferred\s+values\b", re.I | re.M)
_INFO = re.compile(r"\b(?:information(?:al)?|working|preliminary|tentative|proposed|indicative)\b", re.I)
_MISSING = "Нет таблицы GeoReM Preferred Values."
_AMBIGUOUS = "Неоднозначная таблица GeoReM. Проверьте материал и редакцию."
_NO_VALUES = "Нет пригодных массовых долей элементов."
_VOLUME = "Для пересчёта мкг/л в ppm нужна плотность. Значения не пересчитаны."
_UNITS = "Пропущены неизвестные или отсутствующие единицы."
_LIMITS = "Пропущены пределы и условные обозначения."
_OTHER = "Пропущены отношения, изотопные данные и неподдерживаемые соединения."
_BAD_ROW = "Пропущены строки с некорректными данными."
_CONFLICT = "Исключены противоречивые значения."
_INVALID = "Повреждён ответ GeoReM."
_LARGE = "Ответ GeoReM превышает 16 МБ."


def preferred_key(record: dict) -> str:
    """Return the original option.value, never guess it from an editable label."""
    origin = record.get("origin", "")
    return origin[len(_ORIGIN):] if origin.startswith(_ORIGIN) else ""


class _Tables(HTMLParser):
    """Only capture closed tables and cells. A publication link may precede the title."""
    def __init__(self):
        super().__init__()
        self.tables = []
        self.table = self.row = self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.table, self.row, self.cell = [], None, None
        elif tag == "tr" and self.table is not None:
            self.row, self.cell = [], None
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
        elif tag in ("br", "p") and self.cell is not None:
            self.cell.append("\n")

    def handle_data(self, text):
        if self.cell is not None and not self.cdata_elem:
            self.cell.append(text)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.row.append("".join(self.cell).strip())
            self.cell = None
        elif tag == "p" and self.cell is not None:
            self.cell.append("\n")
        elif tag == "tr" and self.row is not None:
            self.table.append(self.row)
            self.row = self.cell = None
        elif tag == "table" and self.table is not None:
            self.tables.append(self.table)
            self.table = self.row = self.cell = None


def _read(data, requested):
    if len(data) > 16 << 20:
        raise ValueError(_LARGE)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("cp1252")
        except UnicodeDecodeError as exc:
            raise ValueError(_INVALID) from exc
    if "\x00" in text:
        raise ValueError(_INVALID)
    parser = _Tables()
    parser.feed(text)
    parser.close()
    by_name = defaultdict(list)
    for table in parser.tables:
        if len(table) < 2 or len(table[0]) != 1:
            continue
        title = table[0][0]
        match = _TITLE.search(title)
        if not match:
            continue
        headers = [" ".join(x.casefold().split()) for x in table[1]]
        if any(headers.count(h) != 1 for h in _HEADERS) or any(h and h not in _HEADERS for h in headers):
            continue
        cols = [headers.index(h) for h in _HEADERS]
        rows = [dict(zip(_FIELDS, (" ".join(r[j].split()) for j in cols)))
                for r in table[2:] if len(r) == len(headers) and not any(v for k, v in zip(headers, r) if not k)]
        by_name[match[1].strip()].append((" ".join(title[match.end():].split()), rows, len(table)-2-len(rows)))
    result, warnings = {}, []
    counts = Counter(requested.values())
    for key, name in requested.items():
        if not by_name[name]:
            warnings.append(f"{name} · {_MISSING}")
        elif len(by_name[name]) != 1 or counts[name] != 1:
            warnings.append(f"{key} · {_AMBIGUOUS}")
        else:
            result[key] = by_name[name][0]
    return result, warnings


def preferred_rows(data: bytes, requested: dict[str, str]) -> dict[str, list[dict[str, str]]]:
    """All source rows in native units, including limits, ratios and aqueous concentrations."""
    tables, _ = _read(data, requested)
    return {key: rows for key, (_, rows, _) in tables.items()}


def preferred_entry(row, source):
    """Return (element, priority, ppm, uncertainty, source info), or the reason for omission."""
    item, qualifier, unit = row["item"], row["qualifier"], row["unit"]
    if qualifier not in ("", "()") or row["value"].startswith(("<", ">", "≤", "≥")):
        return _LIMITS
    if unit.lower().replace("μ", "µ") in ("µg/l", "ug/l"):
        return _VOLUME
    direct = item in notation._ATOMIC_NUMBER
    if not direct:
        # Only the oxide equivalents already supported by the matrix converter.
        oxide = item[:-3] if item in ("FeO(t)", "Fe2O3(t)") else item
        try:
            symbol, _ = element_ppm(oxide, 1)
        except ValueError:
            return _OTHER
    else:
        symbol = item
    scale = _scale(unit)
    if scale is None:
        return _UNITS
    mass_ppm = _number(row["value"], scale)
    if mass_ppm is None or not 0 < mass_ppm <= 1e6:
        return _BAD_ROW
    ppm = mass_ppm if direct else element_ppm(oxide, mass_ppm / 10000)[1]
    if not ppm:
        return _BAD_ROW
    comment, kind = row["comment"], row["uncertainty_type"]
    status = "Informational" if qualifier or _INFO.search(comment) else "Recommended"
    original = f"{item} {qualifier} {row['value']} {unit}".replace("  ", " ")
    if not direct:
        original += " → " + symbol + " (CIAAW 2024)"
    provenance = " · ".join(filter(None, (source, row["georem_id"], comment, original)))
    info = dict(status=status, source=provenance)
    error = None
    if raw := row["uncertainty"]:
        # 95%CL names a confidence level, not a relative uncertainty or a stated k.
        if re.fullmatch(r"(?:[0-9]*S[DE]|[0-9.]+%CL|UNCERT)?", kind, re.I):
            error = _number(raw, scale)
            if error is not None and 0 <= error <= 1e30:
                if not direct:
                    error *= ppm / mass_ppm
                info["unit"] = "ppm" if not direct or scale != 1 else unit
            else:
                error = None
        elif re.fullmatch(r"(?:[0-9]*RS[DE]|relative)\s*\(?%\)?", kind, re.I):
            error = raw
            info["unit"] = "%"
        if error is not None and kind:
            info["uncertainty_type"] = kind
    if len(provenance) > 4096 or len(kind) > 160 or len(raw) > 500:
        return _BAD_ROW
    # A direct concentration outranks an oxide. Never sum two total-Fe equivalents.
    rank = (direct, not bool(qualifier))
    return symbol, rank, ppm, error, info


def parse_preferred(data: bytes, requested: dict[str, str], *, aqueous=None) -> tuple[list[dict], list[str]]:
    """Resolve tables by their exact option text, never page order or partial sample names."""
    tables, warnings = _read(data, requested)
    records = []
    notices = Counter()
    for key, (author, rows, malformed) in tables.items():
        name = requested[key]
        origin = _ORIGIN + key
        source = " · ".join(filter(None, (origin, author)))
        skipped = Counter({_BAD_ROW: malformed}) if malformed else Counter()
        candidates = defaultdict(list)
        for row in rows:
            entry = preferred_entry(row, source)
            if isinstance(entry, str):
                if entry == _VOLUME and aqueous is not None:
                    aqueous.setdefault(key, []).append(row)
                skipped[entry] += 1
            else:
                candidates[entry[0]].append(entry)
        values, errors, info = {}, {}, {}
        for symbol, entries in candidates.items():
            rank = max(e[1] for e in entries)
            best = [e for e in entries if e[1] == rank]
            if any(e != best[0] for e in best[1:]):
                warnings.append(f"{name} · {symbol} · {_CONFLICT}")
                continue
            _, _, values[symbol], error, info[symbol] = best[0]
            if error is not None:
                errors[symbol] = error
        for reason, count in skipped.items():
            if reason in (_VOLUME, _UNITS, _BAD_ROW):
                warnings.append(f"{name} · {reason} · {count}")
            else:
                notices[reason] += count
        if not values:
            warnings.append(f"{name} · {_NO_VALUES}")
            continue
        notes = [
            "GeoReM Preferred Values · исходные строки. В карточку перенесены только массовые доли элементов.",
            "Значения в скобках, информационные и предварительные данные отмечены как Informational.",
            "Статус Recommended относится к подборке GeoReM. Комментарий источника сохранён отдельно.",
        ]
        if any("CIAAW" in x["source"] for x in info.values()):
            notes.append("Оксиды пересчитаны в элементные ppm без нормирования по атомным массам CIAAW 2024. "
                         "Абсолютные неопределённости пересчитаны тем же множителем. "
                         "Прямые содержания элементов имеют приоритет.")
        notes.append("\t".join(_HEADERS))
        notes.extend("\t".join(row.values()) for row in rows)
        records.append(validate_record(dict(name=name, origin=origin, source=source, url=_URL,
                                             values=values, value_info=info, uncertainty=errors,
                                             notes="\n".join(notes), excluded=malformed + len(rows) - len(values))))
    warnings.extend(f"{reason} · {count}" for reason, count in notices.items())
    return records, warnings
