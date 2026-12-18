"""Application facade for the LA-ICP-MS Public module and Scientific Core SDK."""
import json
from functools import lru_cache
from io import BytesIO
from zipfile import ZipFile

from . import calibration, public
from .execution import execute
from .runs import package


def run(op, data, **params):
    return execute("laicp."+op, data, dict(op=op, api=public.API_VERSION, **params), public.calculate)


def read_trace(name, payload):
    return json.loads(run("read", payload, filename=name)[0])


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


def automatic(trace, *, inspect_spikes=False, limit_spot=False, spike_level="normal"):
    return json.loads(run("suggest", public.encode(trace), inspect_spikes=inspect_spikes,
                          limit_spot=limit_spot, spike_level=spike_level)[0])


def automatic_many(traces, *, inspect_spikes=False, limit_spots=(), spike_level="normal"):
    """Run one Core task for the unique raw acquisitions in a selection."""
    return json.loads(run("suggest_many", public.encode(traces), inspect_spikes=inspect_spikes,
                          limit_spots=list(limit_spots), spike_level=spike_level)[0])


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
        self._rows = self._summary = None
        self._timeline = None
        self._payload = _payload
        self._backgrounds = None
        self.overlays = {}
        self.preview = None
        self._selected = lru_cache(maxsize=12)(self._calculate)
        self.full_signal = lru_cache(maxsize=3)(self._full_signal)
        self.series_signals = lru_cache(maxsize=2)(self._series_signals)
        self.last_run = None

    def fork(self, settings):
        """Share only the same source and its immutable bytes, never revision-specific caches."""
        return CoreAnalysis(self.raw, settings, _payload=self._payload)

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
        return self._selected("results", i)

    def profile(self, i, periods=0):
        return self._selected("profile", i, None, periods)

    def _full_signal(self, i, periods=0, smooth=0):
        data, self.last_run = self.batch("full_signal", i, None, periods, smooth=smooth)
        return json.loads(data)

    def _series_signals(self, kind, smooth=0, periods=0):
        data, self.last_run = self.batch("series_signals", 0, None, periods, kind=kind, smooth=smooth)
        return json.loads(data)

    def fft(self, i, c):
        return self._selected("fft", i, c)

    def analytics(self, i, mode, options):
        data, checkpoint = self.batch("analytics", i, None, 0, mode=mode, options=options)
        return json.loads(data), checkpoint

    def trends(self, i):
        return self._selected("trends", i)

    def background_fits(self):
        if self._backgrounds is None:
            data, self.last_run = self.batch("trends", 0, None, 0, all_backgrounds=True)
            self._backgrounds = json.loads(data)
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
            self._timeline = timeline(self, keys, freeze=True)
        t = self._timeline
        missing = [k for k in keys if k not in t["series"]]
        if missing:
            t["series"].update(timeline(self, missing, freeze=True)["series"])
        return dict(x=t["x"], series={k: t["series"][k] for k in keys}, xlabel=t["xlabel"],
                    segments=[dict(s) for s in t["segments"]])

    def batch(self, op, i, c, periods, **params):
        if op == "iolite_xlsx":
            return run(op, public.encode(self.raw.get("iolite", {})))
        if self._payload is None:
            self._payload = public.encode(self.raw)
        return run(op, self._payload, settings=self.settings, index=i, channel=c,
                   periods=periods, **params)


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
