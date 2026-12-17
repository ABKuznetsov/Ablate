"""Read completed Iolite TSV results and reference values without recalculation."""

import csv
import io
import math
import re
from pathlib import PurePosixPath

from .workbook import xlsx


_OUTPUT = re.compile(r"(.+)_Output_1\.txt", re.I)
_NUMBER = re.compile(r"[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?")
_TEXT = {"id", "source file", "sample", "sample name", "datetime", "date", "time",
         "comments", "extrametadata"}
_STANDARDS = "Стандарты"
_COLUMNS = ["Стандарт", "Параметр", "Единицы", "Значение", "Неопределённость", "Матрица",
            "Источник данных", "Файл", "Описание", "Примечания", "URL"]


def _rows(data):
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError:
        text = data.decode("cp1251")
    reader = csv.reader(io.StringIO(text, newline=""), delimiter="\t", strict=True)
    return [[s.strip() for s in row] for row in reader if any(s.strip() for s in row)]


def _value(text):
    if not text:
        return None
    if not _NUMBER.fullmatch(text):
        return text  # e.g. <LOD, NaN or a dash in the uncertainty column
    number = float(text.replace(",", "."))
    return number if math.isfinite(number) else text


def _output(rows):
    if len(rows) < 2 or len(rows[0]) < 2:
        raise ValueError("Нет таблицы результатов Iolite с разделителем табуляции.")
    header = rows[0]
    header[0] = header[0] or "ID"
    text = {i for i, label in enumerate(header) if label.casefold() in _TEXT}
    table = [header]
    for n, row in enumerate(rows[1:], 2):
        if len(row) == len(header) - 1 and header[-1].casefold() == "extrametadata":
            row.append("")
        if len(row) != len(header):
            raise ValueError(f"В строке {n} ожидалось {len(header)} столбцов, получено {len(row)}.")
        table.append([(v or None) if i in text else _value(v) for i, v in enumerate(row)])
    return table


def _standard(path, rows):
    if not rows or rows[0][0].casefold() != "standard name":
        return  # the folder also contains non-tabular documentation
    meta = {}
    for n, row in enumerate(rows):
        key = row[0].casefold()
        if key == "parameter":
            if [s.casefold() for s in row[1:4]] != ["units", "value", "uncertainty"]:
                raise ValueError("Проверьте заголовок Parameter / Units / Value / Uncertainty.")
            break
        if key == "notes" and row[1:] == ["", "", "URL"]:
            continue
        if key == "url":
            # Some spreadsheets put an uncertainty note in the fourth column.
            if len(row) >= 4 and row[3]:
                meta["notes"] = (meta.get("notes", "") + " " + row[3]).strip()
            meta["url"] = row[1] if len(row) > 1 else ""
        elif key in ("standard name", "matrix", "data source", "brief description", "notes"):
            meta[key] = " ".join(filter(None, row[1:]))
        elif "data source" in meta and "matrix" not in meta:
            # A source citation may continue on an unquoted line.
            meta["data source"] += " " + " ".join(filter(None, row))
    else:
        raise ValueError("Не найден заголовок Parameter в таблице стандарта.")

    name = meta.get("standard name") or path.stem
    details = [meta.get("matrix") or None, meta.get("data source") or None, path.as_posix(),
               meta.get("brief description") or None, meta.get("notes") or None, meta.get("url") or None]
    for i, row in enumerate(rows[n + 1:], n + 2):
        if len(row) < 3 or not row[0] or any(row[4:]):
            raise ValueError(f"Проверьте данные стандарта в строке {i}.")
        uncertainty = _value(row[3]) if len(row) >= 4 else None
        yield [name, row[0], row[1] or None, _value(row[2]), uncertainty, *details]


def _sheet(prefix, used):
    base = re.sub(r"[\\/?*:\[\]]", "_", prefix).strip(" '") or "Output"
    name = base[:31].rstrip(" '")
    i = 1
    while name.casefold() in used:
        i += 1
        suffix = f" ({i})"
        name = base[:31 - len(suffix)] + suffix
    used.add(name.casefold())
    return name


def parse_tables(files: dict[str, bytes]) -> dict[str, list[list]]:
    """Return one sheet per *_Output_1.txt and one long-form standards sheet."""
    tables = {}
    standards = [_COLUMNS.copy()]
    used = {_STANDARDS.casefold()}
    for key in sorted(files, key=str.casefold):
        path = PurePosixPath(key.replace("\\", "/"))
        match = _OUTPUT.fullmatch(path.name)
        try:
            if match:
                tables[_sheet(match[1], used)] = _output(_rows(files[key]))
            elif path.parent.name.casefold() == "standards" and path.suffix.casefold() == ".txt":
                standards.extend(_standard(path, _rows(files[key])))
        except (ValueError, csv.Error) as exc:
            raise ValueError(f"{path} · {exc}") from exc
    if len(standards) > 1:
        tables[_STANDARDS] = standards
    return tables


def tables_xlsx(tables: dict[str, list[list]]) -> bytes:
    """Keep the original column order and numeric/text cell types in Excel."""
    return xlsx(tables)
