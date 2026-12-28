"""Portable M4 range indexes. Endpoints are implicit in each aligned block."""
from array import array
from bisect import bisect_left, bisect_right
from collections import OrderedDict
from concurrent.futures import CancelledError
from itertools import chain, pairwise
from math import ceil, isnan, log10
import sys
from threading import Lock

EMPTY = 0xffffffff
SPLIT = EMPTY - 1
BASE = 16
_TILE_BLOCKS = 32
_GEOMETRY_BYTES = 16 << 20
_BASE_SHIFT = BASE.bit_length() - 1


def strides(count):
    step = BASE
    while step <= count:
        yield step
        step *= 4


def levels(values):
    """Store positions, not drawing coordinates. Descend through any mixed gap."""
    if len(values) >= SPLIT:
        return
    previous = None
    for step in strides(len(values)):
        out = array("I")
        for left in range(0, len(values)-step+1, step):
            if previous is None:
                block = list(values[left:left+step])
                lo, hi = min(block), max(block)
                if any(map(isnan, block)):
                    pair = (EMPTY if all(map(isnan, block)) else SPLIT,) * 2
                else:
                    pair = left + block.index(lo), left + block.index(hi)
            else:
                offset = 8*(left//step)
                children = previous[offset:offset+8]
                if max(children) >= SPLIT:
                    pair = (EMPTY if min(children) == EMPTY else SPLIT,) * 2
                else:
                    pair = (min(children[::2], key=values.__getitem__),
                            max(children[1::2], key=values.__getitem__))
            out.extend(pair)
        previous = out
        if sys.byteorder != "little":
            out = array("I", out)
            out.byteswap()
        yield step, out.tobytes()


def _cover(first, edges, depth):
    """Split each pixel range into aligned index blocks and unaligned edges."""
    bins = []
    left = first
    for right in edges:
        aligned = (left + BASE - 1) & -BASE
        end = right & -BASE
        if not depth or aligned >= end:
            bins.append(((left, right, -1),))
        else:
            blocks = []
            if left < aligned:
                blocks.append((left, aligned, -1))
            while aligned < end:
                shift = (end - aligned).bit_length() - 1
                if aligned:
                    shift = min(shift, (aligned & -aligned).bit_length() - 1)
                level = min(depth - 1, (shift - _BASE_SHIFT) // 2)
                stop = aligned + (BASE << (2 * level))
                blocks.append((aligned, stop, level))
                aligned = stop
            if end < right:
                blocks.append((end, right, -1))
            bins.append(blocks)
        left = right
    return bins


def _raw_runs(values, left, right, positive):
    begin = -1
    for i in range(left, right):
        value = values[i]
        if isnan(value) or (positive and value <= 0):
            if begin >= 0:
                yield begin, low, high, i - 1
                begin = -1
        elif begin < 0:
            begin = low = high = i
            minimum = maximum = value
        else:
            if value < minimum:
                low, minimum = i, value
            if value > maximum:
                high, maximum = i, value
    if begin >= 0:
        yield begin, low, high, right - 1


def _runs(values, levels, blocks, positive):
    """Yield first, minimum, maximum and last indices of valid blocks in time order."""
    for left, right, level in blocks:
        if level < 0:
            yield from _raw_runs(values, left, right, positive)
            continue
        step, pairs = levels[level]
        offset = (left // step) * 2
        low, high = pairs[offset], pairs[offset + 1]
        if low == EMPTY:
            continue
        if low != SPLIT:
            if not positive or values[low] > 0:
                yield left, low, high, right - 1
                continue
            if values[high] <= 0:
                continue
        # A mixed gap or sign cannot be represented by one extrema pair.
        if level == 0:
            yield from _raw_runs(values, left, right, positive)
        else:
            child = step // 4
            children = ((start, start + child, level - 1) for start in range(left, right, child))
            yield from _runs(values, levels, children, positive)


class Pyramid:
    """Exact M4 for the visible bins with detail read at both partial edges."""
    def __init__(self, times, rows, log, *, geometry_limit=_GEOMETRY_BYTES):
        self.times, self.rows, self.log = times, rows, log
        self.index = {k: tuple(reversed(row.extrema)) for k, row in rows.items()}
        self._depth = min(map(len, self.index.values()), default=0)
        self.geometry_limit = geometry_limit
        self._geometry = OrderedDict()
        self._geometry_size = 0
        self._overview = None
        self._lock = Lock()
        self._closed = False

    def close(self):
        with self._lock:
            self._closed = True
            self._geometry.clear()
            self._geometry_size = 0
            self._overview = None

    def warm_overview(self, width, ratio):
        for row in self.rows.values():
            row.warm_pages()
        self.prepared(self.times[0], self.times[-1], width, ratio, preview=True)

    def _row(self, name, bins, first, stop, neighbors, cancelled=None):
        x, y = self.times, self.rows[name]._values
        levels = self.index[name]
        points = []
        ymin = ymax = None
        previous = None
        def valid(i):
            return 0 <= i < len(y) and not isnan(y[i]) and (not self.log or y[i] > 0)
        def point(i):
            return x[i], log10(y[i]) if self.log else y[i]

        def append_run(begin, low, high, end, minimum, maximum):
            nonlocal previous, ymin, ymax
            if previous is not None and begin > previous + 1:
                points.append(None)
            points.extend(point(i) for i in sorted({begin, low, high, end}))
            previous = end
            ymin = minimum if ymin is None else min(ymin, minimum)
            ymax = maximum if ymax is None else max(ymax, maximum)

        if neighbors and valid(first-1) and valid(first):
            points.append(point(first-1))
            previous = first - 1
        for n, blocks in enumerate(bins):
            if cancelled is not None and n % 32 == 0 and cancelled():
                raise CancelledError()
            begin = -1
            for left, low_i, high_i, right in _runs(y, levels, blocks, self.log):
                if begin >= 0 and left > end + 1:
                    append_run(begin, low, high, end, minimum, maximum)
                    begin = -1
                low_value, high_value = y[low_i], y[high_i]
                if begin < 0:
                    begin, low, high = left, low_i, high_i
                    minimum, maximum = low_value, high_value
                else:
                    if low_value < minimum:
                        low, minimum = low_i, low_value
                    if high_value > maximum:
                        high, maximum = high_i, high_value
                end = right
            if begin >= 0:
                append_run(begin, low, high, end, minimum, maximum)
        if neighbors and valid(stop-1) and valid(stop):
            points.append(point(stop))
        bounds = () if ymin is None else (ymin, ymax)
        return None, tuple(points), tuple(map(log10, bounds)) if self.log else bounds

    def _cached_geometry(self, key):
        if self.geometry_limit:
            with self._lock:
                if (cached := self._geometry.get(key)) is not None:
                    self._geometry.move_to_end(key)
                    return cached[0]

    def _cache_geometry(self, key, geometry, samples):
        cost = 192 + 128 * samples
        if cost <= self.geometry_limit:
            with self._lock:
                if not self._closed and key not in self._geometry:
                    while self._geometry_size + cost > self.geometry_limit:
                        _, (_, removed) = self._geometry.popitem(last=False)
                        self._geometry_size -= removed
                    self._geometry[key] = geometry, cost
                    self._geometry_size += cost

    def _tile(self, name, lo, hi, step):
        key = name, step, lo
        whole = hi - lo == _TILE_BLOCKS * step
        if whole and (cached := self._cached_geometry(key)) is not None:
            return cached
        edges = chain(range((lo // step + 1) * step, hi, step), (hi,))
        row = self._row(name, _cover(lo, edges, self._depth), lo, hi, False)
        if whole:
            self._cache_geometry(key, row, len(row[1]))
        return row

    def _preview_row(self, name, first, stop, step, neighbors, cancelled=None):
        values = self.rows[name]._values
        points, ranges = [], []

        def valid(i):
            return 0 <= i < len(values) and not isnan(values[i]) and (not self.log or values[i] > 0)

        def point(i):
            return self.times[i], log10(values[i]) if self.log else values[i]

        if neighbors and valid(first - 1) and valid(first):
            points.append(point(first - 1))
        span = step * _TILE_BLOCKS
        cuts = chain((first,), range((first // span + 1) * span, stop, span), (stop,))
        for lo, hi in pairwise(cuts):
            if cancelled is not None and cancelled():
                raise CancelledError()
            _, vertices, bounds = self._tile(name, lo, hi, step)
            if vertices:
                if points and not (valid(lo - 1) and valid(lo)):
                    points.append(None)
                points.extend(vertices)
                ranges.extend(bounds)
        if neighbors and valid(stop - 1) and valid(stop):
            points.append(point(stop))
        return None, tuple(points), (min(ranges), max(ranges)) if ranges else ()

    def prepared(self, start, end, width, ratio=1.0, *, neighbors=True, preview=False,
                 full_when_sparse=False, cancelled=None):
        if cancelled is not None and cancelled():
            raise CancelledError()
        pixels = max(1, ceil(width * ratio))
        x = self.times
        first, stop = bisect_left(x, start), bisect_right(x, end)
        count = stop - first
        if preview and count > 2 * pixels:
            step = next((s for s in strides(len(x)) if s * pixels >= count), 0)
            if step:
                return {name: self._preview_row(name, first, stop, step, neighbors, cancelled) for name in self.rows}

        full = full_when_sparse and count <= pixels
        overview = start == x[0] and end == x[-1] and not preview and not full
        if overview:
            with self._lock:
                if self._overview is not None and self._overview[0] == pixels:
                    return self._overview[1].copy()
        key = start, end, pixels, neighbors, full
        if not preview and not overview and (cached := self._cached_geometry(key)) is not None:
            return cached.copy()
        edges = []
        if full and count > 1:
            edges.extend(range(first + 1, stop))
        elif count > 1:
            span = end-start
            if count <= 2*pixels:
                previous = None
                for i in range(first, stop):
                    bucket = min(pixels-1, int((x[i]-start)/span*pixels))
                    if previous is not None and bucket != previous:
                        edges.append(i)
                    previous = bucket
            else:
                pos = first
                for k in range(1, pixels):
                    edge = start + span*(k/pixels)
                    j = bisect_left(x, edge, pos, stop)
                    if j > pos and j < stop:
                        edges.append(j)
                    pos = j
        if stop > first:
            edges.append(stop)
        bins = _cover(first, edges, self._depth)
        prepared = {key: self._row(key, bins, first, stop, neighbors, cancelled) for key in self.rows}
        if overview:
            with self._lock:
                if not self._closed:
                    self._overview = pixels, prepared.copy()
        elif not preview and self.geometry_limit:
            self._cache_geometry(key, prepared.copy(), sum(len(row[1]) for row in prepared.values()))
        return prepared
