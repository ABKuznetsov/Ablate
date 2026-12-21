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
        self._size = 0
        self._lock = RLock()

    def rows(self, analysis):
        from .incremental import dependencies
        return [self.prefix + f"row/{i}/{key}" for i, key in enumerate(dependencies(analysis))]

    def current(self, analysis):
        return {row + suffix for row in self.rows(analysis) for suffix in ("", "/background", "/trends")}

    def report(self, settings):
        # The SDK canonicalizes dictionary keys before calling the calculation.
        from .incremental import _digest
        return self.prefix + "report/" + _digest(settings) + "/"

    def fits(self, names):
        with self._lock:
            rows = {k: self._pending[k] for k in names if k in self._pending}
        if len(rows) < len(names):
            rows.update(self.load(k for k in names if k not in rows))
        return rows

    def load(self, names):
        if not self.source:
            return {}
        try:
            with database(self.source.source) as db:
                return {name: data for name in names if (data := _read(db, name)) is not None}
        except (ValueError, OSError, MemoryError):
            return {}

    def remember(self, name, data):
        if len(data) > _LIMIT:
            return
        with self._lock:
            self._size -= len(self._pending.pop(name, b""))
            self._pending[name] = data
            self._size += len(data)
            while self._size > _LIMIT:
                self._size -= len(self._pending.popitem(last=False)[1])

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
            pending = dict(self._pending)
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
