"""Local GeoReM indexes and previews. Only confirmed records enter the library."""
from collections import defaultdict
from contextlib import closing, contextmanager
from datetime import datetime
import json
from pathlib import Path
import sqlite3

from .standards import reference_id, validate_record


def record_key(kind, record):
    if kind == "preferred":
        from .georem_preferred import preferred_key
        return preferred_key(record)
    from .georem_published import published_key
    return published_key(record)


def saved_records(kind, entries):
    result = defaultdict(list)
    for entry in entries:
        if entry.kind == "imported" and (key := record_key(kind, entry.record)):
            result[key].append(entry.record)
    return dict(result)


def _records(data):
    return [validate_record(doc) for doc in data]


class GeoCache:
    def __init__(self, directory):
        self.path = Path(directory) / "catalogue.sqlite3"

    @contextmanager
    def _open(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=3)) as db, db:
                db.execute("PRAGMA trusted_schema = OFF")
                db.execute("""CREATE TABLE IF NOT EXISTS cache (
                    kind TEXT NOT NULL, sample TEXT NOT NULL, day TEXT NOT NULL,
                    payload TEXT NOT NULL, PRIMARY KEY (kind,sample))""")
                yield db
        except (sqlite3.Error, OSError) as exc:
            raise ValueError(f"GeoReM · {exc}") from exc

    def _write(self, kind, payloads):
        date = datetime.now().date().isoformat()
        with self._open() as db:
            db.executemany("INSERT OR REPLACE INTO cache(kind,sample,day,payload) VALUES(?,?,?,?)",
                           [(kind, key, date, json.dumps(obj, ensure_ascii=False, allow_nan=False))
                            for key, obj in payloads.items()])
        return date

    def _read(self, kind, sample):
        if self.path.is_file():
            with self._open() as db:
                row = db.execute("SELECT payload,day FROM cache WHERE kind=? AND sample=?", (kind, sample)).fetchone()
            if row:
                return json.loads(row[0]), row[1]
        return None, ""

    def catalog(self, kind):
        data, date = self._read(kind, "")
        if not isinstance(data, dict) or not all(isinstance(k, str) and k and isinstance(v, str) and v
                                                 for k, v in data.items()):
            return {}, ""
        return data, date

    def save_catalog(self, kind, names):
        if not names:
            raise ValueError("GeoReM · Нет материалов.")
        return self._write(kind, {"": names})

    def available(self, kind):
        if not self.path.is_file():
            return set()
        with self._open() as db:
            return {r[0] for r in db.execute("SELECT sample FROM cache WHERE kind=? AND sample<>''", (kind,))}

    def preview(self, kind, key):
        data, _ = self._read(kind, key)
        if not data:
            return [], [], []
        records = _records(data["records"])
        if any(record_key(kind, doc) != key for doc in records):
            raise ValueError("GeoReM · Проверьте название материала.")
        return records, data["warnings"], data.get("aqueous", [])

    def save_previews(self, kind, names, records, warnings, aqueous=None):
        # A failed or incomplete refresh must never erase a working offline copy.
        by_name = defaultdict(dict)
        for doc in _records(records):
            key = record_key(kind, doc)
            if not key or key not in names:
                raise ValueError("GeoReM · Проверьте название материала.")
            by_name[key][reference_id(doc)] = doc
        aqueous = aqueous or {}
        if not aqueous.keys() <= names.keys():
            raise ValueError("GeoReM · Проверьте название материала.")
        if by_name or aqueous:
            self._write(kind, {k: {"records": list(by_name[k].values()), "aqueous": aqueous.get(k, []),
                                   "warnings": warnings if len(names) == 1 else []}
                               for k in set(by_name) | set(aqueous)})
