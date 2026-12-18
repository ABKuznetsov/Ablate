"""Local catalogues, independent of the GUI. Records are immutable and content addressed."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
import json
import os
import re
from pathlib import Path
import sqlite3

from .adapter import run
from .core_loader import ROOT
from .archive import read_archive
from .iolite import parse_tables
from .public import encode
from .standards import matched_key, reference_id, validate_record, value_info
from .notation import isotope, plain
from .standard_import import normalize_key


BUILTIN = ROOT / "laicp" / "data" / "standards.json"
MICROANALYSIS = BUILTIN.with_name("microanalysis.json")
GEOREM_URL = "https://georem.earth/sample_query_pref.asp"
CATALOGUES = {
    "usgs": "USGS",
    "jochum": "Jochum et al. (2011)",
    "chromite": "Хромиты",
    "uqac": "UQAC",
    "nim": "NIM China",
}


@dataclass(frozen=True)
class Entry:
    kind: str
    record: dict
    version: int = 1

    @property
    def uid(self):
        return reference_id(self.record)


def _compact(value):
    return re.sub(r"[\W_]", "", value.casefold())


def catalogue_item(entry, channels):
    """Provide shared search terms and coverage without modifying the source record."""
    doc = entry.record
    src = doc["source"]
    geo = "georem" in src.casefold()
    tags = {entry.kind, ""}
    if entry.kind == "user" or doc.get("category") == "user":
        tags.add("user")
        kind = "USER · проект" if entry.kind == "snapshot" else f"USER · v{entry.version}"
    else:
        kind = {"imported": "Импорт", "project": "Iolite", "iolite": "Iolite",
                "nist": "NIST", "snapshot": "Из проекта", **CATALOGUES}[entry.kind]
        if geo and entry.kind in ("project", "iolite", "imported") and not doc.get("based_on"):
            kind = "GeoReM"
        if entry.kind == "imported":
            kind += f" · v{entry.version}"
    if geo:
        tags.add("geo")
    if entry.kind == "project":
        tags.add("iolite")
    keys = set(doc["values"])
    elements = {key.rstrip("0123456789") for key in keys}
    name = _compact(doc["name"])
    alias = re.sub(r"nistsrm(?=[0-9])", "nist", name)
    text = " ".join((name, alias, _compact(src), _compact(plain(doc["matrix"])), _compact(kind)))
    missing = [c for c in channels if not matched_key(keys, c)]
    return kind, missing, (text, tags, keys, elements, len(channels) - len(missing))


def catalogue_query(search, kind, coverage, total, exact=False):
    search = search.strip()
    q = _compact(search)
    key = normalize_key(search)
    if not key and search.islower():
        key = normalize_key(re.sub("[a-z]+", lambda m: m[0].capitalize(), search))
    mass = bool(key and key[-1].isdigit())
    matrix = _compact(plain(search))

    def accepts(item):
        text, tags, keys, elements, count = item
        if mass:
            match = key in keys if exact else bool(matched_key(keys, key))
        elif key:
            match = key in elements
        else:
            match = q in text or matrix in text
        covered = (not coverage or coverage == "all" and count == total or coverage == "any" and count > 0
                   or coverage == "partial" and 0 < count < total or coverage == "none" and count == 0)
        return kind in tags and match and covered
    return mass, accepts


def preview_rows(record, channels):
    """Show the actual lookup for every channel, including unresolved measurements."""
    for channel in channels or record["values"]:
        key = matched_key(record["values"], channel)
        if not key:
            yield (isotope(channel), "—", "—", "—", "—"), ""
            continue
        info = value_info(record, key)
        error = str(record["uncertainty"].get(key, "—"))
        if error != "—" and info["unit"] and not error.endswith(info["unit"]):
            error += " " + info["unit"]
        origin = "\n".join(filter(None, (info["source"], info["revision"], info["uncertainty_type"])))
        status = info["status"] if info["status"] != "Not available" else "—"
        yield (isotope(channel), isotope(key), format(record["values"][key], ".12g"), error, status), origin


def read_data(name, data, kind=""):
    return json.loads(run("standards_read", data, filename=name, kind=kind)[0])


def match(record, channels):
    return json.loads(run("standard_match", encode(record), channels=list(channels))[0])


def read_file(path, pdf_text=None):
    path = Path(path)
    ext = path.suffix.casefold()
    if ext in (".rar", ".zip"):
        files = {k:v for k,v in read_archive(path).items() if "/standards/" in ("/"+k.casefold())}
        table = parse_tables(files).get("Стандарты")
        if not table:
            raise ValueError("В архиве нужна папка Standards с таблицами Iolite.")
        return read_data(path.name, encode(table), "iolite_rows")
    if path.stat().st_size > 32 << 20:
        raise ValueError("Размер файла превышает 32 МБ.")
    data = path.read_bytes()
    if ext == ".pdf":
        if pdf_text is None:
            raise ValueError("Для PDF нужен адаптер извлечения текста.")
        return read_data(path.name, pdf_text(data).encode(), "nist_text")
    docs = read_data(path.name, data)
    if path.resolve() in (BUILTIN.resolve(), MICROANALYSIS.resolve()):
        # Older bundled JSON predates per-value provenance. Only transcribe explicit
        # declarations from these curated cards, never from matching user file names.
        for doc in docs:
            if "value_info" in doc:
                continue
            source = doc["source"]
            if (doc["name"] in ("NIST SRM 610", "NIST SRM 612")
                    and source.startswith("NIST · Certificate of Analysis · ")
                    and "Таблица 1. Только сертифицированные значения" in doc["notes"]):
                from .nist import table_info
                doc["value_info"] = table_info(doc["name"][-3:], source[-10:], doc["values"])
            elif source == "Wang et al. · рекомендованные значения · 2023":
                doc["value_info"] = {
                    c: dict(status="Recommended", uncertainty_type="1 s", unit="µg/g")
                    for c in doc["values"] if not (doc["name"] == "16SW2-6" and c in ("Sc", "Ti"))}
            elif doc["name"] == "NIM-RM2720" and "расширенная неопределённость k = 2." in doc["notes"]:
                doc["value_info"] = {c: dict(uncertainty_type="U", unit="mg/kg", k=2)
                                     for c in doc["uncertainty"]}
    return docs


def default_library():
    root = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Sci" / "apps" / "ablate" / "data"
    return Path(os.environ.get("ABLATE_DATA_DIR", root)) / "standards.sqlite3"


class StandardLibrary:
    def __init__(self, path=None):
        self.path = Path(path) if path is not None else default_library()
        # The installed host can put shared data in ProgramData. User downloads
        # belong next to the user's settings, outside the replaceable Shell.
        if path is None:
            from launcher.fast_start import sci_root
            self.georem_dir = sci_root() / "apps" / "ablate" / "data" / "GeoReM"
        else:
            self.georem_dir = self.path.parent / "GeoReM"

    def georem_library(self):
        return StandardLibrary(self.georem_dir / "standards.sqlite3")

    @contextmanager
    def _db(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=3)) as db, db:
                db.execute("PRAGMA trusted_schema = OFF")
                db.execute("""CREATE TABLE IF NOT EXISTS materials (
                    id INTEGER PRIMARY KEY, digest TEXT NOT NULL UNIQUE,
                    category TEXT NOT NULL, label TEXT NOT NULL, revision INTEGER NOT NULL,
                    document TEXT NOT NULL, UNIQUE (category, label, revision))""")
                yield db
        except sqlite3.Error as exc:
            raise ValueError(f"Не удалось открыть библиотеку {self.path}. {exc}") from exc

    def entries(self, raw=None):
        entries = {}
        def add(kind, doc, version=1):
            entry = Entry(kind, validate_record(doc), version)
            if kind in {"nist", *CATALOGUES}:
                # Importing an identical document must not hide a built-in source.
                entries[entry.uid] = entry
            else:
                entries.setdefault(entry.uid, entry)
        for library in (self.georem_library(), self):
            if not library.path.is_file():
                continue
            with library._db() as db:
                for digest, category, version, data in db.execute(
                        "SELECT digest,category,revision,document FROM materials ORDER BY id DESC"):
                    doc = json.loads(data)
                    if reference_id(doc) != digest:
                        raise ValueError("Карточка эталона повреждена. Проверьте копию базы.")
                    add(category, doc, version)
        if raw and raw.get("iolite", {}).get("Стандарты"):
            for doc in read_data("Iolite", encode(raw["iolite"]["Стандарты"]), "iolite_rows"):
                add("project", doc)
        for doc in read_file(BUILTIN):
            add("nist" if doc["source"].startswith("NIST ·") else "iolite", doc)
        # Ship the additional compositions inside the Shell. A Shell-only upgrade
        # keeps the original host JSON and the project's existing calibration pins.
        from . import glass_matrix, reference_glasses
        for doc in reference_glasses.records():
            add("jochum", doc)
        for doc in read_file(MICROANALYSIS):
            key = doc["source"].split()[0].lower()
            add("chromite" if key == "wang" else key, doc)
            if key == "usgs" and (extended := glass_matrix.extend(doc)):
                add("usgs", extended)
        return list(entries.values())

    def _store(self, records, category):
        if not records:
            raise ValueError("Нет материалов для сохранения.")
        result = []
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            for rec in records:
                doc = validate_record(rec)
                kind = doc.get("category", category)
                digest = reference_id(doc)
                old = db.execute("SELECT category, revision FROM materials WHERE digest=?", (digest,)).fetchone()
                if old:
                    result.append(Entry(old[0], doc, old[1]))
                    continue
                label = doc["name"].casefold()
                version = db.execute("SELECT COALESCE(MAX(revision),0)+1 FROM materials "
                                     "WHERE category=? AND label=?", (kind, label)).fetchone()[0]
                db.execute("INSERT INTO materials(digest,category,label,revision,document) VALUES(?,?,?,?,?)",
                           (digest, kind, label, version, encode(doc).decode()))
                result.append(Entry(kind, doc, version))
        return result

    def add_imports(self, records):
        return self._store(records, "imported")

    def save_as(self, original, edited, name):
        data, _ = run("standard_copy", encode(dict(base=original, edited=edited)), name=name.strip())
        return self._store([json.loads(data)], "user")[0]
