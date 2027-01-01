"""Write a small, dependency-free XLSX workbook from tables of values."""

import math
import re
from collections.abc import Iterable
from io import BytesIO
from shutil import copyfileobj
from tempfile import SpooledTemporaryFile
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZIP_DEFLATED, ZipFile
from .typography import FONT


_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG = "http://schemas.openxmlformats.org/package/2006"
_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml"
_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")

_STYLES = f"""<styleSheet xmlns="{_MAIN}">
<fonts count="2">
  <font><sz val="11"/><name val="{FONT}"/></font>
  <font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="{FONT}"/></font>
</fonts>
<fills count="4">
  <fill><patternFill patternType="none"/></fill>
  <fill><patternFill patternType="gray125"/></fill>
  <fill><patternFill patternType="solid"><fgColor rgb="FF154458"/></patternFill></fill>
  <fill><patternFill patternType="solid"><fgColor rgb="FFEDF6F7"/></patternFill></fill>
</fills>
<borders count="1"><border/></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="3">
  <xf xfId="0" numFmtId="0" fontId="0" fillId="0" borderId="0"/>
  <xf xfId="0" numFmtId="0" fontId="1" fillId="2" borderId="0" applyFont="1" applyFill="1" applyAlignment="1">
    <alignment vertical="center"/>
  </xf>
  <xf xfId="0" numFmtId="0" fontId="0" fillId="3" borderId="0" applyFill="1"/>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


def _column(n: int) -> str:
    letters = ""
    while n:
        n, digit = divmod(n - 1, 26)
        letters = chr(65 + digit) + letters
    return letters


def _cell(ref, value, style):
    tag = f'<c r="{ref}" s="{style}"'
    if value is None:
        return tag + "/>"
    if isinstance(value, bool):
        return tag + f' t="b"><v>{int(value)}</v></c>'
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            raise ValueError(f"Недопустимое число в ячейке {ref}.")
        return tag + f"><v>{value}</v></c>"
    if not isinstance(value, str) or len(value) > 32767 or _INVALID.search(value):
        raise ValueError(f"Недопустимый текст в ячейке {ref}.")
    # Inline strings keep sample names starting with '=' literal.
    text = escape(value).replace("\r", "&#13;")
    return tag + f' t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'


def _sheet(book, path, rows):
    # Widths and dimensions precede the cells in XML. Stage one sheet at a
    # time so long profile generators can be consumed once with bounded RAM.
    columns = []
    with SpooledTemporaryFile(max_size=4 << 20) as data:
        for n, row in enumerate(rows, 1):
            if n == 1:
                if not 1 <= len(row) <= 16384:
                    raise ValueError("Для листа Excel нужно от 1 до 16 384 столбцов.")
                columns = [_column(i + 1) for i in range(len(row))]
                widths = [12] * len(row)
            if n > 1048576:
                raise ValueError("Лист Excel вмещает до 1 048 576 строк вместе с шапкой.")
            if len(row) > len(columns):
                raise ValueError(f"В строке {n} больше ячеек, чем в шапке.")
            style = 1 if n == 1 else 2 if n % 2 else 0
            attrs = ' ht="24" customHeight="1"' if n == 1 else ""
            cells = []
            for i, value in enumerate(row):
                cells.append(_cell(f"{columns[i]}{n}", value, style))
                width = len(str(value)) + (6 if n == 1 else 2)
                widths[i] = max(widths[i], min(width, 56))
            data.write(f'<row r="{n}"{attrs}>{"".join(cells)}</row>'.encode())
        if not columns:
            raise ValueError("Лист Excel должен содержать шапку.")
        area = f"A1:{columns[-1]}{n}"
        cols = "".join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>'
                       for i, w in enumerate(widths, 1))
        with book.open(path, "w") as xml:
            xml.write(f"""<worksheet xmlns="{_MAIN}">
<dimension ref="{area}"/>
<sheetViews><sheetView workbookViewId="0">
<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>
</sheetView></sheetViews><cols>{cols}</cols><sheetData>""".encode())
            data.seek(0)
            copyfileobj(data, xml)
            xml.write(f'</sheetData><autoFilter ref="{area}"/></worksheet>'.encode())


def xlsx(sheets: dict[str, Iterable[list]]) -> bytes:
    """Return a workbook. Each table starts with its single header row."""
    if not sheets or len({name.casefold() for name in sheets}) != len(sheets):
        raise ValueError("Укажите хотя бы один лист и уникальные имена листов.")
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED, compresslevel=3) as book:
        links = [("styles", "styles", "styles.xml")]
        listing = []
        types = {"workbook.xml": "sheet.main", "styles.xml": "styles"}
        for i, (name, rows) in enumerate(sheets.items(), 1):
            if (not name.strip() or len(name) > 31 or _INVALID.search(name)
                    or re.search(r"[\\/:?*\[\]]|^'|'$", name)):
                raise ValueError(f"Некорректное имя листа Excel «{name}».")
            path = f"worksheets/sheet{i}.xml"
            _sheet(book, "xl/" + path, rows)
            types[path] = "worksheet"
            links.append((f"rId{i}", "worksheet", path))
            listing.append(f'<sheet name={quoteattr(name)} sheetId="{i}" r:id="rId{i}"/>')

        book.writestr("xl/styles.xml", _STYLES)
        book.writestr("xl/workbook.xml", f'<workbook xmlns="{_MAIN}" xmlns:r="{_REL}">'
                      f'<sheets>{"".join(listing)}</sheets></workbook>')
        for path, entries in [("_rels/.rels", [("rId1", "officeDocument", "xl/workbook.xml")]),
                              ("xl/_rels/workbook.xml.rels", links)]:
            rels = "".join(f'<Relationship Id="{key}" Type="{_REL}/{kind}" Target="{target}"/>'
                           for key, kind, target in entries)
            book.writestr(path, f'<Relationships xmlns="{_PKG}/relationships">{rels}</Relationships>')
        parts = "".join(f'<Override PartName="/xl/{path}" ContentType="{_MIME}.{kind}+xml"/>'
                        for path, kind in types.items())
        book.writestr("[Content_Types].xml", f'<Types xmlns="{_PKG}/content-types">'
                      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                      f'<Default Extension="xml" ContentType="application/xml"/>{parts}</Types>')
    return buffer.getvalue()
