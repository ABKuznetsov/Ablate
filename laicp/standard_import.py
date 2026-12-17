"""Import declared elemental mass fractions. No oxide or isotope-ratio conversion."""

import csv
import io
import math
import re
from decimal import Decimal, DecimalException
from datetime import date
from pathlib import PureWindowsPath

from .iolite import parse_tables
from .notation import _ATOMIC_NUMBER, _ELEMENTS, formula, isotope, plain


STATUSES = ("Certified", "Recommended", "Published", "Informational", "User-defined", "Not available")
_CHANNEL = re.compile(r"(?:([A-Z][a-z]?)(?:[ -]?([1-9][0-9]{0,2}))?|\^?([1-9][0-9]{0,2})[ -]?([A-Z][a-z]?))")
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)(?:[eE][+-]?[0-9]+)?")


def normalize_key(value: str) -> str:
    """Keep element and mass-specific values distinct. Case matters (CO is not Co)."""
    if not isinstance(value, str):
        return ""
    token = value.strip()
    # Subscripts denote stoichiometry. Never let a formula such as H₂ become an isotope.
    if re.fullmatch(r"[⁰¹²³⁴⁵⁶⁷⁸⁹]{1,3}[ -]?[A-Z][a-z]?", token):
        token = plain(token)
    match = _CHANNEL.fullmatch(token)
    if not match:
        return ""
    symbol, mass = match[1] or match[4], match[2] or match[3]
    if symbol not in _ATOMIC_NUMBER or (mass and int(mass) < _ATOMIC_NUMBER[symbol]):
        return ""
    return symbol + (mass or "")


def formula_label(text):
    """Only format complete compound formulas in matrix fields and column names."""
    simple = plain(text)
    if re.fullmatch(r"(?:[A-Z][a-z]?[0-9]*|[(\[]|[)\]][0-9]*)+", simple):
        elements = re.findall(r"[A-Z][a-z]?", simple)
        if len(elements) > 1 and all(e in _ATOMIC_NUMBER for e in elements):
            return formula(text)
    return text


_ALIASES = {
    "name": ("стандарт", "название", "имя", "материал", "название стандарта",
             "name", "standard", "standard name", "sample name", "material", "srm", "reference material"),
    "key": ("параметр", "элемент", "канал", "изотоп", "parameter", "element", "channel", "item",
            "analyte", "symbol", "isotope"),
    "value": ("значение", "концентрация", "содержание", "value", "concentration", "mass fraction"),
    "unit": ("единицы", "единица", "единицы измерения", "ед. изм.", "unit", "units"),
    "uncertainty": ("неопределенность", "погрешность", "uncertainty", "uncertainty value"),
    "type": ("uncertainty type", "тип неопределенности"),
    "status": ("статус", "статус значения", "value status", "status"),
    "value_source": ("источник значения", "value source", "element source"),
    "revision": ("редакция", "дата редакции", "revision", "revision date", "date of issue"),
    "k": ("коэффициент охвата", "coverage factor", "coverage factor k", "k"),
    "error_unit": ("единицы неопределенности", "uncertainty unit", "uncertainty units"),
    "limit": ("less/more", "lessmore", "less or more", "qualifier"),
    "matrix": ("матрица", "matrix"),
    "source": ("источник", "источник данных", "source", "data source", "reference"),
    "origin": ("файл", "file", "origin", "filename"),
    "description": ("описание", "description", "brief description"),
    "notes": ("примечания", "примечание", "notes", "note"),
    "comment": ("комментарий", "comment", "comments"),
    "url": ("ссылка", "url", "link"),
    "georem": ("georem-id", "georem id", "georem-id.", "georem number"),
}
_FIELD = {alias: key for key, aliases in _ALIASES.items() for alias in aliases}
_SCALE = {**dict.fromkeys(("ppm", "mg/kg", "ug/g", "мг/кг", "мкг/г", "г/т", "g/t"), 1),
          **dict.fromkeys(("ppb", "ug/kg", "ng/g", "мкг/кг", "нг/г"), Decimal("0.001")),
          **dict.fromkeys(("%", "%m/m", "wt%", "wt.%", "mass%", "масс.%", "мас.%", "мас%", "масс%"), 10000)}


def _text(x):
    return "" if x is None else str(x).strip().lstrip("\ufeff")


def _heading(s):
    normalized = " ".join(s.casefold().replace("ё", "е").replace("_", " ").split())
    return re.sub(r"\s*/\s*", "/", normalized)


def _scale(s):
    return _SCALE.get("".join(s.casefold().replace("μ", "u").split()))


def _split_unit(title):
    # A bare element in the documented wide template denotes ppm.
    title = re.sub(r"(?i)\b(масс?\.?|mass|wt\.?)\s+%", r"\1%", title)
    match = re.fullmatch(r"(.+?)(?:\s*[\[(, _]\s*)([^\]()\s]+)[\])]?", title)
    if match and _scale(match[2]) is not None:
        return match[1], _scale(match[2])
    return title, None


def _number(s, scale=1):
    if _NUMBER.fullmatch(s):
        try:
            # Scale the decimal declaration before converting it to binary float.
            x = float(Decimal(s.replace(",", ".")) * scale)
        except DecimalException:
            return None
        if math.isfinite(x):
            return x
    return None


def _uncertainty(s, unit):
    # Iolite's uncertainty column can have a separate, unspecified basis.
    # Never multiply it by the concentration scale or infer a relative error.
    x = _number(s)
    if _NUMBER.fullmatch(s):
        if x is None or x < 0:
            return None
        return f"{s} {unit}" if unit else x
    if re.match(r"^(?:±|\+/-)?\s*[0-9.,]", s) and re.search("[0-9]", s):
        return s
    return None


def _columns(header):
    fields, wide, implied = {}, [], None
    for j, title in enumerate(header):
        base, scale = _split_unit(title)
        field = _FIELD.get(_heading(base))
        if base == "K":  # Potassium in a wide elemental table.
            field = None
        if _scale(title) is not None:
            field, scale = "value", _scale(title)
        if not field:
            wide.append((j, normalize_key(base), scale))
            continue
        if field in fields:
            raise ValueError(f"В таблице повторяется столбец «{title}».")
        fields[field] = j
        if field == "value":
            implied = scale
    return fields, wide, implied


def _table(rows, origin):
    preamble = []
    from_georem = False
    for i, header in enumerate(rows):
        fields, wide, implied = _columns(header)
        long = "key" in fields and "value" in fields
        georem = "georem" in fields or from_georem
        item = long and ((_heading(header[fields["key"]]) == "item" and "unit" in fields)
                         or (georem and (implied or "unit" in fields)))
        if ("name" in fields and (long or ("key" not in fields and any(c for _, c, _ in wide)))) or item:
            if long and not implied and "unit" not in fields:
                raise ValueError("Для концентрации нужен столбец единиц или явное обозначение ppm.")
            name = ""
            if item and "name" not in fields:
                for line in preamble:
                    if len(line) == 2 and _FIELD.get(_heading(line[0].rstrip(":"))) == "name":
                        name = line[1]
                    elif len(line) == 1 and not re.search(r"georem|preferred values", line[0], re.I):
                        name = re.sub(r"^(?:sample name|material|srm|standard)\s*:\s*", "", line[0], flags=re.I)
                name = name or PureWindowsPath(origin).stem
            return i, fields, wide, implied, name, georem
        from_georem = from_georem or "georem" in " ".join(header).casefold()
        preamble.append([v for v in header if v])
    raise ValueError("Нужны столбцы «Стандарт», «Элемент», «ppm» или таблица «Стандарт», «Fe», «Cu»…")


def _note(record, text):
    if text:
        record["notes"].setdefault(text, None)


def _info(data, uncertainty, unit):
    """Keep declarations separate from the mass conversion and any calculated u."""
    if not any(data.get(k) for k in ("status", "value_source", "revision", "georem", "type", "error_unit", "k")):
        return {}
    info = {}
    source = data.get("value_source") or data.get("source", "")
    if data.get("georem"):
        source = " · ".join(filter(None, (source, f"GeoReM-Id {data['georem']}")))
    if source:
        info["source"] = source
    if data.get("status"):
        status = next((v for v in STATUSES if v.casefold() == data["status"].casefold()), None)
        if status is None:
            raise ValueError(f"Неизвестный статус значения «{data['status']}».")
        info["status"] = status
    if data.get("revision"):
        info["revision"] = revision_date(data["revision"])
    if uncertainty is not None:
        if data.get("type"):
            info["uncertainty_type"] = data["type"]
        if data.get("error_unit") or unit:
            info["unit"] = data.get("error_unit") or unit
        if data.get("k"):
            k = _number(data["k"])
            if not k or k <= 0:
                raise ValueError("Коэффициент охвата k должен быть положительным числом.")
            info["k"] = k
    return info


def revision_date(text):
    try:
        if re.fullmatch(r"[0-9]{2}\.[0-9]{2}\.[0-9]{4}", text):
            text = "-".join(reversed(text.split(".")))
        if date.fromisoformat(text).isoformat() == text:
            return text
    except ValueError:
        pass
    raise ValueError("Дата редакции должна быть в формате ГГГГ-ММ-ДД или ДД.ММ.ГГГГ.")


def _store(record, key, text, scale, uncertainty, data, unit=""):
    x = _number(text, scale) if scale else None
    if not key or x is None or not 0 < x <= 1e6 or key in record["conflicts"]:
        record["excluded"] += 1
        return
    values, errors = record["values"], record["uncertainty"]
    info = _info(data, uncertainty, unit)
    if key in values:
        record["excluded"] += 1
        if values[key] != x or record["value_info"].get(key, {}) != info:
            _note(record, f"{isotope(key)} исключён из-за разных значений {values[key]} и {x} ppm." if values[key] != x
                  else f"{isotope(key)} исключён из-за различий в источниках или свойствах значения.")
            record["conflicts"].add(key)
            record["excluded"] += 1
            del values[key]
            errors.pop(key, None)
            record["value_info"].pop(key, None)
            return
    values[key] = x
    if info:
        record["value_info"][key] = info
    if uncertainty is not None and key not in record["unknown"]:
        if key in errors and errors[key] != uncertainty:
            record["unknown"].add(key)
            del errors[key]
            for field in ("k", "unit", "uncertainty_type"):
                info.pop(field, None)
            _note(record, f"{isotope(key)} — указаны разные неопределённости.")
        else:
            errors[key] = uncertainty


def parse_standard_rows(rows, origin) -> list[dict]:
    """Read a long table or a wide ppm matrix. Keep separate files and sources distinct."""
    origin = _text(origin)
    rows = [[_text(x) for x in row] for row in rows]
    first, fields, wide, implied, default, georem = _table(rows, origin)
    uncertainty_unit = ""
    if "uncertainty" in fields:
        title = rows[first][fields["uncertainty"]]
        base, _ = _split_unit(title)
        uncertainty_unit = title[len(base):].strip("[]()_, ")
    groups = {}
    for n, row in enumerate(rows[first + 1:], first + 2):
        if not any(row):
            continue
        if any(row[len(rows[first]):]):
            raise ValueError(f"В строке {n} лишние значения. Проверьте разделители.")
        row.extend([""] * (len(rows[first]) - len(row)))
        data = {field: row[j] for field, j in fields.items()}
        name = data.get("name") or default
        if not name:
            raise ValueError(f"В строке {n} не указано название стандарта.")
        matrix = data.get("matrix", "")
        source = data.get("source") or ("GeoReM" if georem else "")
        filename = data.get("origin") or origin
        url = data.get("url", "")
        identity = (name, matrix, source, filename, url)
        if identity not in groups:
            groups[identity] = dict(name=name, matrix=matrix, source=source, origin=filename, url=url,
                                    notes={}, values={}, uncertainty={}, value_info={},
                                    excluded=0, conflicts=set(), unknown=set())
        record = groups[identity]
        for field in ("description", "notes"):
            _note(record, data.get(field))
        unit = data.get("unit", "")
        scale = _scale(unit)
        if "key" in fields:
            key = normalize_key(data["key"])
            details = [f"GeoReM-Id {data['georem']}" if data.get("georem") else "",
                       data.get("type"), data.get("comment")]
            if any(details):
                _note(record, " · ".join(filter(None, [isotope(key) if key else data["key"], *details])))
            if (data.get("limit") or (unit and implied and scale != implied)):
                record["excluded"] += 1
                continue
            _store(record, key, data["value"], scale if unit else implied,
                   _uncertainty(data.get("uncertainty", ""), uncertainty_unit), data, uncertainty_unit)
        else:
            _note(record, data.get("comment"))
            for j, key, header_scale in wide:
                if row[j]:
                    factor = scale if unit else header_scale or (None if "unit" in fields else 1)
                    if data.get("limit") or (unit and header_scale and scale != header_scale):
                        factor = None
                    _store(record, key, row[j], factor, None, data)

    result = []
    for record in groups.values():
        if record["values"]:
            record["notes"] = "\n".join(record["notes"])
            del record["conflicts"], record["unknown"]
            if not record["value_info"]:
                del record["value_info"]
            result.append(record)
    if not result:
        raise ValueError("Нет положительных элементных концентраций с известными единицами. "
                         "Проверьте символы элементов и противоречивые значения.")
    return result


def parse_standard_file(filename, payload: bytes) -> list[dict]:
    """Accept a single Iolite standard TXT or a delimited UTF-8/UTF-16/Windows-1251 table."""
    name = PureWindowsPath(filename)
    try:
        if payload.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = payload.decode("utf-16")
        else:
            try:
                text = payload.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = payload.decode("cp1251")
    except UnicodeDecodeError as exc:
        raise ValueError("Нужен файл UTF-8, UTF-16 или Windows-1251.") from exc
    if name.suffix.casefold() == ".txt" and re.match(r"\s*Standard Name\s*\t", text, re.I) and re.search(
            r"(?:^|[\r\n])\s*Parameter\s*\t", text, re.I):
        rows = parse_tables({"Standards/" + name.name: payload}).get("Стандарты", [])
        for row in rows[1:]:
            row[7] = str(filename)
        return parse_standard_rows(rows, filename)
    # GeoReM can place a standalone sample name before the actual header.
    for sep in ("\t", ";", ","):
        if sep not in text:
            continue
        try:
            rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=sep, strict=True))
        except csv.Error:
            continue
        if any(len(r) > 1 and any(_FIELD.get(_heading(s.strip())) in ("name", "key") for s in r) for r in rows):
            return parse_standard_rows(rows, filename)
    raise ValueError("Нужна таблица стандартов с разделителем табуляции, точкой с запятой или запятой.")
