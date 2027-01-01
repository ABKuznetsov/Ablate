"""Write a single editable PBF1 revision without importing PlotBook or its SDK."""
from contextlib import closing
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
import zlib

from .notation import _BASE, _SUB, _SUP
from .typography import FONT, SERIF
from .workbook import _column


# A PlotBook worksheet is sparse, its cell addresses are 1-based,
# and chart ranges are inclusive and 0-based. Each tile is independently hashed.
_ROWS, _COLS = 1_048_576, 16_384
_SCHEMA = """
PRAGMA application_id=0x50424631;
PRAGMA foreign_keys=ON;
CREATE TABLE book(position INTEGER);
INSERT INTO book VALUES (1);
CREATE TABLE history(id INTEGER PRIMARY KEY, kind TEXT, digest TEXT, data BLOB);
CREATE TABLE blocks(key TEXT PRIMARY KEY, data BLOB);
CREATE TABLE refs(id INTEGER REFERENCES history ON DELETE CASCADE, key TEXT REFERENCES blocks);
CREATE INDEX by_revision ON refs(id);
"""


def _encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def _cell(value):
    if isinstance(value, str):
        # PlotBook parses numbers and formulas on input, including numeric sample IDs.
        if (value.startswith(("=", "'")) or not value.strip()
                or re.fullmatch(r"[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?%?", value.strip())):
            value = "'" + value
        if len(value) > 32767:
            raise ValueError("Текст ячейки превышает предел PlotBook в 32 767 знаков.")
        return value
    if isinstance(value, bool):
        return value
    if not isfinite(value):
        raise ValueError("Проверьте числовые значения для PlotBook.")
    return str(value)


def _blocks(db, columns, start, stop):
    letters = [_column(j+1) for j in range(len(columns))]
    keys, gaps = [], False
    for first in range(start, stop, 1024):
        last = min(stop, first+1024)
        for left in range(0, len(columns), 8):
            cells = {}
            for j in range(left, min(len(columns), left+8)):
                values = columns[j]["values"]
                # Slice indexed ACF vectors once per tile, not once per reading.
                for n, v in enumerate(values[first:last], first-start+1):
                    if v is not None and v != "":
                        cells[letters[j]+str(n)] = _cell(v)
                    elif columns[j].get("axis") in ("X", "Y"):
                        gaps = True
            if cells:
                raw = _encode(cells)
                key = sha256(raw).hexdigest()
                db.execute("INSERT OR IGNORE INTO blocks VALUES (?,?)", (key, zlib.compress(raw, 1)))
                keys.append(key)
    return keys, gaps


def _uid(value):
    return sha256(value.encode()).hexdigest()[:32]


def _label(text):
    """Convert Unicode scripts to PlotBook's editable code-point spans."""
    runs = [[m.start(), m.end(), -1 if m[0][0] in _SUB else 1, ""]
            for m in re.finditer(f"[{_SUP}⁺⁻]+|[{_SUB}]+", text)]
    return text.translate(_BASE), runs


def _band_style(spec, colors):
    """Keep the filled interval, central curve and category names editable."""
    opts = dict(legend="Вверху слева", grid=False, appearance=dict(box=True, legend_size=8))
    labels = spec.get("categories")
    if not labels:
        return opts
    log = spec.get("log", False)
    n = len(labels)
    if n>14:
        opts.update(ylog=log, xlabel="Позиция в таблице", xtick=(n+9)//10)
    else:
        opts.update(ylog=log, xtick=1, xlabel=" ", limits=[.5,n+.5,None,None], axis_style=dict(x=dict(labels=False)),
                    annotations=[dict(text=v, position=[(i+.5)/n,0.], offset=[-2.25*len(v),-10],
                                      align="left", size=8, color="#25384A") for i,v in enumerate(labels)])
    if spec["kind"]=="between":
        low, high, mid = colors.values()
        low.update(opacity=.45)
        high.update(opacity=.45)
        mid.update(layers=["median"], markers=True)
        layer = dict(id="median", mode="axis", name="Медиана", visible=True, rect=[.51,.19,.38,.48],
                     kind="both", grid=False, link_x=True, link_y=True, connectors=False,
                     xreverse=False, yreverse=False, xlog=False, ylog=log,
                     xlabel="", ylabel="Медиана", limits=[None]*4)
        opts.update(layout=dict(layers=[layer], rect=[.16,.19,.68,.61]), legend="Скрыть")
    else:
        for style in colors.values():
            style.update(markers=True, size=4)
        opts.update(legend="Сверху")
    return opts


def _charts(source, name, start, stop, gaps, groups, font):
    for spec in source.get("graphs", ()):
        cols = source["columns"]
        left, right = spec["range"]
        ys = {j: cols[j] for j in range(left, right+1) if cols[j].get("axis") == "Y"
              and any(v is not None for v in cols[j]["values"][start:stop])}
        if not ys:
            continue
        kind = spec.get("kind", "dots")
        if kind == "line" and (gaps or stop-start == 1):
            kind = "dots"
        uid = _uid(f'{name}/{kind}/{left}/{right}')
        title = spec["title"]
        if len(ys)==1 and spec.get("legend"):
            title += " · " + next(iter(ys.values()))["name"]
        tick = None
        if "xlabel" not in spec:
            ids = cols[0]["values"]
            tick = max(1, (ids[stop-1]-ids[start]+7)//8)
        groups.setdefault(spec["section"], []).append(dict(source=uid, name=title))
        title, runs = _label(title)
        formats = {}
        if runs:
            formats["title"] = dict(text=title, runs=runs)
        if spec.get("y_runs"):
            formats["y"] = dict(text=spec["ylabel"], runs=spec["y_runs"])
        colors = {str(j):dict(color=c["color"], visible=True) for j,c in ys.items()}
        graph = dict(uid=uid, area=[0, left, stop-start-1, right], title=title,
                   label_formats=formats,
                   kind=kind, fit="none", window=5, legend="Сверху" if len(ys)>1 else "Скрыть",
                   series=colors, grid=True, xlog=False, ylog=False, xreverse=False, yreverse=False,
                   xtick=tick, ytick=None, fontsize=10, xlabel=spec.get("xlabel", "№ измерения"),
                   ylabel=spec["ylabel"], colors=[c["color"] for c in ys.values()], limits=[None]*4)
        if kind in ("ribbon", "between"):
            graph.update(_band_style(spec, colors))
        if font == SERIF:
            # Liberation Serif 2.1.5 lacks U+2070. Keep editable superscripts
            # wherever PBF supports spans, and use Ce-140 in plain legends.
            for note in graph.get("annotations", ()):
                if "⁰" in note["text"]:
                    note["text"], note["runs"] = _label(note["text"])
            for j, column in ys.items():
                label = column["name"]
                if "⁰" in label:
                    colors[str(j)]["name"] = re.sub(
                        f"([{_SUP}]+)([A-Z][a-z]?)", lambda m: m[2]+"-"+m[1].translate(_BASE), label)
        graph.setdefault("appearance", {})["font"] = font
        yield graph


def _pages(groups, title, font):
    """Build editable PlotBook compositions, linked by chart ID instead of rendered images."""
    for section, panels in groups.items():
        for start in range(0, len(panels), 6):
            parts = panels[start:start+6]
            suffix = f" · {start//6+1}" if len(panels)>6 else ""
            heading = f"{section}{suffix}  ·  {title[:36]}"
            page = dict(uid=_uid(f"page/{section}/{start}"), title=heading, show_title=True,
                       columns=min(len(parts), 3 if len(parts) in (3,5,6) else 2),
                       grid_spacing=True, lettered=False, uniform_sizes=True,
                       panel_font=10, panel_stroke=1.4, panels=parts)
            if section in ("Диапазоны и медианы","Сравнение составов","Разброс вдоль профиля"):
                page["columns"]=min(2,len(parts))
                page["page_size"]=[7.3*page["columns"],.5+4.3*((len(parts)+1)//2)]
                for j,panel in enumerate(parts):
                    panel["rect"]=[(j%2)*7.3, .5+(j//2)*4.3,7.3,4.3]
            elif len(parts)==5:
                # Centre a short second row on the native PlotBook page (inches).
                page["page_size"] = [15.75, 8.85]
                for j, panel in enumerate(parts):
                    left = (j%3 + (0.5 if j>=3 else 0)) * 5.25
                    panel["rect"] = [left+.125, .55+(j//3)*4.2, 5, 4]
            # PlotBook stores panel geometry in inches, publication dimensions in mm.
            cols = page["columns"]
            rows = (len(parts) + cols - 1) // cols
            w, h = page.get("page_size", (5.25 * cols, .27 + 4.2 * rows))
            # PlotBook through 0.9.0 rejects Carlito as a page override. Inherit
            # it from the editable charts instead, keeping the PBF readable.
            page["publication"] = dict(font=SERIF if font==SERIF else "Исходный",
                                       width_mm=round(w*25.4, 2), height_mm=round(h*25.4, 2))
            yield page


def _worksheets(db, source, used, groups, tables, font):
    columns = source["columns"]
    if not 0 < len(columns) <= _COLS:
        raise ValueError("На одном листе PlotBook должно быть от 1 до 16 384 столбцов.")
    rows = len(columns[0]["values"])
    if not rows or any(len(c["values"]) != rows for c in columns):
        raise ValueError("Для PlotBook нужны непустые столбцы одной длины.")
    meta = {}
    for j,c in enumerate(columns):
        role = {"ED": "yEr±", "X": "X", "Y": "Y"}.get(c.get("axis"), "L" if source["plot"] else "—")
        meta[str(j)] = dict(label=c["name"], unit=c["unit"], role=role, note=c["comment"])
        if "channel" in c:
            meta[str(j)]["ablate_channel"] = c["channel"]
    name = re.sub(r"[\[\]:*?/\\\x00-\x1f]", "_", source["name"]).strip() or "Sheet"
    for start in range(0, rows, _ROWS):
        stop = min(rows, start+_ROWS)
        suffix = "" if not start else f" ({start//_ROWS+1})"
        title = name[:31-len(suffix)] + suffix
        n = 1
        while title.casefold() in used:
            n += 1
            suffix = f" ({n})"
            title = name[:31-len(suffix)] + suffix
        used.add(title.casefold())
        uid = _uid(title)
        if "key" in source:
            tables[source["key"] + (f".{start//_ROWS+1}" if start else "")] = uid
        cells, gaps = _blocks(db, columns, start, stop)
        yield dict(uid=uid, name=title, folder=source.get("folder", "Ablate"),
                   book=source.get("book", "Ablate"), meta=meta, styles=[],
                   cells=cells,
                   charts=list(_charts(source, title, start, stop, gaps, groups, font)))


def write(sources, header, overview, *, stage=None):
    """Desktop and CLI keep the database on disk. Preserve the bytes API for callers."""
    if stage is not None:
        return _write(stage.path, sources, header, overview)
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/"project.pbf"
        _write(path, sources, header, overview)
        return path.read_bytes()


def _write(path, sources, header, overview):
    with closing(sqlite3.connect(path)) as db:
        db.executescript(_SCHEMA)
        used = set()
        groups, tables = {}, {}
        font = header.get("font", FONT)
        worksheets = [s for item in sources for s in _worksheets(db, item, used, groups, tables, font)]
        if not worksheets:
            raise ValueError("Нет таблиц для PlotBook.")
        digest = sha256()
        for s in worksheets:
            digest.update(_encode([s["name"], s["meta"], s["cells"]]))
        pages = list(_pages(groups, header["project"], font))
        manifest = dict(header, data_sha256=digest.hexdigest(), worksheets=len(worksheets),
                        tables=tables, pages=len(pages), charts=sum(len(s["charts"]) for s in worksheets))
        covers, notes = overview(manifest, pages)
        worksheets[:0] = [s for cover in covers for s in _worksheets(db, cover, used, groups, tables, font)]
        body = _encode(dict(sheets=worksheets, ablate=manifest, compositions=pages, notes=notes))
        digest = sha256(body).hexdigest()
        db.execute("INSERT INTO history VALUES (1,'new',?,?)", (digest, body))
        db.execute("INSERT INTO refs SELECT 1,key FROM blocks")
        db.commit()
    # The history digest also covers the content-addressed blocks. Only this
    # receipt crosses the in-memory Core boundary for file-backed exports.
    return digest.encode("ascii")
