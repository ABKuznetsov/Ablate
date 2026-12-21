"""Portable M4 range indexes. Endpoints are implicit in each aligned block."""
from array import array
from bisect import bisect_left, bisect_right
from math import ceil, isnan, log10
import sys

EMPTY = 0xffffffff
SPLIT = EMPTY - 1
BASE = 16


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


class Pyramid:
    """Exact M4 for the visible bins with detail read at both partial edges."""
    def __init__(self, times, rows, log):
        self.times, self.rows, self.log = times, rows, log
        self.index = {k: row.extrema for k, row in rows.items()}

    def close(self):
        self.index.clear()

    def _bin(self, values, levels, lo, hi):
        i = lo
        while i < hi:
            for step, pairs in levels:
                if i % step or i + step > hi:
                    continue
                offset = (i // step)*2
                low, high = pairs[offset], pairs[offset+1]
                if low == SPLIT:
                    continue
                if low == EMPTY or (self.log and values[high] <= 0):
                    yield None
                elif self.log and values[low] <= 0:
                    continue
                else:
                    yield from sorted({i, low, high, i+step-1})
                i += step
                break
            else:
                v = values[i]
                yield None if isnan(v) or (self.log and v <= 0) else i
                i += 1

    def _row(self, name, edges, first, stop, neighbors):
        x, y = self.times, self.rows[name]._values
        levels = self.index[name]
        points = []
        ymin = ymax = None
        def valid(i):
            return 0 <= i < len(y) and not isnan(y[i]) and (not self.log or y[i] > 0)
        def point(i):
            return x[i], log10(y[i]) if self.log else y[i]
        if neighbors and valid(first-1) and valid(first):
            points.append(point(first-1))
        left = first
        gap = False
        for right in edges:
            begin = None
            for i in self._bin(y, levels, left, right):
                if i is not None:
                    if begin is None:
                        begin = low = high = i
                    end = i
                    if y[i] < y[low]:
                        low = i
                    if y[i] > y[high]:
                        high = i
                if i is None or i == right-1:
                    if begin is not None:
                        if gap and points:
                            points.append(None)
                        points.extend(point(k) for k in sorted({begin, low, high, end}))
                        ymin = y[low] if ymin is None else min(ymin, y[low])
                        ymax = y[high] if ymax is None else max(ymax, y[high])
                        begin = None
                    gap = i is None
            left = right
        if neighbors and valid(stop-1) and valid(stop):
            points.append(point(stop))
        bounds = () if ymin is None else (ymin, ymax)
        return None, tuple(points), tuple(map(log10, bounds)) if self.log else bounds

    def prepared(self, start, end, width, ratio=1.0, *, neighbors=True):
        pixels = max(1, ceil(width * ratio))
        x = self.times
        first, stop = bisect_left(x, start), bisect_right(x, end)
        edges = []
        if stop - first > 1:
            span = end-start
            if stop-first <= 2*pixels:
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
        return {key: self._row(key, edges, first, stop, neighbors) for key in self.rows}
