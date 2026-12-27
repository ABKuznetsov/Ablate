"""Indexed acquisition columns in ACF. Keep exact JSON number types for SDK exports."""
from array import array
from collections import OrderedDict
from contextlib import contextmanager, ExitStack
from hashlib import sha256
import math
from itertools import pairwise
from operator import index
import re
import sys
from threading import RLock, local

from .public import encode

CHUNK = 8192
_BATCH = 16
_KEY = re.compile("[0-9a-f]{64}")


def store_vector(db, values):
    parts = []
    for start in range(0, len(values), CHUNK):
        section = values[start:start + CHUNK]
        numbers = array("d", section)
        if sys.byteorder != "little":
            numbers.byteswap()
        data = memoryview(numbers).cast("B")
        digest = sha256(data).digest()
        db.execute("INSERT OR IGNORE INTO blocks VALUES (?,?)", (digest, data))
        # Float64 is also the raw display representation. Preserve exact integers,
        # including those outside the range of consecutive float64 integers.
        if all(type(v) is int and float(v) == v for v in section):
            ints = "int"
        else:
            ints = [[i, v] for i, v in enumerate(section) if type(v) is int]
        parts.append([digest.hex(), ints])
    return [len(values), parts]


def describe(db, raw, digest, plots):
    traces = []
    for trace in raw["traces"]:
        traces.append({**trace, "time": store_vector(db, trace["time"]),
                       "channels": {k: store_vector(db, v) for k, v in trace["channels"].items()}})
    return {"layout": 1, "raw": {**raw, "traces": traces}, "digest": digest, "plots": plots}


class BlockError(ValueError):
    """Invalid acquisition data must not be handled as an unavailable calculation."""


class Columns:
    """Read-only acquisition index and a bounded LRU shared by time and signal vectors."""
    def __init__(self, source, descriptor):
        if descriptor["layout"] != 1 or not _KEY.fullmatch(descriptor["digest"]):
            raise ValueError("Некорректный индекс спектров.")
        self.source = source
        self.digest = descriptor["digest"]
        self.plots = descriptor["plots"]
        self.raw = descriptor["raw"]
        self._blocks = OrderedDict()
        self._decoded = OrderedDict()
        self._local = local()
        self._lock = RLock()
        self.reads = 0
        for tr in self.raw["traces"]:
            tr["time"] = Vector(self, tr["time"], clock=True)
            tr["channels"] = {k: Vector(self, v) for k, v in tr["channels"].items()}
        if len(self.plots) != len(self.raw["traces"]) or not all(
                type(row) is list and 0 < len(row) < 90 and
                all(type(v) in (int, float) and math.isfinite(v) for v in row) for row in self.plots):
            raise ValueError("Повреждены миниатюры спектров.")

    @contextmanager
    def reader(self):
        from .project_store import database
        db = getattr(self._local, "db", None)
        if db is not None:
            yield db
        else:
            with database(self.source) as db:
                self._local.db = db
                try:
                    yield db
                finally:
                    self._local.db = None

    def _fetch(self, db, missing):
        # Bound each query to 1 MiB, even for malformed block descriptors.
        from .project_store import read_blocks
        rows = read_blocks(db, missing, CHUNK * 8)
        for digest, size in missing.items():
            data = rows.get(digest)
            if type(data) is not bytes or len(data) != size * 8 or sha256(data).digest() != digest:
                raise BlockError("Не удалось проверить блок исходного спектра.")
            if sys.byteorder == "little":
                values = memoryview(data).cast("d")
            else:
                values = array("d", data)
                values.byteswap()
            if not all(abs(v) < 1e30 for v in values):
                raise BlockError("Недопустимые значения в спектре.")
            with self._lock:
                self.reads += 1
                self._blocks[digest.hex()] = values
                while len(self._blocks) > 256:
                    self._blocks.popitem(last=False)
            rows[digest] = values
        return rows

    def block(self, key, size):
        with self._lock:
            values = self._blocks.get(key)
            if values is not None:
                if len(values) != size:
                    raise BlockError("Неверная длина блока.")
                self._blocks.move_to_end(key)
                return values
        with self.reader() as db:
            digest = bytes.fromhex(key)
            return self._fetch(db, {digest: size})[digest]

    def payload(self):
        with self.reader():
            data = encode(self.raw)
        if sha256(data).hexdigest() != self.digest:
            raise ValueError("Контрольная сумма исходных спектров не совпадает.")
        return data


class Vector(list):
    """JSON-compatible, immutable sequence. Slice access decodes only intersecting blocks."""
    def __init__(self, owner, spec, *, clock=False):
        self.owner, self.clock = owner, clock
        self._id = object()
        self.size, self.parts = spec
        if type(self.size) is not int or self.size < 4 or len(self.parts) != (self.size + CHUNK - 1) // CHUNK:
            raise ValueError("Неверная длина спектра.")
        for key, ints in self.parts:
            if not _KEY.fullmatch(key) or (ints != "int" and type(ints) is not list):
                raise ValueError("Неверное описание спектра.")

    def __len__(self):
        return self.size

    def _section(self, n):
        key, ints = self.parts[n]
        length = min(self.size - n * CHUNK, CHUNK)
        if ints or self.clock:
            with self.owner._lock:
                decoded = self.owner._decoded
                if (self._id, n) in decoded:
                    decoded.move_to_end((self._id, n))
                    return decoded[self._id, n]
        values = self.owner.block(key, length)
        if len(values) != length:
            raise BlockError("Неверная длина блока.")
        if ints == "int":
            if not all(v.is_integer() for v in values):
                raise BlockError("Неверный тип отсчёта.")
            values = list(map(int, values))
        elif ints:
            values = list(values)
            for i, v in ints:
                if type(v) is not int or type(i) is not int or not 0 <= i < length or float(v) != values[i]:
                    raise BlockError("Некорректный отсчёт.")
                values[i] = v
        if self.clock:
            if any(a >= b for a, b in pairwise(values)):
                raise BlockError("Время должно строго возрастать.")
            if n and self.owner.block(self.parts[n-1][0], CHUNK)[-1] >= values[0]:
                raise BlockError("Нарушен порядок временных блоков.")
        if ints or self.clock:
            with self.owner._lock:
                decoded[self._id, n] = values
                while len(decoded) > 64:
                    decoded.popitem(last=False)
        return values

    def _range(self, lo, hi, stack):
        db = None
        out = []
        first, stop = lo // CHUNK, (hi + CHUNK - 1) // CHUNK
        for start in range(first, stop, _BATCH):
            indices = range(start, min(stop, start + _BATCH))
            with self.owner._lock:
                missing = {bytes.fromhex(self.parts[n][0]): min(self.size - n * CHUNK, CHUNK)
                           for n in indices if self.parts[n][0] not in self.owner._blocks
                           and (self._id, n) not in self.owner._decoded}
            if missing:
                # Open lazily so a cached range never touches SQLite.
                if db is None:
                    db = stack.enter_context(self.owner.reader())
                self.owner._fetch(db, missing)
            for n in indices:
                section = self._section(n)
                left, right = max(0, lo - n * CHUNK), hi - n * CHUNK
                out.extend(section if not left and right >= len(section) else section[left:right])
        return out

    def __iter__(self):
        for n in range(len(self.parts)):
            yield from self._section(n)

    def __getitem__(self, item):
        if isinstance(item, slice):
            lo, hi, step = item.indices(self.size)
            if step != 1:
                return [self[i] for i in range(lo, hi, step)]
            if lo >= hi:
                return []
            if lo // CHUNK == (hi - 1) // CHUNK:
                n, offset = divmod(lo, CHUNK)
                part = self._section(n)[offset:offset + hi-lo]
                return part if isinstance(part, list) else list(part)
            with ExitStack() as stack:
                return self._range(lo, hi, stack)
        i = index(item)
        if i < 0:
            i += self.size
        if not 0 <= i < self.size:
            raise IndexError(i)
        n, offset = divmod(i, CHUNK)
        return self._section(n)[offset]

    def __eq__(self, other):
        return self is other or (isinstance(other, list) and len(self) == len(other)
                                 and all(a is b or a == b for a, b in zip(self, other)))

    def __ne__(self, other):
        return not self == other

    def __contains__(self, v):
        return any(x == v for x in self)

    def __reversed__(self):
        for n in reversed(range(len(self.parts))):
            yield from reversed(self._section(n))

    def index(self, value, start=0, stop=sys.maxsize, /):
        lo, hi, _ = slice(index(start), index(stop)).indices(self.size)
        while lo < hi:
            n, offset = divmod(lo, CHUNK)
            section = self._section(n)
            for i in range(offset, min(len(section), hi - n * CHUNK)):
                if section[i] == value:
                    return n * CHUNK + i
            lo = (n + 1) * CHUNK
        raise ValueError(f"{value!r} is not in list")

    def count(self, value):
        return sum(v == value for v in self)

    def __mul__(self, n):
        return list(self)*n

    __rmul__ = __mul__

    def copy(self):
        return list(self)

    def __deepcopy__(self, memo):
        return list(self)

    def __add__(self, other):
        return list(self) + other

    def __radd__(self, other):
        return other + list(self)

    def _readonly(self, *args, **kwargs):
        raise TypeError("Исходные отсчёты доступны только для чтения.")

    append = extend = insert = clear = sort = reverse = pop = remove = _readonly
    __setitem__ = __delitem__ = __iadd__ = __imul__ = _readonly
