"""An optional Core index for transient, reduced-detail series during navigation."""
import math


def _index(times, rows, positive):
    from scientific_core.data import TimeSeries
    series = TimeSeries(times, rows, cache_points=0)
    series.prepare_extrema(positive_only=positive)
    return series


class MotionPreview:
    """One immutable snapshot per data revision. No UI, timers or extra scheduler.

    prime() queues validation and indexing on Core. window() never waits
    for the index. Fall back to the ordinary display until it is ready.
    """
    def __init__(self, *, resource_group=None):
        self._group = resource_group
        self._worker = self._index = self._source = self._request = None
        self._revision = None
        self._log = False
        self.error = None

    @staticmethod
    def _identity(x, rows, log):
        # The source owns strong references until invalidate(), preventing id reuse.
        if type(x) is tuple and all(type(row) is tuple for row in rows.values()):
            return id(x), frozenset((k, id(row)) for k, row in rows.items()), log

    def prime(self, x, rows, log):
        if self._source is not None:
            return
        try:
            from scientific_core.data import TimeSeries
            from scientific_core.tasks import LatestPreview
        except ImportError:
            return
        if not hasattr(TimeSeries, "prepare_extrema"):
            return
        # The worker must not see an edit, mutable GUI container or widget.
        times = tuple(x)
        values = {name: tuple(row) for name, row in rows.items()}
        self._source = times, values
        self._revision = self._identity(x, rows, log)
        self._log = log
        if self._worker is None:
            self._worker = LatestPreview(resource_group=self._group)
        self._request = self._worker.request(lambda context: _index(times, values, log))
        self.poll()

    def poll(self):
        if self._worker is not None and self._worker.busy:
            result = self._worker.poll()
            if result is not None and result.request_id == self._request:
                self._index, self.error = result.value, result.error
        return self._index is not None

    def retain_if_equal(self, x, rows, log):
        """Selection and colour changes can reuse the immutable index, even
        when the shell reconstructs the arrays. Check in-place edits too.
        """
        if self._source is None:
            return
        revision = self._identity(x, rows, log)
        if revision is not None and self._revision is not None:
            if self._revision != revision:
                self.invalidate()
            return
        times, old = self._source
        if (self._log != log or old.keys() != rows.keys() or times != tuple(x)
                or any(old[k] != tuple(row) for k, row in rows.items())):
            self.invalidate()

    def window(self, limits, width, ratio=1.0, columns=1200):
        if not self.poll():
            return None
        # Consume original-coordinate windows, not a projected frame that
        # would require a second projection for custom Y scales and lanes.
        pixels = max(1, min(round(width * ratio / 4), columns // len(self._index.channels)))
        try:
            window = self._index.window(*limits, width=pixels, neighbors=True,
                                        positive_only=self._log)
        except (MemoryError, ValueError) as exc:
            self.error = str(exc)
            return None
        prepared = {}
        for name, line in window.curves.items():
            points, bounds = line.points, line.bounds or ()
            if self._log:
                points = tuple((pt[0], math.log10(pt[1])) if pt else None for pt in points)
                bounds = tuple(map(math.log10, bounds))
            prepared[name] = None, points, bounds
        return prepared

    def invalidate(self):
        if self._worker is not None:
            self._worker.cancel()
        if self._index is not None:
            self._index.close()
        self._source = self._revision = self._request = self._index = self.error = None

    def close(self):
        self.invalidate()
        if self._worker is not None:
            self._worker.close()
            self._worker = None
