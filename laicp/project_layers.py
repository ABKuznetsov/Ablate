"""Single-file ACF with the canonical SDK checkpoint and disposable display columns."""
from array import array
from contextlib import contextmanager, nullcontext
from hashlib import sha256
from io import BytesIO
from itertools import islice
import json
import math
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory, TemporaryFile
from shutil import copyfileobj
from weakref import WeakValueDictionary, finalize

from laicp.display.motion import MappedSeries
from laicp.display.pyramid import levels, strides

from .public import API_VERSION, encode
from .project_store import StoredProject, database, read_blocks


_OPTIONAL = (OSError, EOFError, ValueError, KeyError, RuntimeError, MemoryError)
_COLUMN = re.compile(r"[A-Z][a-z]?[0-9]{0,3}\.f64")


_BLOCK = 256 << 10
_SIGNAL_VERSION = ("ablate.signals.1", API_VERSION)


def _insert(db, name, data, sizes):
    # Content addressing across revisions: shifts in one trace never move later ones.
    parts = bytearray()
    offset = 0
    for size in sizes:
        for start in range(offset, offset + size, _BLOCK):
            block = memoryview(data)[start:min(start + _BLOCK, offset + size)]
            key = sha256(block).digest()
            parts.extend(key)
            db.execute("INSERT INTO blocks VALUES (?,?) ON CONFLICT(digest) DO UPDATE "
                       "SET payload=excluded.payload WHERE payload!=excluded.payload", (key, block))
        offset += size
    if offset != len(data):
        raise ValueError("Неверная длина слоя серии.")
    digest = sha256(data).digest()
    db.execute("INSERT INTO layers VALUES (?,?,?,?) ON CONFLICT(name) DO UPDATE SET "
               "size=excluded.size,digest=excluded.digest,parts=excluded.parts "
               "WHERE size!=excluded.size OR digest!=excluded.digest OR parts!=excluded.parts",
               (name, offset, digest, parts))
    if name.startswith("layers/") and name.endswith(".f64") and sys.byteorder == "little":
        prefix = "m4/1/" + digest.hex() + "/"
        if db.execute("SELECT 1 FROM extrema WHERE name=?", (prefix+"16",)).fetchone():
            return
        for step, payload in levels(memoryview(data).cast("d")):
            key = prefix + str(step)
            db.execute("INSERT OR IGNORE INTO extrema VALUES (?,?,?)",
                       (key, sha256(key.encode()+payload).digest(), payload))


def _extrema(db, digest, count):
    if db is None or digest is None:
        return None
    result = []
    for step in strides(count):
        key = "m4/1/" + digest.hex() + "/" + str(step)
        row = db.execute("SELECT payload,digest FROM extrema WHERE name=? AND length(payload)=?",
                         (key, count//step*8)).fetchone()
        if not row or type(row[0]) is not bytes or sha256(key.encode()+row[0]).digest() != row[1]:
            return None
        result.append((step, memoryview(row[0]).cast("I")))
    return result[::-1]


class _Blocks:
    """Bounded reader for one column. Verify the assembled data before display."""
    def __init__(self, db, name, limit):
        row = db.execute("SELECT size,digest,parts FROM layers WHERE name=? AND size<=? "
                         "AND length(parts)<=?", (name, limit, 32 * (limit // 8 + 1))).fetchone()
        if not row:
            raise KeyError(name)
        self.size, self.expected, parts = row
        if not isinstance(parts, bytes) or len(parts) % 32 or type(self.size) is not int:
            raise ValueError("Invalid display layer")
        self.parts = self._parts(db, parts)
        self.digest = sha256()
        self.tail = b""
        self.remaining = self.size

    @staticmethod
    def _parts(db, parts):
        keys = (parts[i:i+32] for i in range(0, len(parts), 32))
        while batch := tuple(islice(keys, 16)):
            rows = read_blocks(db, tuple(dict.fromkeys(batch)), _BLOCK)
            for key in batch:
                data = rows.get(key)
                if type(data) is not bytes or not data:
                    raise ValueError("Missing layer block")
                yield memoryview(data)
            del rows

    def readinto(self, target):
        size = min(len(target), self.remaining)
        pos = 0
        while pos < size:
            if not self.tail:
                self.tail = next(self.parts, None)
                if self.tail is None:
                    raise ValueError("Missing layer block")
            n = min(size - pos, len(self.tail))
            target[pos:pos+n] = self.tail[:n]
            pos += n
            self.tail = self.tail[n:]
        self.digest.update(memoryview(target)[:size])
        self.remaining -= size
        return size

    def read(self, size=-1):
        result = bytearray(self.remaining if size < 0 else min(size, self.remaining))
        self.readinto(result)
        return result

    def verify(self):
        if self.remaining or self.tail or next(self.parts, None) or self.digest.digest() != self.expected:
            raise ValueError("Corrupt display layer")


def _pack(values):
    column = array("d", (math.nan if v is None else v for v in values))
    if sys.byteorder != "little":
        column.byteswap()
    return memoryview(column).cast("B")


def _raw(traces, key):
    for i, trace in enumerate(traces):
        if i:
            yield None
        if key in trace["channels"]:
            yield from trace["channels"][key]
        else:
            for _ in trace["time"]:
                yield None


class ProjectLayers:
    """Share raw columns across edits. Only exact processing revisions can share a view."""
    def __init__(self, analysis, source=None):
        self.source = source
        self._raw_id = analysis.graph._source.hex()
        self._live = WeakValueDictionary()
        self._scratch = None
        self._pending = {}
        self._segments = {}
        self.last_calculated = ()
        self._cached_signals = set()
        self.results = analysis.graph.cache
        self._flushed = {}

    def _root(self, analysis):
        ids = sorted({item["trace"] for item in analysis.items})
        return "layers/v1/" + sha256(encode([self._raw_id, ids])).hexdigest() + "/"

    def _revision(self, analysis):
        # Display transformations are versioned independently of the SDK checkpoint.
        if analysis._layer_revision is None:
            revision = sha256(encode([_SIGNAL_VERSION, analysis.settings])).hexdigest()
            analysis._layer_revision = self._root(analysis) + revision + "/"
        return analysis._layer_revision

    def stage(self, analysis, mode, smooth, periods, sources):
        key = sha256(encode([smooth, periods, sources])).hexdigest()
        stage = self._revision(analysis) + mode + "-" + key + "/"
        if len(self._segments) >= 8:
            self._segments.pop(next(iter(self._segments)))
        self._segments[stage] = self._parts(analysis, sources, mode, smooth, periods)
        self.last_calculated = ()
        return stage

    def _parts(self, analysis, sources, mode, smooth, periods):
        deps = self._dependencies(analysis)
        method = sha256(encode([mode, smooth, periods])).hexdigest()
        return [(i, len(analysis.trace(i)["time"]), deps[i] + method + "/") for i in sources]

    def remember_signal(self, analysis, i, keys, mode, smooth, periods, full):
        """The full-record Signal tab and Series use the same native sample grid."""
        if mode == "ratio":
            internal = full["internal"]
            if internal in full["gain_unavailable"] or not any(
                    (v or 0) > 0 for v in full["net"].get(internal, ())):
                return
        prefix = self._parts(analysis, [i], mode, smooth, periods)[0][2]
        self.remember(prefix, {k: full[mode][k] for k in keys}, [])

    def signal_rows(self, analysis, sources, key, mode, smooth=0, periods=0):
        """Read an arbitrary subset for the gallery or an overlay, without a joined timeline."""
        parts = self._parts(analysis, sources, mode, smooth, periods)
        result = self._resolve(analysis, parts, (key,), mode, smooth, periods)
        rows = result["traces"]
        pending = set(self.last_calculated)
        for i, count, prefix in parts:
            if i in pending:
                line = rows[i].get(key)
                self.remember(prefix, {key: line if line is not None else [None]*count},
                              [i] if i in result["missing"] else [])
        return rows

    def _dependencies(self, analysis):
        from .incremental import dependencies
        return ["signals/" + sha256(encode([self._raw_id, _SIGNAL_VERSION, i, key])).hexdigest() + "/"
                for i, key in enumerate(dependencies(analysis))]

    def signals(self, analysis, stage, keys, mode, smooth, periods):
        """Resolve each contribution independently, then compute just the missing records."""
        return self._resolve(analysis, self._segments[stage], keys, mode, smooth, periods)

    def _resolve(self, analysis, segments, keys, mode, smooth, periods):
        hits = {}
        pending = []
        try:
            with (database(self.source.source) if self.source else nullcontext()) as db:
                for i, count, prefix in segments:
                    cached = self.processed(prefix, keys, count, [i], connection=db)
                    if cached is None:
                        pending.append(i)
                    else:
                        hits[i] = cached
                        self._cached_signals.update(prefix + k + ".f64" for k in keys)
                        self._cached_signals.add(prefix + "missing.json")
        except _OPTIONAL:
            pending = [i for i, _, _ in segments if i not in hits]
        self.last_calculated = tuple(pending)
        if pending:
            result = analysis.series_signals(mode, smooth, periods, tuple(pending))
            traces = list(result["traces"])
            missing = list(result["missing"])
        else:
            traces = [{} for _ in analysis.items]
            missing = []
        for i, (rows, skipped) in hits.items():
            traces[i] = rows
            missing.extend(skipped)
        return dict(traces=traces, missing=missing)

    @contextmanager
    def _read(self, name, limit, db=None):
        if name in self._pending:
            offset, length = self._pending[name]
            self._scratch.seek(offset)
            with BytesIO(self._scratch.read(length)) as data:
                yield data, length
        elif self.source is not None:
            with (nullcontext(db) if db is not None else database(self.source.source)) as conn:
                stream = _Blocks(conn, name, limit)
                yield stream, stream.size
                stream.verify()
        else:
            raise KeyError(name)

    def _column(self, name, count, db):
        if name in self._live:
            return self._live[name]
        if not count or sys.byteorder != "little":
            return None
        try:
            with self._read(name, count * 8, db) as (stream, size):
                if size != count * 8:
                    return None
                extrema = (_extrema(db, stream.expected, count) if self.source and self.source.indexed
                           and isinstance(stream, _Blocks) and name.startswith("layers/") else None)
                result = MappedSeries(stream, count, extrema)
            self._live[name] = result
            return result
        except _OPTIONAL:
            return None

    def raw(self, analysis, keys, count):
        if self.source is None:
            return {}
        prefix = self._root(analysis) + "raw/"
        try:
            with database(self.source.source) as db:
                return {k: row for k in keys if (row := self._column(prefix + k + ".f64", count, db)) is not None}
        except _OPTIONAL:
            return {}

    def processed(self, stage, keys, count, sources, *, connection=None):
        try:
            if stage + "missing.json" not in self._pending and self.source is None:
                return None
            own = self.source is not None and connection is None
            with (database(self.source.source) if own else nullcontext(connection)) as db:
                with self._read(stage + "missing.json", 16 + 16 * len(sources), db) as (data, _):
                    missing = json.loads(data.read())
                if type(missing) is not list or not all(type(i) is int and i in sources for i in missing):
                    return None
                rows = {k: self._column(stage + k + ".f64", count, db) for k in keys}
                return None if any(row is None for row in rows.values()) else (rows, missing)
        except (*_OPTIONAL, RecursionError):
            return None

    def remember(self, stage, rows, missing):
        """Stage only plotted columns. No project changes until an explicit save."""
        try:
            if self._scratch is None:
                self._scratch = TemporaryFile()
                self._cleanup = finalize(self, self._scratch.close)
            segments = self._segments.get(stage, ())
            for key in (*rows, None):
                name = stage + ("missing.json" if key is None else key + ".f64")
                if name not in self._pending:
                    data = encode(missing) if key is None else _pack(rows[key])
                    pos = self._scratch.seek(0, 2)
                    self._scratch.write(data)
                    self._pending[name] = pos, len(data)
                    if key is not None:
                        for i, count, prefix in segments:
                            if prefix + key + ".f64" not in self._cached_signals:
                                self._pending.setdefault(prefix + key + ".f64", (pos, count*8))
                            pos += (count+1)*8
            for i, count, prefix in segments:
                if prefix + "missing.json" not in self._cached_signals and prefix + "missing.json" not in self._pending:
                    data = encode([i] if i in missing else [])
                    pos = self._scratch.seek(0, 2)
                    self._scratch.write(data)
                    self._pending[prefix + "missing.json"] = pos, len(data)
        except (OSError, MemoryError, OverflowError):
            # Display caching must not block scientific work on a full disk.
            return

    def _write_layers(self, db, analysis, *, full):
        with (database(self.source.source) if full and self.source else nullcontext()) as old:
            self._copy_layers(db, analysis, full, old)

    def _copy_layers(self, db, analysis, full, old):
        traces = [analysis.raw["traces"][j] for j in sorted({v["trace"] for v in analysis.items})]
        sizes = [8 * (len(t["time"]) + (i > 0)) for i, t in enumerate(traces)]
        keys = sorted({k for t in traces for k in t["channels"]})
        raw = self._root(analysis) + "raw/"
        revision = self._revision(analysis)
        names = set(self._pending)
        deps = {prefix: len(analysis.trace(i)["time"])*8 for i, prefix in enumerate(self._dependencies(analysis))}
        if full and self.source is not None:
            try:
                names.update(n for n, in old.execute("SELECT name FROM layers WHERE name GLOB 'signals/*'"))
                names.update(n for n, in old.execute("SELECT name FROM layers WHERE name GLOB ?",
                                                     (revision + "*",)) if isinstance(n, str))
            except _OPTIONAL:
                pass
        for key in keys:
            name = raw + key + ".f64"
            if full or not db.execute("SELECT 1 FROM layers WHERE name=?", (name,)).fetchone():
                from .project_arrays import CHUNK
                split = []
                for n,t in enumerate(traces):
                    if n:
                        split.append(8)
                    size = len(t["time"])
                    split.extend(min(CHUNK, size-j)*8 for j in range(0, size, CHUNK))
                _insert(db, name, _pack(_raw(traces, key)), split)
        for name in sorted(names):
            if name.startswith("signals/"):
                prefix = name[:73]
                if prefix not in deps:
                    continue
                leaf = name[73:]
                if not re.fullmatch(r"[0-9a-f]{64}/(?:missing\.json|[A-Z][a-z]?[0-9]{0,3}\.f64)", leaf):
                    continue
                limit = 32 if name.endswith(".json") else deps[prefix]
                try:
                    with self._read(name, limit, old) as (stream, length):
                        data = stream.read()
                except _OPTIONAL:
                    continue
                _insert(db, name, data, [len(data)])
                continue
            if not name.startswith(revision):
                continue
            stage, _, leaf = name[len(revision):].partition("/")
            if not re.fullmatch(r"[a-z_]+-[0-9a-f]{64}", stage):
                continue
            if leaf != "missing.json" and not (_COLUMN.fullmatch(leaf) and leaf[:-4] in keys):
                continue
            limit = 16 + 16 * len(traces) if leaf == "missing.json" else sum(sizes)
            try:
                with self._read(name, limit, old) as (stream, length):
                    if leaf != "missing.json" and length != limit:
                        continue
                    data = stream.read()
            except _OPTIONAL:
                continue
            pieces = [v for i, size in enumerate(sizes) for v in ((8, size-8) if i else (size,))]
            _insert(db, name, data, [len(data)] if leaf == "missing.json" else pieces)

    def write(self, dest, analysis, history):
        with (history.columns.reader() if history.columns else nullcontext()):
            self._write_copy(dest, analysis, history)

    def _write_copy(self, dest, analysis, history):
        """Stream a standalone compact copy into the desktop's atomic file writer."""
        if not analysis.items:
            dest.write(history.dump())
            return
        with TemporaryDirectory() as folder:
            path = Path(folder) / "series.acf"
            with database(path, create=True) as db:
                from .analysis import sparkline
                from .project_arrays import describe
                plots = history.columns.plots if history.columns else [sparkline(t) for t in analysis.raw["traces"]]
                descriptor = describe(db, analysis.raw, self._raw_id, plots)
                checkpoint = history.with_raw(descriptor)
                StoredProject.create(db, checkpoint, int(history.revision))
                self._write_layers(db, analysis, full=True)
                self._flushed = self.results.write(db, analysis, full=True)
            with path.open("rb") as file:
                copyfileobj(file, dest, 1 << 20)

    def update(self, path, analysis, history):
        """Return False only for first save, migration from JSON, or Save As."""
        path = Path(path).absolute()
        if self.source is None or not self.source.indexed or self.source.source != path:
            return False
        with database(path, update=True) as db:
            updated = self.source.append(db, history)
            self._write_layers(db, analysis, full=False)
            self._flushed = self.results.write(db, analysis, full=False)
        self.source = updated
        self._clear_pending()
        return True

    def compact(self, analysis, history):
        """Retain raw dependencies and all scientific revisions, discard only rebuildable data."""
        from .history import History
        source = self.source
        if not source or not source.indexed or not isinstance(source.source, Path) or int(history.revision) != source.revision:
            raise ValueError("Сначала сохраните проект.")
        path = source.source
        before = path.stat().st_size
        with database(path, update=True, compact=True) as db:
            source.append(db, history)  # Check the head under the writer lock.
            if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise ValueError("Проверка целостности ACF не пройдена.")
            base = History.load(db.execute("SELECT checkpoint FROM base").fetchone()[0]).raw
            db.execute("CREATE TEMP TABLE keep (digest BLOB PRIMARY KEY) WITHOUT ROWID")
            # Include measurements even when the user removed their last interval.
            for trace in base["raw"]["traces"]:
                for _, parts in (trace["time"], *trace["channels"].values()):
                    db.executemany("INSERT OR IGNORE INTO keep VALUES (?)",
                                   ((bytes.fromhex(key),) for key, _ in parts))
            current = (self._root(analysis)+"raw/", self._revision(analysis))
            deps = set(self._dependencies(analysis))
            names = [n for n, in db.execute("SELECT name FROM layers")
                     if not n.startswith(current) and n[:73] not in deps]
            db.executemany("DELETE FROM layers WHERE name=?", ((n,) for n in names))
            for parts, in db.execute("SELECT parts FROM layers"):
                db.executemany("INSERT OR IGNORE INTO keep VALUES (?)",
                               ((parts[i:i+32],) for i in range(0, len(parts), 32)))
            if db.execute("SELECT digest FROM keep EXCEPT SELECT digest FROM blocks LIMIT 1").fetchone():
                raise ValueError("В проекте отсутствует блок данных.")
            db.execute("DELETE FROM blocks WHERE digest NOT IN (SELECT digest FROM keep)")
            db.execute("DELETE FROM extrema WHERE substr(name,6,64) NOT IN "
                       "(SELECT lower(hex(digest)) FROM layers WHERE name GLOB 'layers/*')")
            rows = self.results.current(analysis)
            prefix = self.results.report(analysis.settings)
            stale = [n for n, in db.execute("SELECT name FROM results") if n not in rows and not n.startswith(prefix)]
            db.executemany("DELETE FROM results WHERE name=?", ((n,) for n in stale))
        return before, path.stat().st_size

    def saved(self, path):
        self.source = StoredProject.bind(Path(path).absolute())
        self._clear_pending()

    def _clear_pending(self):
        self.results.saved(self.source, self._flushed)
        self._flushed = {}
        if self._scratch is not None:
            self._cleanup()
            self._scratch = None
        self._pending.clear()
        self._cached_signals.clear()
        self._segments.clear()
