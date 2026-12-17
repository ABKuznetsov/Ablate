"""Read literal reference-material tables from XLSX packages in memory."""

import math
import re
import zlib
from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from .iolite import _STANDARDS
from .series import require
from .workbook import _REL


_STRICT_REL = "http://purl.oclc.org/ooxml/officeDocument/relationships"
_LIMIT = "Слишком большая таблица стандартов XLSX."
_INVALID = "Повреждённая или неподдерживаемая книга XLSX."
_CELLS = 250_000
_COLUMNS = 512


class _Tree(ET.TreeBuilder):
    """Reject DTDs in the XML parser, independently of the document encoding."""

    def __init__(self):
        super().__init__()
        self.depth = self.nodes = 0

    def doctype(self, name, pubid, system):
        raise ValueError("Объявления DTD в XLSX запрещены.")

    def start(self, tag, attrs):
        self.depth += 1
        self.nodes += 1
        require(self.depth <= 32 and self.nodes <= 400_000 and len(attrs) <= 128, _LIMIT)
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)


def _xml(book, path, root):
    info = book.getinfo(path)
    require(info.file_size <= 16 << 20, _LIMIT)
    with book.open(info) as stream:
        tree = ET.parse(stream, parser=ET.XMLParser(target=_Tree())).getroot()
    require(tree.tag.rsplit("}", 1)[-1] == root, _INVALID)
    return tree


def _target(link):
    # Resolve workbook-relative and package-root references only inside this ZIP.
    target = link.attrib["Target"]
    path = target[1:] if target.startswith("/") else "xl/" + target
    require(link.get("TargetMode", "Internal") == "Internal" and path.startswith("xl/")
            and not re.search(r"[:\\?#\x00-\x1f]", path)
            and all(part not in ("", ".", "..") for part in path.split("/")),
            "Внешняя или недопустимая ссылка на данные XLSX.")
    return path


def _text(node):
    if node is None:
        return None
    # Phonetic annotations (rPh) are not part of the stored string.
    value = node.findtext("{*}t")
    if value is None:
        value = "".join(t.text or "" for t in node.findall("{*}r/{*}t"))
    require(len(value) <= 32767, _LIMIT)
    return value if value.strip() else None


def _cell(cell, shared):
    address = cell.get("r", "")
    require(cell.find("{*}f") is None,
            f"В ячейке {address} есть формула. Скопируйте таблицу и вставьте только значения.")
    kind = cell.get("t", "n")
    if kind == "inlineStr":
        return _text(cell.find("{*}is"))
    raw = cell.findtext("{*}v")
    if not raw or not raw.strip():
        return None
    require(len(raw) <= 32767, _LIMIT)
    if kind in ("str", "d", "e"):
        return raw
    raw = raw.strip()
    if kind == "s":
        require(raw.isdecimal() and len(raw) <= 9 and int(raw) < len(shared), _INVALID)
        return shared[int(raw)]
    if kind == "b":
        require(raw in ("0", "1"), _INVALID)
        return raw == "1"
    require(kind == "n" and len(raw) <= 64 and
            re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?", raw),
            f"Проверьте тип и значение ячейки {address}.")
    number = int(raw) if re.fullmatch(r"[+-]?\d+", raw) else float(raw)
    require(math.isfinite(number), f"Недопустимое число в ячейке {address}.")
    return number


def _table(sheet, shared, remaining):
    rows = []
    width = 0
    for row in sheet.iterfind("{*}sheetData/{*}row"):
        values = []
        column = 0
        for cell in row.iterfind("{*}c"):
            address = cell.get("r")
            if address is None:
                column += 1
            else:
                found = re.fullmatch(r"([A-Z]{1,3})[1-9]\d{0,6}", address)
                require(found, _INVALID)
                column = 0
                for letter in found[1]:
                    column = 26 * column + ord(letter) - 64
            value = _cell(cell, shared)
            if value is None:
                continue
            require(column <= _COLUMNS, _LIMIT)
            require(column > len(values), "Проверьте порядок и адреса ячеек XLSX.")
            values.extend([None] * (column - len(values) - 1))
            values.append(value)
        if values:
            width = max(width, len(values))
            require((len(rows) + 1) * width <= remaining, _LIMIT)
            rows.append(values)
    for row in rows:
        row.extend([None] * (width - len(row)))
    return rows


def _read(book, prefer_standards=True):
    entries = book.infolist()
    require(len(entries) <= 1024 and sum(e.file_size for e in entries) <= 64 << 20, _LIMIT)
    require(len({e.filename.casefold() for e in entries}) == len(entries), _INVALID)
    require(all(e.compress_type in (ZIP_STORED, ZIP_DEFLATED) and not e.flag_bits & 1 for e in entries),
            "Сохраните XLSX без пароля и с обычным сжатием.")
    workbook = _xml(book, "xl/workbook.xml", "workbook")
    rels = _xml(book, "xl/_rels/workbook.xml.rels", "Relationships")
    links = {r.attrib["Id"]: r for r in rels.findall("{*}Relationship")}
    require(len(links) == len(rels), _INVALID)
    sheets = {}
    for sheet in workbook.iterfind("{*}sheets/{*}sheet"):
        name = sheet.attrib["name"].strip()
        rel = sheet.get(f"{{{_REL}}}id") or sheet.get(f"{{{_STRICT_REL}}}id")
        link = links[rel]
        if link.attrib["Type"].endswith("/worksheet"):
            require(name and len(name) <= 31 and name not in sheets, _INVALID)
            sheets[name] = link
    require(len(sheets) <= 64, _LIMIT)
    preferred = {name: link for name, link in sheets.items()
                 if prefer_standards and name.casefold() in (_STANDARDS.casefold(), "standards")}
    shared = []
    for link in links.values():
        if link.attrib["Type"].endswith("/sharedStrings"):
            strings = _xml(book, _target(link), "sst")
            shared = [_text(s) for s in strings.iterfind("{*}si")]
            del strings
            break
    result, seen, remaining = {}, set(), _CELLS
    for name, link in (preferred or sheets).items():
        path = _target(link)
        require(path not in seen, _INVALID)
        seen.add(path)
        rows = _table(_xml(book, path, "worksheet"), shared, remaining)
        if rows:
            remaining -= len(rows) * len(rows[0])
            result[name] = rows
    require(result, "В книге XLSX нет непустых таблиц стандартов.")
    return result


def standard_sheets(payload: bytes, *, prefer_standards=True) -> dict[str, list[list]]:
    """Return each table with the first nonempty row as its header."""
    require(isinstance(payload, bytes), _INVALID)
    require(len(payload) <= 16 << 20, _LIMIT)
    try:
        with ZipFile(BytesIO(payload)) as book:
            return _read(book, prefer_standards)
    except (BadZipFile, ET.ParseError, EOFError, LookupError, OSError, RuntimeError,
            UnicodeError, zlib.error, OverflowError) as exc:
        raise ValueError(_INVALID) from exc
