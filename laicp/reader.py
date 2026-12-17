"""Read a delimited ICP-MS trace. Bare Time and isotope labels mean s and CPS."""

import csv
import math
import re
from pathlib import PureWindowsPath


_TIME = re.compile(r"(?:elapsed[ _-]+)?(?:time|время)(?:\b|_)", re.I)
_SECONDS = {
    **dict.fromkeys(("", "s", "sec", "secs", "second", "seconds", "с", "сек", "секунд", "секунды"), 1.0),
    **dict.fromkeys(("ms", "msec", "milliseconds", "мс"), 0.001),
    **dict.fromkeys(("min", "mins", "minute", "minutes", "мин", "минут", "минуты"), 60.0),
}
_CPS = re.compile(r"(?:\s|[_\[(]\s*)(?:cps|counts\s*/\s*s)\s*[\])]?$", re.I)
_ISOTOPE = re.compile(r"\^?(\d{1,3})[ -]*([a-zA-Z]{1,2})|([a-zA-Z]{1,2})[ -]*(\d{1,3})")


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    elif b"\0" in data[:512]:
        # Without a BOM the ASCII digits in a trace have alternating zero bytes.
        encoding = "utf-16-le" if data[1:512:2].count(0) > data[:512:2].count(0) else "utf-16-be"
    else:
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            encoding = "cp1251"
    try:
        return data.decode(encoding)
    except UnicodeDecodeError as exc:
        raise ValueError("Нужен текстовый файл в UTF-8, UTF-16 или Windows-1251.") from exc


def _header(lines: list[str]) -> tuple[int, str, float, list[str]]:
    unknown_unit_line = None
    for index, line in enumerate(lines):
        if not _TIME.match(line.lstrip(' "\t')):
            continue
        for delimiter in ("\t", ";", ","):
            if delimiter not in line:
                continue
            try:
                row = next(csv.reader([line], delimiter=delimiter, skipinitialspace=True, strict=True))
            except csv.Error as exc:
                raise ValueError(f"Строка {index + 1}. Ошибка формата CSV.") from exc
            while row and not row[-1].strip():
                row.pop()
            if len(row) < 2 or not _TIME.match(row[0].strip()):
                continue
            unit = _TIME.sub("", row[0].strip(), count=1).strip(" _./[]()").casefold()
            if unit in _SECONDS:
                return index, delimiter, _SECONDS[unit], row
            # A preamble may contain fields such as "Time of acquisition, ...".
            unknown_unit_line = index + 1
    if unknown_unit_line:
        raise ValueError(f"Строка {unknown_unit_line}. Укажите время в с, мс или мин.")
    raise ValueError("Нужна строка заголовков Time [Sec] или Время и хотя бы один канал CPS.")


def _channel(label: str) -> str:
    from .notation import plain
    name = _CPS.sub("", label.strip()).strip()
    if name and name[0] in "⁰¹²³⁴⁵⁶⁷⁸⁹":
        name = plain(name)
    isotope = _ISOTOPE.fullmatch(name)
    if isotope:
        mass, symbol, alt_symbol, alt_mass = isotope.groups()
        return (symbol or alt_symbol).capitalize() + (mass or alt_mass)
    if re.fullmatch(r"[a-zA-Z]{1,2}", name):
        return name.capitalize()
    raise ValueError(f"Неизвестный канал «{label}». Ожидается изотоп в CPS, например Ca43.")


def _number(text: str, line: int, column: str) -> float:
    try:
        value = float(text.replace(",", "."))
        if math.isfinite(value) and "_" not in text:
            return value
    except ValueError:
        pass
    raise ValueError(f"Строка {line}, столбец «{column}». Ожидается конечное число.")


def _qtegra(preamble: list[str], fallback: str) -> tuple[str, dict | None]:
    if not any(re.match(r"Software:\s*Name=Qtegra(?:;|$)", s, re.I) for s in preamble):
        return fallback, None
    name, _, acquired = preamble[0].strip().rstrip(";").partition(":")
    machine = next((m[1].strip() for s in preamble
                    if (m := re.match(r"Configuration:\s*Machine=([^;]+)", s, re.I))), "")
    # Keep the instrument's local timestamp verbatim, including its date order.
    return name.strip() or fallback, {"instrument": machine, "acquired": acquired.strip(),
                                      "dwell_s": {}}


def _dwell(row: list[str], channels: dict, line: int) -> dict:
    # Intensities are already exported by Qtegra. Never multiply by xcal factor.
    result = {}
    for channel, field in zip(channels, row[1:]):
        if not field.strip():
            continue
        match = re.match(r"dwell time\s*=\s*([^;]+)", field.strip(), re.I)
        if not match:
            raise ValueError(f"Строка {line}. Проверьте dwell time для {channel}.")
        seconds = _number(match[1], line, channel)
        if seconds <= 0:
            raise ValueError(f"Строка {line}. Время накопления для {channel} должно быть положительным.")
        result[channel] = seconds
    return result


def parse_trace(filename: str, data: bytes) -> dict:
    """Parse a single trace, preserving row order and rejecting missing data."""
    lines = _decode(data).splitlines(keepends=True)
    index, delimiter, scale, header = _header(lines)
    channels = {}
    for label in header[1:]:
        name = _channel(label)
        if name in channels:
            raise ValueError(f"Канал {name} повторяется. Нужны уникальные имена каналов.")
        channels[name] = []

    title, metadata = _qtegra(lines[:index], PureWindowsPath(filename).stem)
    times = []
    rows = csv.reader(lines[index + 1:], delimiter=delimiter, skipinitialspace=True, strict=True)
    try:
        for row in rows:
            line = index + 1 + rows.line_num
            if not row or (len(row) == 1 and not row[0].strip()):
                continue
            if re.match(r"Acquisition complete\b", row[0].strip(), re.I):
                if any(rest.strip() for rest in lines[line:]):
                    raise ValueError(f"Строка {line}. После конца измерения есть другие данные.")
                break
            if len(row) < len(header) or any(x.strip() for x in row[len(header):]):
                raise ValueError(f"Строка {line}. Ожидается {len(header)} столбцов.")
            if (metadata is not None and not times and not row[0].strip()
                    and not metadata["dwell_s"] and any(cell.strip() for cell in row[1:])):
                metadata["dwell_s"] = _dwell(row, channels, line)
                continue
            t = _number(row[0], line, header[0]) * scale
            if not math.isfinite(t) or (times and t <= times[-1]):
                raise ValueError(f"Строка {line}. Время в секундах должно строго возрастать.")
            times.append(t)
            for name, value in zip(channels, row[1:]):
                channels[name].append(_number(value, line, name))
    except csv.Error as exc:
        raise ValueError(f"Строка {index + 1 + rows.line_num}. Ошибка формата CSV.") from exc
    if len(times) < 4:
        raise ValueError("Недостаточно данных. Нужно хотя бы 4 измерения.")
    trace = {"name": title, "source": filename, "time": times, "channels": channels}
    if metadata is not None:
        trace["metadata"] = metadata
    return trace
