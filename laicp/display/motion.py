"""A Core time index for the display, independent of the number of visible traces."""
import math
import mmap
from bisect import bisect_left, bisect_right
from concurrent.futures import CancelledError, ThreadPoolExecutor
from functools import partial
from threading import Event

from laicp.workload import Worker, run_batch, shared_host
from laicp.display.pyramid import Pyramid


_MAP_THRESHOLD = 8 << 20
# Sealing is host I/O. It takes leases that outlive the indexing task.
# A managed CPU task cannot reserve these from inside its own grant.
_disk_writer = ThreadPoolExecutor(1, thread_name_prefix="ablate-seal")


class MappedSeries:
    """Read-only view of one native float64 display layer. NaN marks a gap."""
    def __init__(self, source, count, extrema=None):
        size = count * 8
        self._buffer = mmap.mmap(-1, size + sum(row.nbytes for _, row in extrema or ()))
        levels = []
        with memoryview(self._buffer) as buffer:
            with buffer[:size] as values:
                if source.readinto(values) != size:
                    raise ValueError("Incomplete samples in layer")
            offset = size
            for step, row in extrema or ():
                stop = offset + row.nbytes
                buffer[offset:stop] = row.cast("B")
                levels.append((step, buffer[offset:stop].toreadonly().cast("I")))
                offset = stop
        if source.read(1):
            raise ValueError("Unexpected samples in layer")
        self._values = memoryview(self._buffer)[:size].toreadonly().cast("d")
        self.extrema = tuple(levels) or None
        if any(math.isinf(v) for v in self._values):
            raise ValueError("Invalid samples in layer")

    def __len__(self):
        return len(self._values)

    def __getitem__(self, i):
        v = self._values[i]
        if isinstance(i, slice):
            return tuple(None if math.isnan(x) else x for x in v)
        return None if math.isnan(v) else v

    def __iter__(self):
        return (None if math.isnan(v) else v for v in self._values)

    def __eq__(self, other):
        if self is other:
            return True
        if not isinstance(other, (MappedSeries, tuple, list)):
            return NotImplemented
        return len(self) == len(other) and all(a == b for a, b in zip(self, other))

    def core_column(self):
        from scientific_core.data import NumericColumn
        return NumericColumn(len(self), lambda start, stop: self._buffer[start * 8:stop * 8])

    @property
    def mapped_bytes(self):
        return len(self._buffer)

    def warm_pages(self):
        # A stepped slice touches one byte per memory page of the data and its index.
        self._buffer[::mmap.PAGESIZE]


class _MappedIndex:
    """One bounded pool for long series. Keep read leases alive through the last paint."""
    def __init__(self, times, rows, positive, host):
        from array import array
        from contextlib import ExitStack
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from scientific_core.data import ArrayDescriptor, TimeSeries
        from scientific_core.lifecycle import ResourceScope
        from scientific_core.resources import ResourceGroup, Resources
        from scientific_core.transport.chunks import ChunkStore

        width = 8 * len(times)
        size = width * (1 + len(rows))
        with ExitStack() as stack:
            scope = stack.enter_context(ResourceScope())
            group = ResourceGroup(host, scope, host.limits)
            reader = group.disk_resolver(mmap_bytes=size, max_maps=len(rows)+1, max_block=width)
            cache = self.cache = group.data_cache(size)

            def column(values):
                if len(values) != len(times):
                    raise ValueError("Invalid column size")
                with TemporaryDirectory(prefix="ablate-plot-") as directory:
                    store = ChunkStore(Path(directory), max_block=width)
                    # Preserve Core's gap semantics. Never write these NaNs back to a project.
                    samples = array("d", (v if v is not None else math.nan for v in values))
                    sealed = reader.seal(store, store.write([samples.tobytes()]))
                desc = ArrayDescriptor(sealed.logical, (len(times),), "float64", 8)
                return stack.enter_context(cache.bind(reader, desc).acquire())

            with group.reserve(Resources(slots=1, memory_bytes=width * 4)):
                x = column(times)
                channels = {key: column(values) for key, values in rows.items()}

            def prepare():
                self.series = TimeSeries(x, channels, cache_points=0)
                stack.callback(self.series.close)
                self.series.prepare_extrema(positive_only=positive)

            run_batch(prepare, size)
            self._leases = stack.pop_all()

    def window(self, *args, **kwargs):
        return self.series.window(*args, **kwargs)

    def close(self):
        self._leases.close()


def _mapped_or_memory(times, rows, positive, host):
    try:
        return _MappedIndex(times, rows, positive, host)
    except (OSError, ImportError, AttributeError, MemoryError, RuntimeError, TypeError, ValueError):
        return run_batch(partial(_index, times, rows, positive), len(times) * (1 + len(rows)) * 8)


def _index(times, rows, positive):
    from scientific_core.data import TimeSeries
    columns = {k: v.core_column() if isinstance(v, MappedSeries) else v for k, v in rows.items()}
    series = TimeSeries(times, columns, cache_points=0)
    series.prepare_extrema(positive_only=positive)
    return series


def screen_curves(times, rows, log, width):
    prepared = screen_prepared(times, rows, log, width)
    if prepared is not None:
        return {key: row[1] for key, row in prepared.items()}


def screen_prepared(times, rows, log, width):
    """Keep the M4 bounds available to clients fitting the vertical axis."""
    if width is not None and rows and all(isinstance(row, MappedSeries) and row.extrema for row in rows.values()):
        return Pyramid(times, rows, log).prepared(times[0], times[-1], width, neighbors=False)
    try:
        from scientific_core.data import TimeSeries
    except ImportError:
        return None
    try:
        series = TimeSeries(times, rows, cache_points=0)
        try:
            window = series.window(times[0], times[-1], width=width, positive_only=log, aggregation="m4",
                                   max_points=2 * len(times) * len(rows))
            return _prepared(window, log)
        finally:
            series.close()
    except (MemoryError, TypeError, ValueError):
        return None


def _points(line, log):
    if not log:
        return line.points
    return tuple((pt[0], math.log10(pt[1])) if pt else None for pt in line.points)


def _prepared(window, log):
    prepared = {}
    for name, line in window.curves.items():
        bounds = line.bounds or ()
        prepared[name] = None, _points(line, log), tuple(map(math.log10, bounds)) if log else bounds
    return prepared


def _prefetch(times, rows, start, stop, limits, width, ratio, log):
    # A data edit may close the live index at any time. A bounded snapshot
    # lets a worker finish independently without locking the interactive view.
    from scientific_core.data import TimeSeries
    index = TimeSeries(times[start:stop], {k: v[start:stop] for k, v in rows.items()}, cache_points=0)
    try:
        return _prepared(index.window(*limits, width=width, pixel_ratio=ratio, neighbors=True,
                                      positive_only=log, aggregation="m4"), log)
    finally:
        index.close()


def _discard(job):
    if not job.cancelled() and job.exception() is None:
        job.result().close()


class MotionPreview:
    """One immutable snapshot per data revision. No UI, timers or extra scheduler.

    prime() queues validation and indexing on Core. window() never waits
    for the index. Fall back to the ordinary display until it is ready.
    """
    def __init__(self, *, resource_group=None, shared=False):
        self._shared = shared
        self._job = None
        self._preload = False
        self._preload_attempted = False
        self._preload_job = None
        self._preload_worker = None
        self._frame_worker = None
        self._frame_job = None
        self._group = resource_group
        self._worker = self._index = self._source = self._request = None
        self.generation = object()
        self._revision = None
        self._log = False
        self.error = None

    @staticmethod
    def _identity(x, rows, log):
        # The source owns strong references until invalidate(), preventing id reuse.
        if type(x) is tuple and all(type(row) in (tuple, MappedSeries) for row in rows.values()):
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
        values = {name: row if isinstance(row, MappedSeries) else tuple(row) for name, row in rows.items()}
        self._source = times, values
        self._revision = self._identity(x, rows, log)
        self._log = log
        if values and all(isinstance(row, MappedSeries) and row.extrema for row in values.values()):
            self._index = Pyramid(times, values, log)
            return
        if self._shared and shared_host() is not None:
            # Release CPU even when the viewport is stationary and Qt no
            # longer polls. Keep at most one running and one pending snapshot.
            if self._worker is None:
                self._worker = Worker("interactive")
            try:
                size = 8 * len(times) * (1 + len(values))
                host = shared_host()
                if (not any(isinstance(v, MappedSeries) for v in values.values())
                        and _MAP_THRESHOLD <= size <= min(host.limits.disk_bytes // 2, host.limits.memory_bytes // 8)
                        and len(values) + 2 < host.limits.files):
                    self._job = _disk_writer.submit(_mapped_or_memory, times, values, log, host)
                else:
                    self._job = self._worker.request(partial(_index, times, values, log), size)
            except MemoryError as error:
                self.error = str(error)
        else:
            if self._worker is None:
                self._worker = LatestPreview(resource_group=self._group)
            self._request = self._worker.request(lambda context: _index(times, values, log))
        self.poll()

    def poll(self):
        if isinstance(self._worker, Worker):
            if self._job is not None and self._job.done():
                job, self._job = self._job, None
                try:
                    self._index = job.result()
                except Exception as error:
                    self.error = str(error)
        elif self._worker is not None and self._worker.busy:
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

    def preview(self, limits, width, ratio=1.0):
        return self.window(limits, width, ratio, preview=True)

    def has_saved_index(self):
        return isinstance(self._index, Pyramid)

    def request_frame(self, limits, width, ratio, *, preview, render, rendered_bytes):
        """Prepare one saved series window and render it through the caller's detached target."""
        def finish(windows, cancelled):
            return render(windows[0], cancelled)

        return self.request_frames(((limits, width),), ratio, preview=preview, render=finish,
                                   rendered_bytes=rendered_bytes)

    def request_frames(self, windows, ratio, *, preview, render, rendered_bytes):
        """One detached render can reuse a saved frame and prepare only its new margins."""
        self.cancel_frame()
        index = self._index
        if not isinstance(index, Pyramid):
            return None
        if self._frame_worker is None:
            self._frame_worker = Worker("interactive")
        stop = Event()

        def work():
            prepared = [index.prepared(*limits, width, ratio, preview=preview,
                                       full_when_sparse=not preview, cancelled=stop.is_set)
                        for limits, width in windows]
            if stop.is_set():
                raise CancelledError()
            return render(prepared, stop.is_set)

        pixels = sum(math.ceil(width * ratio) for _, width in windows)
        memory = rendered_bytes + 4 * pixels * len(index.rows) * 128
        job = self._frame_worker.request(work, memory)
        self._frame_job = stop, job
        return job

    def cancel_frame(self):
        if self._frame_job is not None:
            stop, job = self._frame_job
            stop.set()
            job.cancel()
            self._frame_job = None

    def set_preload(self, enabled):
        if enabled != self._preload:
            self._preload_attempted = False
        self._preload = enabled
        if not enabled and self._preload_job is not None:
            self._preload_job.cancel()
            self._preload_job = None

    def _warm_series(self, width, ratio):
        if not self._preload or not self._shared or self._preload_attempted:
            return
        self._preload_attempted = True
        host = shared_host()
        if host is None:
            return
        index = self._index
        memory = sum(row.mapped_bytes for row in index.rows.values()) + 32 * len(index.times)
        memory += index.geometry_limit
        if memory > host.limits.memory_bytes // 8:
            return
        if self._preload_worker is None:
            self._preload_worker = Worker("batch")
        try:
            self._preload_job = self._preload_worker.request(partial(index.warm_overview, width, ratio), memory)
        except (MemoryError, RuntimeError):
            self._preload_job = None

    def window(self, limits, width, ratio=1.0, *, preview=False):
        if not self.poll():
            return None
        if isinstance(self._index, Pyramid):
            if not preview:
                self._warm_series(width, ratio)
            return self._index.prepared(*limits, width, ratio, preview=preview)
        # Give Core the actual viewport for each channel. M4 keeps the first,
        # last, minimum and maximum observations in their original order.
        # Older SDKs without M4 fall back to the full input samples.
        try:
            window = self._index.window(*limits, width=width, pixel_ratio=ratio, neighbors=True,
                                        positive_only=self._log, aggregation="m4")
        except (MemoryError, TypeError, ValueError) as exc:
            self.error = str(exc)
            return None
        return _prepared(window, self._log)

    def snapshot_job(self, limits, width, ratio):
        """Return bounded work for speculative rendering, or leave the live index in charge."""
        if not self._shared or self._source is None or not self.poll():
            return None
        times, rows = self._source
        start = max(0, bisect_left(times, limits[0]) - 1)
        stop = min(len(times), bisect_right(times, limits[1]) + 1)
        count = (stop - start) * len(rows)
        if not 2000 <= count <= 160_000:
            return None
        if isinstance(self._index, Pyramid):
            return partial(Pyramid(times, rows, self._log).prepared, *limits, width, ratio), count
        return partial(_prefetch, times, rows, start, stop, limits, width, ratio, self._log), count

    def invalidate(self):
        self.cancel_frame()
        self._preload_attempted = False
        if self._preload_job is not None:
            self._preload_job.cancel()
            self._preload_job = None
        if self._job is not None:
            job, self._job = self._job, None
            if not job.cancel():
                job.add_done_callback(_discard)
        elif self._worker is not None and not isinstance(self._worker, Worker):
            self._worker.cancel()
        if self._index is not None:
            self._index.close()
        self.generation = object()
        self._source = self._revision = self._request = self._index = self.error = None

    def close(self):
        self.invalidate()
        self._preload_worker = None
        self._frame_worker = None
        if self._worker is not None:
            if not isinstance(self._worker, Worker):
                self._worker.close()
            self._worker = None
