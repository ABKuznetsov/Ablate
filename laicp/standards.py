"""Portable, Qt-free standard snapshots. Concentrations are elemental mass ppm."""
import hashlib
import json
from math import isfinite
from pathlib import PurePath
import re

from .notation import isotope
from .standard_import import STATUSES, normalize_key, parse_standard_file, parse_standard_rows, revision_date

FORMAT = "ablate-standards-v1"
_TEXT = {"name": 160, "matrix": 500, "source": 4096, "origin": 2048, "url": 2048,
         "notes": 32767, "based_on": 160, "base_id": 64}
_INFO = {"source": 4096, "revision": 10, "uncertainty_type": 160, "unit": 64}


def value_info(record, key):
    """Resolve sparse provenance, including older snapshots, without changing their hashes."""
    data = record.get("value_info", {}).get(key, {})
    default = "User-defined" if record.get("category") == "user" else "Not available"
    return {"status": default, "source": record.get("source", ""), "revision": "",
            "uncertainty_type": "", "unit": "", "k": None, **data}


def _validate_info(key, info, errors):
    message = f"Проверьте сведения об источнике значения {isotope(key)}."
    if not isinstance(info, dict) or info.keys() - (_INFO.keys() | {"k", "status"}):
        raise ValueError(message)
    if "status" in info and info["status"] not in STATUSES:
        raise ValueError(message)
    for field, limit in _INFO.items():
        value = info.get(field, "")
        if not isinstance(value, str) or "\x00" in value or len(value) > limit:
            raise ValueError(message)
    if info.get("revision") and revision_date(info["revision"]) != info["revision"]:
        raise ValueError(message)
    if "k" in info:
        k = info["k"]
        if (key not in errors or type(k) not in (int, float) or not 0 < k <= 1e30
                or not str(errors[key]).strip()):
            raise ValueError(f"{isotope(key)} · Для k нужны исходная неопределённость и положительный коэффициент охвата.")


def matched_key(values, channel):
    """Mass-specific overrides have priority. Never transfer one isotope to another."""
    key = normalize_key(channel)
    if not key:
        return ""
    element = key.rstrip("0123456789")
    return key if key in values else element if element in values else ""


def validate_record(data):
    if not isinstance(data, dict):
        raise ValueError("Ожидалась карточка эталона.")
    record = {}
    if "category" in data:
        if data["category"] != "user":
            raise ValueError("Недопустимая категория собственной карточки.")
        record["category"] = "user"
    for key, limit in _TEXT.items():
        value = data.get(key, "")
        if not isinstance(value, str) or "\x00" in value or len(value) > limit:
            raise ValueError(f"Недопустимый текст в поле {key}. Допустимо до {limit} символов.")
        if value or key not in ("based_on", "base_id"):
            record[key] = value.strip()
    if not record["name"] or any(x in record["name"] for x in "\r\n\t"):
        raise ValueError("Введите название эталона в одну строку.")
    if record.get("base_id") and not re.fullmatch(r"[a-f0-9]{64}", record["base_id"]):
        raise ValueError("Повреждена ссылка на исходную карточку.")
    values, errors = data.get("values"), data.get("uncertainty", {})
    if not isinstance(values, dict) or not 1 <= len(values) <= 1024 or not isinstance(errors, dict):
        raise ValueError("Добавьте состав эталона в ppm.")
    for key, value in values.items():
        if not key or normalize_key(key) != key or type(value) not in (int, float) or not 0 < value <= 1e6:
            raise ValueError(f"Проверьте элемент {isotope(str(key))} и его содержание в ppm (от 0 до 1 000 000, без нуля).")
    for key, u in errors.items():
        if key not in values or not ((type(u) in (float, int) and 0 <= u <= 1e30 and isfinite(u))
                                     or (isinstance(u, str) and len(u) <= 500)):
            raise ValueError(f"Проверьте неопределённость для {isotope(str(key))}.")
    if "value_info" in data:
        info = data["value_info"]
        if not isinstance(info, dict) or info.keys() - values.keys():
            raise ValueError("Сведения об источнике должны относиться к элементам карточки.")
        for key, entry in info.items():
            _validate_info(key, entry, errors)
        record["value_info"] = {key: dict(entry) for key, entry in info.items()}
    n = data.get("excluded", 0)
    if type(n) is not int or n < 0:
        raise ValueError("Повреждено число исключённых строк.")
    return dict(record, values={k: float(v) for k,v in values.items()}, uncertainty=dict(errors), excluded=n)


def reference_id(record):
    canonical = json.dumps(validate_record(record), ensure_ascii=False, allow_nan=False,
                           sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def match_channels(record, channels):
    values = validate_record(record)["values"]
    return {c: values[k] for c in channels if (k := matched_key(values, c))}


def derive(base, edited, name):
    """Only keep uncertainty for unchanged concentrations."""
    target = dict(edited, name=name, category="user")
    original = validate_record(base) if base else {}
    if base:
        target.update(based_on=original["name"], base_id=reference_id(original),
                      source=original["source"], origin=original["origin"], url=original["url"])
        target["uncertainty"] = {k: v for k,v in original["uncertainty"].items()
                                 if target["values"].get(k) == original["values"][k]}
    details = {}
    for key, value in target["values"].items():
        old = original.get("value_info", {}).get(key, {})
        info = dict(edited.get("value_info", {}).get(key, old))
        if value != original.get("values", {}).get(key):
            # Never inherit a certificate, coverage factor or date from another amount.
            info = {k: v for k, v in info.items() if k in ("source", "revision") and old.get(k) != v}
            info["status"] = "User-defined"
            if base:
                info.setdefault("source", "")
        else:
            previous = value_info(original, key)["status"]
            status = info.get("status", previous)
            if (STATUSES.index(status) < STATUSES.index(previous)
                    or status == "Certified" and info != old):
                status = "User-defined"
            info["status"] = status
        details[key] = info
    target["value_info"] = details
    return validate_record(target)


def pack(records):
    return json.dumps(dict(format=FORMAT, records=[validate_record(r) for r in records]),
                      ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Повтор ключа {key} в JSON.")
        result[key] = value
    return result


def _import_card(row):
    """Canonicalize keys only at the JSON input boundary, preserving stored snapshots."""
    if isinstance(row, dict):
        for field in ("values", "uncertainty", "value_info"):
            if isinstance(row.get(field), dict):
                row[field] = _unique((normalize_key(k) or k, v) for k, v in row[field].items())
    return row


def read_records(filename, data, kind=""):
    """Read one source. Project snapshots and the catalogue share the same validation."""
    ext = PurePath(filename).suffix.casefold()
    if len(data) > (32 << 20):
        raise ValueError("Файл библиотеки больше 32 МБ.")
    if kind == "nist_text":
        from .nist import parse_nist_text
        rows = [parse_nist_text(data.decode(), filename)]
    elif kind == "iolite_rows":
        rows = parse_standard_rows(json.loads(data), filename)
    elif ext == ".json":
        doc = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique)
        if not isinstance(doc, dict) or doc.get("format") != FORMAT:
            raise ValueError("Ожидается JSON библиотеки Ablate.")
        rows = doc.get("records")
    elif ext == ".xlsx":
        from .standard_xlsx import standard_sheets
        sheets = standard_sheets(data)
        rows = []
        for sheet, table in sheets.items():
            try:
                rows.extend(parse_standard_rows(table, f"{filename} · {sheet}"))
            except ValueError as exc:
                raise ValueError(f"Лист «{sheet}» — {exc}") from exc
    else:
        rows = parse_standard_file(filename, data)
    if not isinstance(rows, list) or not 1 <= len(rows) <= 5000:
        raise ValueError("Выберите от 1 до 5000 эталонов.")
    return [validate_record(_import_card(row) if ext == ".json" else row) for row in rows]
