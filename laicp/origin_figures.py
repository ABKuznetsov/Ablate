"""Headless publication graphics from the exact worksheet arrays sent to Origin."""

from math import isfinite
import re
from xml.sax.saxutils import escape

from .figure import _FONT_FAMILY, _PT, _isotope, _label, _measure, _text, _tick, _wrap, figure
from .series import require
from .navigation import axis

try:
    from itertools import batched
except ImportError:  # Python 3.11
    from itertools import islice

    def batched(values, count):
        iterator = iter(values)
        while batch := tuple(islice(iterator, count)):
            yield batch


FORMATS = ("svg",)
_TITLES = {"Raw": "Исходный сигнал", "Series": "Исходная серия", "Net": "Чистый сигнал",
           "Ratio": "Отношение к ВС", "Profile": "Чистый сигнал", "Concentration": "Концентрация",
           "ResultsNet": "Чистый сигнал", "ResultsConc": "Концентрации"}


def _caption(column):
    description = column.get("comment", "")
    suffix = " · ".join(filter(None, (column["name"], column["unit"])))
    context = description.removesuffix(suffix).removesuffix(" · ")
    # Only the trailing method and optional gain warning refer to channels.
    # The preceding project and measurement names are literal, even if e.g. Fe57.
    parts = context.split(" · ")
    last = len(parts) - 1
    if last and parts[last-1] == "Поправка чувствительности недоступна":
        parts[last] = _isotope(parts[last])
        last -= 2
    if last >= 0 and parts[last].startswith("Отношение к ВС "):
        parts[last] = _isotope(parts[last])
    return " · ".join(parts)


def _short(text, width, size):
    text = _label(str(text)[:512])
    return text if _measure(text, size) <= width else _wrap(text, width-9, size)[0] + "…"


def _numeric(v):
    return type(v) in (float, int) and isfinite(v)


def _series(sheet):
    """Split by units and approximate signal scale so small traces remain visible."""
    xs = [c for c in sheet["columns"] if c["axis"] == "X"]
    require(len(xs) == 1, "Для рисунка нужна одна ось X.")
    x = xs[0]
    original = x["values"]
    # A missing X breaks the path just like a missing Y. Insert a gap between
    # the neighbours without interpolating any detector value.
    grid, indices = [], []
    for i, t in enumerate(original):
        if t is None:
            continue
        require(_numeric(t) and (not grid or t > grid[-1]), "Проверьте значения оси X.")
        if grid and i > indices[-1] + 1:
            grid.append((grid[-1] + t)/2)
            indices.append(None)
        grid.append(t)
        indices.append(i)
    if not grid:
        return
    gaps = None in original
    units = {}
    for c in sheet["columns"]:
        if c["axis"] != "Y":
            continue
        data = c["values"]
        require(len(data) == len(original) and all(v is None or _numeric(v) for v in data),
                "Проверьте длину ряда и значения оси Y.")
        if gaps:
            data = [data[i] if i is not None else None for i in indices]
        peak = max((abs(v) for v in data if v is not None), default=None)
        if peak is not None:
            units.setdefault(c["unit"], []).append((peak, c["name"], data))
    segments = [dict(seg, name=_short(seg["name"], 100, 8)) for seg in sheet.get("segments", [])]
    for unit, traces in units.items():
        ylabel = _TITLES.get(sheet["name"].rstrip("0123456789"), sheet["name"])
        panel = dict(x=grid, xlabel=", ".join(filter(None, (x["name"], x["unit"]))),
                     ylabel=", ".join(filter(None, (ylabel, unit))),
                     segments=segments, sparse_labels=True)
        series = {}
        for peak, name, data in sorted(traces, key=lambda row: -row[0]):
            if series and (len(series) == 6 or peak * 12 < largest):
                yield dict(panel, series=series)
                series = {}
            if not series:
                largest = peak
            require(name not in series, "Названия каналов на графике должны различаться.")
            series[name] = data
        if series:
            yield dict(panel, series=series)


def _curves(sheet):
    x = next((c for c in sheet["columns"] if c["axis"] == "X"), None)
    title = (_caption(x) if x else "") or _TITLES.get(sheet["name"], sheet["name"])
    for panels in batched(_series(sheet), 2 if sheet.get("segments") else 3):
        yield figure(list(panels), width=180, title=title[:512])


def _summary_page(sheet, channels, rows, labels, assigned):
    """Show the numbers and a per-channel colour scale fixed across row pages."""
    width = 180 * _PT
    left = 134
    pitch = (width-left-6) / len(channels)
    title = _TITLES[sheet["name"]]
    context = _caption(sheet["columns"][0])
    out = [_text(6, 14, title, 11, "start", bold=True)]
    top = 19
    for line in _wrap(_label(context[:512]), width-14, 8):
        top += 10
        out.append(_text(6, top, line, 8, "start"))
    top += 29
    out.append(_text(6, top-7, "Измерение", 8, "start", bold=True))
    for k, i in enumerate(rows):
        label = labels[i]
        out.append(f'<g><title>{escape(_label(label))}</title>')
        out.append(_text(6, top+k*14+9.5, _short(label, left-10, 7.5), 7.5, "start"))
        out.append("</g>")
    for j, (col, lo, hi) in enumerate(channels):
        x = left + j*pitch
        centre = x + pitch/2
        out.append(_text(centre, top-14, _short(_isotope(col["name"]), pitch-4, 8), 8, bold=True))
        out.append(_text(centre, top-4, _short(col["unit"], pitch-4, 7), 7))
        for k, i in enumerate(rows):
            v = col["values"][i]
            y = top + k*14
            if not _numeric(v):
                out.append(_text(centre, y+9.5, "—", 7.5))
                continue
            fraction = axis(lo, hi, 1).x(v) if hi > lo else .5
            shade = f"rgb({245-round(74*fraction)},{243-round(100*fraction)},{252-round(28*fraction)})"
            out.append(f'<rect x="{x:.2f}" y="{y}" width="{pitch-1:.2f}" height="13" fill="{shade}"/>')
            if col["name"] in assigned[i]:
                out.append(f'<circle cx="{x+4:.2f}" cy="{y+6.5}" r="1.7" fill="#573391"/>')
            value = _tick(float(format(v, ".5g")))
            size = min(7.5, 7.5*(pitch-13)/_measure(value, 7.5))
            out.append(_text(centre+1, y+9, value, round(size, 2)))
    bottom = top + 14*len(rows)
    note = "Цвет от минимума до максимума каждого канала по всей серии.  —  Нет данных."
    if any(assigned):
        note += "   ●  Заданное значение."
    out.append(_text(6, bottom+13, note, 7.5, "start"))
    height = bottom+19
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="180mm" height="{height/_PT:.3f}mm" '
            f'viewBox="0 0 {width:.2f} {height}" font-family="{_FONT_FAMILY}" fill="#17232d">'
            f'<rect width="{width:.2f}" height="{height}" fill="white"/>{"".join(out)}</svg>')


def _summaries(sheet):
    columns = sheet["columns"]
    n = len(columns[0]["values"])
    require(all(len(c["values"]) == n for c in columns), "Проверьте длины столбцов результатов.")
    by_name = {c["name"]: c["values"] for c in columns}
    numbers = by_name.get("№", range(1, n+1))
    names = by_name.get("Измерение", [""]*n)
    labels = [f"{number}  {name or ''}".strip() for number, name in zip(numbers, names)]
    assigned = [{s.strip() for s in (text or "").split(",") if s.strip()}
                for text in by_name.get("Заданные значения", [""]*n)]
    units = {}
    for c in columns:
        if c["name"] in ("№", "Измерение", "Тип", "Роль", "Предупреждение", "Заданные значения"):
            continue
        values = [v for v in c["values"] if _numeric(v)]
        if values or (c["unit"] and all(v is None for v in c["values"])):
            units.setdefault(c["unit"], []).append((c, min(values, default=None), max(values, default=None)))
    for channels in units.values():
        for group in batched(channels, 6):
            for rows in batched(range(n), 30):
                yield _summary_page(sheet, group, rows, labels, assigned)


def figures(sheets, formats=("svg",)):
    """Return UTF-8 SVG files with safe ASCII names. No GUI or disk access."""
    require(tuple(formats) == FORMATS, "Для автономного экспорта рисунков выберите SVG.")
    result = {}
    for sheet in sheets:
        name = sheet["name"]
        require(re.fullmatch(r"[a-zA-Z][a-zA-Z0-9]*", name), "Проверьте имя листа рисунка.")
        if sheet["plot"]:
            pages = _curves(sheet)
        elif name in ("ResultsNet", "ResultsConc"):
            pages = _summaries(sheet)
        else:
            continue
        for index, page in enumerate(pages, 1):
            filename = f"{name}.svg" if index == 1 else f"{name}_{index:02}.svg"
            require(filename not in result, "Повторяется имя рисунка.")
            result[filename] = page.encode("utf-8")
    return result
