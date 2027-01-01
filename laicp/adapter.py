"""Application facade for the LA-ICP-MS Public module and Scientific Core SDK."""
import json
from functools import lru_cache, partial
from io import BytesIO
from zipfile import ZipFile

from laicp.workload import run_batch, sample, shared_host

from . import calibration, public
from .auto_intervals import NO_MARGINS, validate_margins
from .execution import execute
from .runs import package


_SERIES = frozenset({"series_results", "series_signals", "series_sheet", "suggest_many",
                     "inspect_intervals", "drift", "analytics", "element_patterns",
                     "comparison_standard", "background_comparison", "iolite", "plotbook"})


def run(op, data, *, _graph=None, _report_stage=None, **params):
    compute = public.calculate if _report_stage is None else partial(public.calculate, report_stage=_report_stage)
    if _graph is not None and op in ("series_results", "series_sheet", "series_signals", "drift"):
        compute = _graph.calculate
        if not isinstance(data, bytes):
            data = _graph._source
    elif not isinstance(data, bytes) and op in (
            "profile", "full_signal", "trends", "drift", "drift_detail", "fft",
            "element_patterns", "comparison_standard", "overlap", "analytics", "validate_profiles",
            "explain_result", "result_readings", "origin_sheets", "plotbook", "figure",
            "profile_csv", "fft_csv", "csv", "drift_csv", "pairs_csv"):
        # Standalone exports consume indexed columns. A reproducible article
        # bundle still needs the entire acquisition in its Core checkpoint.
        columns = data

        def compute(_, params):
            from .analysis import Analysis
            with columns.reader():
                return public.calculate(b"", params, analysis=Analysis(columns.raw, params["settings"]),
                                        report_stage=_report_stage)

        data = bytes.fromhex(columns.digest)
    elif not isinstance(data, bytes):
        data = data.payload()
    operation = partial(execute, "laicp."+op, data, dict(op=op, api=public.API_VERSION, **params),
                        compute)
    return run_batch(operation, len(data)) if op in _SERIES else operation()


def read_trace(name, payload):
    return json.loads(run("read", payload, filename=name)[0])


def read_traces(files, *, checkpoint=None):
    """Bound live parse jobs and decode partial batches in acquisition order."""
    # Admission and checkpointing cost more than parsing a tiny CSV. Submit
    # contiguous blocks with similar input sizes instead of one grant per file.
    blocks = []
    size = 0
    for i, (_, data) in enumerate(files):
        if not blocks or size + len(data) > 2 * 1024**2:
            blocks.append([])
            size = 0
        blocks[-1].append(i)
        size += len(data)
    host = shared_host() if len(blocks) > 1 else None
    if host is not None:
        from scientific_core.runtime import current_execution
        try:
            current_execution()
        except RuntimeError:
            pass
        else:
            host = None  # The caller already owns an execution slot.
    if host is None:
        traces = []
        for name, data in files:
            if checkpoint:
                checkpoint()
            try:
                traces.append(read_trace(name, data))
            except ValueError as exc:
                raise ValueError(f"{name} · {exc}") from exc
        return traces

    from time import sleep
    from scientific_core.lifecycle import ResourceScope
    from scientific_core.resources import ResourceGroup, Resources
    from scientific_core.tasks import Status

    traces = [None] * len(files)
    pending = [None] * len(blocks)
    errors = {}

    def parse(block, context):
        rows = []
        for i in blocks[block]:
            context.checkpoint()
            name, data = files[i]
            try:
                rows.append((i, run("read", data, filename=name)[0]))
            except ValueError as exc:
                raise ValueError(f"{name} · {exc}") from exc
        return rows

    def store(context, index, encoded):
        # The receipt refers to the corresponding staging slot. It is
        # released on consumption and never enters the scientific history.
        pending[index] = encoded
        return b""

    def consume(context, batch):
        for row in batch:
            if row.status is not Status.SUCCEEDED:
                errors[row.index] = row.error or row.status.value
                continue
            encoded, pending[row.index] = pending[row.index], None
            for i, data in encoded:
                context.checkpoint()
                traces[i] = json.loads(data)
        return True

    largest = max(sum(len(files[i][1]) for i in block) for block in blocks)
    memory = 12 * largest + 3 * 65536
    capacity = min(8, len(blocks), max(1, host.limits.memory_bytes // (2 * memory)))
    with ResourceScope() as scope:
        group = ResourceGroup(host, scope, host.limits)
        from .recovery import decode
        recovered = decode(group, files, blocks, parse, memory)
        if recovered is not None:
            return recovered
        stream = group.task_stream(capacity=capacity, batch_size=min(2, capacity),
                                   receipt_bytes=1, store=store)
        processor = stream.processor(consume, request=Resources(slots=1, memory_bytes=memory))
        submitted = 0
        while True:
            sample()
            stop = min(submitted + stream.available, len(blocks))
            if stop > submitted:
                stream.submit_many((partial(parse, i) for i in range(submitted, stop)),
                                   seal=stop == len(blocks), memory_bytes=memory, workload="batch")
                submitted = stop
            if processor.poll():
                break
            sleep(.002)
    if errors:
        raise ValueError(errors[min(errors)])
    return traces


def read_iolite(files, title, kind, laser, speed, *, auto_mark=True):
    experiments = [name for name in files if name.casefold().endswith(".pxp")]
    if not experiments:
        if files:
            raise ValueError("В архиве есть только таблицы Iolite. Для обработки сигнала нужен файл PXP.")
        raise ValueError("В архиве нет файла PXP Iolite.")
    if len(experiments) != 1:
        raise ValueError("В архиве несколько экспериментов. Выберите один файл PXP.")
    experiment = experiments[0]
    # The SDK accepts one binary input. Keep the original bytes and record the
    # ordered member boundaries as parameters. An isolated PXP needs no framing.
    members = [(name, data) for name, data in files.items() if name != experiment]
    payload = b"".join([*(data for _, data in members), files[experiment]])
    result, _ = run("iolite", payload, filename=experiment, title=title, kind=kind, laser=laser, speed=speed,
                    members=[[name, len(data)] for name, data in members], auto_mark=auto_mark)
    return json.loads(result)


def inspect_intervals(records, level):
    """Detect spikes in existing windows without rerunning boundary detection."""
    return json.loads(run("inspect_intervals", public.encode(records), spike_level=level)[0])


def _margin_params(margins):
    values = validate_margins(margins)
    return {"margins": [list(pair) for pair in values]} if values != NO_MARGINS else {}


def automatic(trace, *, inspect_spikes=False, limit_spot=False, spike_level="normal", margins=NO_MARGINS):
    return json.loads(run("suggest", public.encode(trace), inspect_spikes=inspect_spikes,
                          limit_spot=limit_spot, spike_level=spike_level, **_margin_params(margins))[0])


def automatic_many(traces, *, inspect_spikes=False, limit_spots=(), spike_level="normal", margins=NO_MARGINS):
    """Run one Core task for the unique raw acquisitions in a selection."""
    return json.loads(run("suggest_many", public.encode(traces), inspect_spikes=inspect_spikes,
                          limit_spots=list(limit_spots), spike_level=spike_level, **_margin_params(margins))[0])


class CoreAnalysis:
    """Snapshot-bound calculations. Send only required inputs to per-view tasks."""
    def __init__(self, raw, settings, *, _payload=None):
        self.raw, self.settings = raw, settings
        self.cal, self.items = settings["cal"], settings["items"]
        self.standard, self.internal = self.cal["standard"], self.cal["internal"]
        self.known = self.cal["ppm"]
        self.reduction = settings.get("reduction", "ratio_means")
        self.references = calibration.references(self.cal)
        self.materials = calibration.materials(self.cal)
        self.internals = calibration.internals(self.cal)
        self._rows = self._summary = self._row_keys = None
        self._series_receipt = None
        self._timeline = None
        self.layers = self._layer_revision = None
        self._acquisition = _payload
        self.graph = None
        self._backgrounds = None
        self.overlays = {}
        self.preview = None
        # Browsing one measurement requests both results and trends. Keep
        # these separate from potentially large FFT and profile arrays.
        self._selected = lru_cache(maxsize=12)(self._calculate)
        self._summaries = lru_cache(maxsize=24)(self._calculate)
        self.full_signal = lru_cache(maxsize=3)(self._full_signal)
        self.series_signals = lru_cache(maxsize=2)(self._series_signals)
        self.last_run = None

    @property
    def _payload(self):
        source = self._acquisition
        return source.payload() if source is not None and not isinstance(source, bytes) else source

    def fork(self, settings):
        """Share only the same source and its immutable bytes, never revision-specific caches."""
        return CoreAnalysis(self.raw, settings, _payload=self._acquisition)

    def trace(self, i):
        return self.raw["traces"][self.items[i]["trace"]]

    def _calculate(self, op, i, channel=None, periods=0):
        if op in ("results", "trends") and self.items[i].get("unmarked"):
            return {}
        if op in ("results", "profile") and (self.settings.get("drift") or len(self.references) > 1
                or len(self.internals) > 1 or "reference_ids" in self.items[i]):
            if op == "results":
                if self._rows is None:
                    data, self.last_run = self.batch("series_results", 0, None, 0)
                    self._rows = json.loads(data)
                return self._rows[i]
            result, self.last_run = self.batch(op, i, channel, periods)
            return json.loads(result)
        cache = self.graph.cache if self.graph and op in ("trends", "results") else None
        if cache:
            if self._row_keys is None:
                self._row_keys = cache.rows(self)
            name = self._row_keys[i] + ("/trends" if op == "trends" else "")
            stored = cache.load((name,))
            if name in stored:
                return json.loads(stored[name])
        indices = [i]
        if self.standard is not None and self.standard != i:
            indices.append(self.standard)
        cal = {**self.cal, "standard": indices.index(self.standard) if self.standard is not None else None,
               "references": []}
        calibration.prune_library(cal)
        items = [dict(self.items[j], trace=k) for k, j in enumerate(indices)]
        for item in items:
            item.pop("reference_ids", None)
        raw = dict(demo=self.raw["demo"], traces=[self.trace(j) for j in indices])
        result, self.last_run = run(op, public.encode(raw), index=0, channel=channel, periods=periods,
                                    settings=dict(items=items, cal=cal, name=self.settings["name"], reduction=self.reduction))
        if cache:
            cache.remember(name, result)
        return json.loads(result)

    def preview_background(self, i, channels):
        """Only send one acquisition's requested channels for local CPS previews."""
        from .analysis import local_method
        item = self.items[i]
        if item.get("unmarked"):
            return {}
        drift = self.settings.get("drift", {})
        if (drift.get(item["kind"]) or item["kind"] == "spot" and drift.get("level_spots")
                or not all(local_method(item, c) for c in channels)):
            return self.results(i)
        trace = self.trace(i)
        data = dict(time=trace["time"], metadata=trace.get("metadata", {}),
                    channels={c: trace["channels"][c] for c in channels})
        result, self.last_run = run("local_background_preview", public.encode(data), item=item)
        return json.loads(result)

    def results(self, i):
        return self._summaries("results", i)

    def profile(self, i, periods=0):
        return self._selected("profile", i, None, periods)

    def _full_signal(self, i, periods=0, smooth=0):
        data, self.last_run = self.batch("full_signal", i, None, periods, smooth=smooth)
        return json.loads(data)

    def _series_signals(self, kind, smooth=0, periods=0, indices=None):
        data, self.last_run = self.batch("series_signals", 0, None, periods, kind=kind, smooth=smooth, indices=list(indices) if indices is not None else None)
        return json.loads(data)

    def fft(self, i, c):
        return self._selected("fft", i, c)

    def analytics(self, i, mode, options):
        data, checkpoint = self.batch("analytics", i, None, 0, mode=mode, options=options)
        return json.loads(data), checkpoint

    def trends(self, i):
        return self._summaries("trends", i)

    def background_fits(self):
        if self._backgrounds is not None:
            return self._backgrounds
        if self.graph is None:
            data, self.last_run = self.batch("trends", 0, None, 0, all_backgrounds=True)
            self._backgrounds = json.loads(data)
            return self._backgrounds
        # The dashed baseline is a separate layer. A local edit must not trigger
        # a fresh read of every isotope of every other measurement.
        cache = self.graph.cache
        if self._row_keys is None:
            self._row_keys = cache.rows(self)
        names = [row + "/background" for row in self._row_keys]
        stored = cache.load(names)
        needed = [i for i, name in enumerate(names) if name not in stored]
        if needed:
            data, self.last_run = self.batch("trends", 0, None, 0, all_backgrounds=True, indices=needed)
            for i, fits in zip(needed, json.loads(data), strict=True):
                stored[names[i]] = public.encode(fits)
                cache.remember(names[i], stored[names[i]])
        self._backgrounds = [json.loads(stored[name]) for name in names]
        return self._backgrounds

    def trend_summary(self):
        if self._summary is None:
            data, self.last_run = self.batch("drift", 0, None, 0, include_results=self._rows is None)
            self._summary = json.loads(data)
            if "results" in self._summary:
                self._rows = self._summary.pop("results")
        return self._summary

    def drift_detail(self, i, c):
        data, self.last_run = self.batch("drift_detail", i, c, 0)
        return json.loads(data)

    def timeline(self, keys):
        """Join each channel once per revision. Only segment labels and bounds are editable."""
        from .timeline import timeline
        if self._timeline is None:
            self._timeline = timeline(self, () if self.layers and self.layers.source else keys, freeze=True)
        t = self._timeline
        missing = [k for k in keys if k not in t["series"]]
        if self.layers and missing:
            t["series"].update(self.layers.raw(self, missing, len(t["x"])))
            missing = [k for k in missing if k not in t["series"]]
        if missing:
            t["series"].update(timeline(self, missing, freeze=True)["series"])
        if self.layers and self.layers.source is not None:
            # Hidden mapped channels can be reclaimed as soon as the plot lets go.
            t["series"] = {k: t["series"][k] for k in keys}
        return dict(x=t["x"], series={k: t["series"][k] for k in keys}, xlabel=t["xlabel"],
                    segments=[dict(s) for s in t["segments"]])

    def batch(self, op, i, c, periods, **params):
        if op == "iolite_xlsx":
            return run(op, public.encode(self.raw.get("iolite", {})))
        if self._acquisition is None:
            self._acquisition = public.encode(self.raw)
        # Only replay the canonical request on this acquisition. Preserve the
        # exact SDK checkpoint together with the bytes it certified.
        canonical = (op == "series_results" and self.graph is not None and
                     (i, c, periods) == (0, None, 0) and not params)
        if canonical:
            from hashlib import sha256
            key = sha256(public.encode(self.settings)).digest()
            cached = self._series_receipt
            if cached is not None and cached[0] == key:
                with self.graph.lock:
                    self.graph.executed = ()
                    self.graph.reused = self.graph.restored = tuple(range(len(self.items)))
                return cached[1]
        result = run(op, self._acquisition, _graph=self.graph, settings=self.settings, index=i, channel=c,
                     periods=periods, **params)
        if canonical and sum(map(len, result)) <= 64 << 20:
            self._series_receipt = key, result
        return result


def export_options(result_label, unit):
    """Keep the original SDK contract and provenance for unlabelled ppm exports."""
    options = {}
    if result_label:
        options["result_label"] = result_label
    if unit != "ppm":
        options["unit"] = unit
    return options


def article_package(session, i, c, spec, *, result_label=None, unit="ppm"):
    a = session.analysis
    periods = a.items[i].get("periods", 0)
    options = export_options(result_label, unit)
    result, run_checkpoint = a.batch("article", i, c, periods, figure=spec, **options)
    with ZipFile(BytesIO(result)) as z:
        artifacts = {name: z.read(name) for name in z.namelist()}
    artifacts["calculation.json"] = run_checkpoint
    if a is not session.analysis:
        raise ValueError("Проект изменился. Повторите экспорт.")
    return package(session.history, artifacts, dict(api=public.API_VERSION, index=i, channel=c,
                                                   periods=periods, figure=spec, **options))
