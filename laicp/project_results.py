"""Optional, versioned result rows and requested reports. No engine-specific cache files."""
from collections import OrderedDict
from hashlib import sha256
import json
from threading import RLock

from . import public
from .project_store import database


# Bump on changes to the analytical algorithm or stored result schema.
METHOD = "ablate.reduction.1"
SCHEMA = 1
_LIMIT = 64 << 20


def _checksum(name, data):
    digest = sha256(name.encode())
    digest.update(data)
    return digest.digest()


def _read(db, name):
    row = db.execute("SELECT payload,digest FROM results WHERE name=? AND length(payload)<=?",
                     (name, _LIMIT)).fetchone()
    if not row or type(row[0]) is not bytes or _checksum(name, row[0]) != row[1]:
        return None
    return row[0]


class ResultCache:
    def __init__(self, raw_id, source):
        self.source = source if source and source.indexed else None
        self.prefix = f"{SCHEMA}/{METHOD}/{public.API_VERSION}/{raw_id}/"
        self._pending = OrderedDict()
        self._encoded_rows = set()
        self._size = 0
        self._lock = RLock()

    def rows(self, analysis):
        from .incremental import dependencies
        return self.row_names(dependencies(analysis))

    def row_names(self, keys):
        return [self.prefix + f"row/{i}/{key}" for i, key in enumerate(keys)]

    def current(self, analysis):
        return {row + suffix for row in self.rows(analysis) for suffix in ("", "/background", "/trends")}

    def report(self, settings):
        # The SDK canonicalizes dictionary keys before calling the calculation.
        from .incremental import _digest
        return self.prefix + "report/" + _digest(settings) + "/"

    def transient(self, name):
        with self._lock:
            return self._pending.get(name)

    def load(self, names, *, trusted=None):
        # A pending result has the same revision key as its persisted copy.
        # Read it first, without holding the memory lock during SQLite I/O.
        names = tuple(names)
        with self._lock:
            rows = {k: self._pending[k] for k in names if k in self._pending}
            # Only rows emitted by the current workflow can bypass JSON decoding.
            # SQLite data always follows the validating path.
            if trusted is not None:
                trusted.update(self._encoded_rows.intersection(rows))
        if len(rows) == len(names) or not self.source:
            return rows
        rows.update(self._disk_rows(k for k in names if k not in rows))
        return rows

    def _disk_rows(self, names):
        try:
            with database(self.source.source) as db:
                return {name: data for name in names if (data := _read(db, name)) is not None}
        except (ValueError, OSError, MemoryError):
            return {}

    def remember(self, name, data, *, encoded_row=False):
        if len(data) > _LIMIT:
            return
        with self._lock:
            self._size -= len(self._pending.pop(name, b""))
            self._pending[name] = data
            if encoded_row:
                self._encoded_rows.add(name)
            else:
                self._encoded_rows.discard(name)
            self._size += len(data)
            while self._size > _LIMIT:
                evicted, payload = self._pending.popitem(last=False)
                self._encoded_rows.discard(evicted)
                self._size -= len(payload)

    def write(self, db, analysis, *, full):
        rows = self.current(analysis)
        reports = self.report(analysis.settings)
        if full and self.source:
            try:
                with database(self.source.source) as old:
                    rows.update(n for n, in old.execute("SELECT name FROM results WHERE name GLOB ?", (reports+"*",)))
                    for name in rows:
                        data = _read(old, name)
                        if data is not None:
                            db.execute("INSERT INTO results VALUES (?,?,?)", (name, _checksum(name, data), data))
            except (OSError, ValueError, MemoryError):
                pass
        with self._lock:
            pending = {k: v for k, v in self._pending.items() if not k.startswith("transient/")}
        for name, data in pending.items():
            if full and name not in rows and not name.startswith(reports):
                continue
            db.execute("INSERT OR REPLACE INTO results VALUES (?,?,?)", (name, _checksum(name, data), data))
        return pending

    def saved(self, source, flushed):
        with self._lock:
            self.source = source
            for name, data in flushed.items():
                if self._pending.get(name) is data:
                    self._size -= len(self._pending.pop(name))
                    self._encoded_rows.discard(name)
