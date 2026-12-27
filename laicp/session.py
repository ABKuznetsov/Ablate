"""One local workbench session, independent of the GUI and file dialogs."""

from copy import deepcopy
from pathlib import Path

from . import auto_spikes, blanks
from .analysis import Analysis, sparkline
from .adapter import (CoreAnalysis, automatic, automatic_many, export_options,
                      inspect_intervals, read_iolite, read_traces)
from .archive import read_archive
from .auto_intervals import NO_MARGINS
from .history import History
from .project_layers import ProjectLayers
from .project_store import restore
from .masks import validate_masks
from .series import demo_project, empty_project, new_project, require, set_intervals, validate, validate_raw


LOCKED_INTERVALS = ("Подтверждённые границы защищены. Снимите флажок «Защита принятых границ» "
                    "на вкладке «Интервалы» справа.")


def _interval_reports(columns, traces, limits, records, level, *, inspect=False, margins=NO_MARGINS, batch=None):
    """Bound JSON payloads by trace count and sample count. No GUI or session writes."""
    from contextlib import nullcontext

    def compute(*, checkpoint, progress):
        suggestions, spikes = [], []
        with columns.reader() if columns is not None else nullcontext():
            for source, output in ((traces, suggestions), (records, spikes)):
                start = 0
                while start < len(source):
                    checkpoint()
                    stop, samples = start, 0
                    while stop < min(start + 32, len(source)):
                        trace = source[stop] if source is traces else source[stop][0]
                        size = len(trace["time"]) * (1 + len(trace["channels"]))
                        if stop > start and samples + size > 250000:
                            break
                        samples += size
                        stop += 1
                    chunk = source[start:stop]
                    if source is traces:
                        result = automatic_many(chunk, inspect_spikes=inspect, spike_level=level, margins=margins,
                                                limit_spots=[j-start for j in range(start, stop) if j in limits])
                    else:
                        result = inspect_intervals(chunk, level)
                    checkpoint()
                    if len(result) != len(chunk):
                        raise ValueError("Неполный результат пакетной обработки.")
                    output.extend(result)
                    start = stop
                    progress(len(suggestions) + len(spikes))
        return suggestions, spikes

    if batch is not None:
        return batch(len(traces) + len(records), compute)
    return compute(checkpoint=lambda: None, progress=lambda count: None)


def _analyze(raw: dict, settings: dict, *, raw_bytes: bytes, check_raw: bool = False) -> CoreAnalysis:
    try:
        if check_raw:
            validate_raw(raw)
        validate(raw, settings)
        return CoreAnalysis(raw, settings, _payload=raw_bytes)
    except (TypeError, KeyError, IndexError, AttributeError) as error:
        raise ValueError("Некорректная структура проекта.") from error


class Session:
    """Read results from analysis. Start each edit with a copy from history.settings."""

    def __init__(self, history: History | None = None):
        self.last_auto_exclusions = 0
        self.lock_intervals = False
        self.limit_spots = False
        self.open(empty_project() if history is None else history)

    @classmethod
    def demo(cls):
        return cls(demo_project())

    def open(self, history: History, *, source=None) -> None:
        raw = history.columns.raw if history.columns else history.raw
        analysis = _analyze(raw, history.settings, raw_bytes=history.acquisition, check_raw=True)
        plots = history.columns.plots if history.columns else [sparkline(tr) for tr in raw["traces"]]
        self.raw = raw
        self.history = history
        self.plots = plots
        from .incremental import ResultGraph
        analysis.graph = ResultGraph(history.acquisition, source)
        analysis.layers = ProjectLayers(analysis, source)
        self.analysis = analysis

    def load(self, data: bytes) -> None:
        if type(data) is not bytes:
            raise ValueError("Ожидался файл проекта в виде байтов.")
        history, source = restore(data)
        self.open(history, source=source)

    def load_path(self, path) -> None:
        history, source = restore(Path(path).absolute())
        self.open(history, source=source)

    def write_project(self, stream) -> None:
        self.analysis.layers.write(stream, self.analysis, self.history)

    def save_project(self, path, writer):
        layers = self.analysis.layers
        if not layers.update(path, self.analysis, self.history):
            writer(path, self.write_project)
            if self.analysis.items:
                layers.saved(path)
                if self.history.columns:
                    self.history.columns.source = Path(path).absolute()

    def optimize_project(self):
        return self.analysis.layers.compact(self.analysis, self.history)

    def adopt_revision(self, analysis) -> None:
        """Keep session services when promoting a validated preview of this recording."""
        self.analysis._series_receipt = None
        analysis.graph = self.analysis.graph
        analysis.layers = self.analysis.layers
        # Integration edits leave the acquisition clock and raw columns untouched.
        old = self.analysis._timeline
        if (old is not None and analysis.settings.get("drift") == self.analysis.settings.get("drift")
                and [s["trace"] for s in analysis.items] == [s["trace"] for s in self.analysis.items]):
            segments = [dict(s, name=analysis.items[s["index"]]["name"]) for s in old["segments"]]
            analysis._timeline = dict(old, segments=segments, series=old["series"].copy())
        self.analysis = analysis

    def import_iolite(self, path: Path, kind: str = "auto",
                      laser: float | None = None, speed: float | None = None, *, auto_mark=True, gases=None) -> None:
        path = Path(path)
        files = {path.name: path.read_bytes()} if path.suffix.casefold() == ".pxp" else read_archive(path)
        result = read_iolite(files, path.stem, kind, laser, speed, auto_mark=auto_mark)
        from .gases import store as store_gases
        store_gases(result["settings"], gases)
        self.open(History(result["raw"], result["settings"]))

    def import_recording(self, recording, name, kind="spot"):
        self.open(new_project([recording.trace(name)], kind, auto_mark=False))

    def import_files(self, files, kind: str = "spot",
                     laser: float | None = None, speed: float | None = None, *, background="local", auto_mark=True, gases=None,
                     progress=None, checkpoint=None) -> None:
        traces = []
        batch = []
        size = 0

        def flush():
            if checkpoint:
                checkpoint()
            traces.extend(read_traces(batch, checkpoint=checkpoint))
            batch.clear()
            if progress:
                progress(len(traces))
            if checkpoint:
                checkpoint()

        for name, data in files:
            if checkpoint:
                checkpoint()
            if batch and size + len(data) > 8 << 20:
                flush()
                size = 0
            batch.append((name, data))
            size += len(data)
            if len(batch) == 32 or size >= 8 << 20:
                flush()
                size = 0
        if batch:
            flush()
        require(traces, "Выберите файлы одной серии.")
        project = new_project(traces, kind, laser, speed, background=background,
                              auto_mark=auto_mark, gases=gases, checkpoint=checkpoint)
        if checkpoint:
            checkpoint()
        self.open(project)

    def intervals_locked(self, index: int) -> bool:
        return self.lock_intervals and not self.analysis.items[index]["auto"]

    def _interval_settings(self, index):
        """Share read-only rows for one interval edit. History owns immutable bytes."""
        a = self.analysis
        # Activation can consume pending standards and alter the calibration.
        if any("pending_standard" in row for row in a.items):
            return self.history.settings
        items = a.items.copy()
        items[index] = deepcopy(items[index])
        return dict(a.settings, items=items)

    def edit(self, settings: dict, *, removed: int | None = None) -> None:
        self._commit_owned(deepcopy(settings), removed=removed)

    def _commit_owned(self, candidate, *, removed=None):
        """Consume detached settings. Callers must relinquish all mutable fields."""
        from .standards_workflow import activate
        activate(candidate)
        analysis = _analyze(self.raw, candidate, raw_bytes=self.history.acquisition)
        if self.lock_intervals:
            # Compare with the last committed snapshot. Only an explicit deletion
            # moves later indices, while new intervals are appended to the list.
            previous = self.history.settings["items"]
            if removed is not None:
                require(type(removed) is int and 0 <= removed < len(previous) and
                        len(analysis.items) == len(previous) - 1, LOCKED_INTERVALS)
                previous.pop(removed)
            require(len(analysis.items) >= len(previous), LOCKED_INTERVALS)
            for old, new in zip(previous, analysis.items):
                if not old["auto"]:
                    require(not new["auto"] and all(old[key] == new[key] for key in ("trace", "bg", "signal")),
                            LOCKED_INTERVALS)
        revision = self.history.revision
        self.history.commit(analysis.settings)
        # History compares the serialized settings (1 and 1.0 are distinct).
        if self.history.revision != revision or self.analysis.settings != analysis.settings:
            self.adopt_revision(analysis)

    def check_index(self, i: int) -> None:
        require(self.analysis.items, "В проекте нет измерений. Сначала импортируйте данные.")
        require(type(i) is int and 0 <= i < len(self.analysis.items), "Выберите анализ.")

    def review_spikes(self, indices, *, ask_spikes, batch=None):
        """Explicit review always asks. Retain manual boundaries and earlier masks."""
        self.last_auto_exclusions = 0
        settings = self.history.settings
        items = settings["items"]
        records = {}
        for i in indices:
            self.check_index(i)
            item = items[i]
            if item.get("role") == "blank":
                trace = self.analysis.trace(i)
                records[i] = (trace, [None, blanks.bounds(item, trace)])
            elif item["signal"] and item["bg"]:
                records[i] = (self.analysis.trace(i), [item["bg"], item["signal"]])
        require(records, "Сначала выберите фон и сигнал.")
        result = _interval_reports(self.history.columns, [], (), list(records.values()),
                                   auto_spikes.sensitivity(), batch=batch)
        if result is None:
            return None
        _, hits = result
        found = {}
        for i, report in zip(records, hits, strict=True):
            item = items[i]
            window = blanks.selection(item, self.analysis.trace(i)) if item.get("role") == "blank" else item
            found[i] = auto_spikes.candidates(window, report)
        count = sum(map(len, found.values()))
        if count and auto_spikes.decide(settings, self.raw, found, ask_spikes, review=True):
            added = 0
            for i in found:
                key = auto_spikes.mask_key(items[i])
                change = len(items[i].get(key, ())) - len(self.analysis.items[i].get(key, ()))
                if not change:
                    continue
                validate_masks(items[i], self.analysis.trace(i)["channels"])
                if items[i].get("periods"):
                    Analysis(self.raw, settings).profile(i, items[i]["periods"])
                added += change
            if added:
                self._commit_owned(settings)
                self.last_auto_exclusions = added
        return count

    def auto(self, i: int, *, ask_spikes=None) -> None:
        self.last_auto_exclusions = 0
        self.check_index(i)
        require(not self.intervals_locked(i), LOCKED_INTERVALS)
        settings = self.history.settings
        item = settings["items"][i]
        require(item.get("role") != "blank", "Для бланка выберите участок фона.")
        options = auto_spikes.settings()
        if not options.search_spikes:
            ask_spikes = None
        report = automatic(self.analysis.trace(i), inspect_spikes=ask_spikes is not None,
                           limit_spot=self.limit_spots and item["kind"] == "spot",
                           spike_level=options.level, margins=options.margins)
        proposal = report["intervals"] if ask_spikes is not None else report
        require(proposal, "Устойчивого сигнала нет. Выберите фон и сигнал вручную. Границы сохранены."
                if options.margins == NO_MARGINS else
                "С заданными отступами не удалось подобрать интервалы. Уменьшите отступы или задайте границы вручную.")
        set_intervals(item, *proposal, auto=True)
        if ask_spikes is not None:
            events = auto_spikes.candidates(item, report["hits"])
            if events and not auto_spikes.decide(settings, self.raw, {i: events}, ask_spikes):
                return
        if item.get("periods"):
            self.analysis.fork(settings).profile(i, item["periods"])
        added = len(item.get("masks", ())) - len(self.analysis.items[i].get("masks", ()))
        self._commit_owned(settings)
        self.last_auto_exclusions = added

    def auto_many(self, indices, *, ask_spikes=None, batch=None) -> tuple[list[int], list[int]] | None:
        """Propose intervals once per trace and commit all eligible rows together."""
        self.last_auto_exclusions = 0
        options = auto_spikes.settings()
        if not options.search_spikes:
            ask_spikes = None
        selected = {}
        for i in indices:
            self.check_index(i)
            selected[i] = self.analysis.items[i]
        targets = {i: item["trace"] for i, item in selected.items()
                   if item.get("role") != "blank" and not self.intervals_locked(i)}
        background_ids = [i for i in selected if selected[i].get("role") == "blank" and ask_spikes is not None]
        if not targets and not background_ids:
            return [], list(selected)
        traces = list(dict.fromkeys(targets.values()))
        profiles = {t for i, t in targets.items() if selected[i]["kind"] == "profile"}
        limits = {j for j, t in enumerate(traces) if self.limit_spots and t not in profiles}
        records = [(self.analysis.trace(i), [None, blanks.bounds(selected[i], self.analysis.trace(i))])
                   for i in background_ids]
        result = _interval_reports(self.history.columns, [self.raw["traces"][t] for t in traces],
                                   limits, records, options.level, inspect=ask_spikes is not None,
                                   margins=options.margins, batch=batch)
        if result is None:
            return None
        reports, background_reports = result
        pairs = [p["intervals"] for p in reports] if ask_spikes is not None else reports
        hits = dict(zip(traces, reports, strict=True)) if ask_spikes is not None else {}
        found = {}
        proposals = dict(zip(traces, pairs, strict=True))
        settings = self.history.settings
        items = settings["items"]
        # A trace may already have the proposed region outside the selection.
        # Do not turn another integration of that acquisition into a duplicate.
        occupied = {}
        for i, item in enumerate(items):
            trace = item["trace"]
            if (item.get("role") != "blank" and not item.get("unmarked")
                    and proposals.get(trace) == [item["bg"], item["signal"]]):
                occupied.setdefault(trace, set()).add(i)
        applied = set()
        for i, trace in targets.items():
            old = items[i]
            if not proposals[trace] or (trace in occupied and i not in occupied[trace]):
                continue
            item = old.copy()
            set_intervals(item, *proposals[trace], auto=True)
            events = auto_spikes.candidates(item, hits[trace]["hits"]) if hits else []
            if item == old and not events:
                continue
            items[i] = item
            try:
                validate_masks(item, self.analysis.trace(i)["channels"])
                if item.get("periods"):
                    Analysis(self.raw, settings).profile(i, item["periods"])
            except ValueError:
                items[i] = old
                continue
            if events:
                found[i] = events
            applied.add(i)
            occupied[trace] = {i}
        if background_ids:
            for i, report in zip(background_ids, background_reports, strict=True):
                events = auto_spikes.candidates(blanks.selection(items[i], self.analysis.trace(i)), report)
                if events:
                    found[i] = events
                    applied.add(i)
        if found:
            if not auto_spikes.decide(settings, self.raw, found, ask_spikes):
                return [], list(selected)
            for i in found:
                try:
                    validate_masks(items[i], self.analysis.trace(i)["channels"])
                    if items[i].get("periods"):
                        Analysis(self.raw, settings).profile(i, items[i]["periods"])
                except ValueError:
                    items[i] = self.analysis.items[i]
                if items[i] == self.analysis.items[i]:
                    applied.discard(i)
        if applied:
            added = sum(len(items[i].get(auto_spikes.mask_key(items[i]), ())) -
                        len(self.analysis.items[i].get(auto_spikes.mask_key(items[i]), ())) for i in applied)
            self._commit_owned(settings)
            self.last_auto_exclusions = added
        return [i for i in selected if i in applied], [i for i in selected if i not in applied]

    def _navigate(self, step, reverse) -> None:
        step()
        try:
            analysis = _analyze(self.raw, self.history.settings, raw_bytes=self.history.acquisition)
            self.adopt_revision(analysis)
        except ValueError:
            # A restored checkpoint may have an invalid historical selection.
            reverse()
            raise

    def undo(self) -> None:
        if self.history.can_undo:
            self._navigate(self.history.undo, self.history.redo)

    def redo(self) -> None:
        if self.history.can_redo:
            self._navigate(self.history.redo, self.history.undo)

    def export(self, op: str, i: int, c: str, periods: int = 0, *, result_label=None, unit="ppm") -> bytes:
        a = self.analysis
        if op == "save":
            from io import BytesIO
            stream = BytesIO()
            self.write_project(stream)
            return stream.getvalue()
        require(op in ("csv", "profile_csv", "fft_csv", "drift_csv", "pairs_csv", "xlsx", "iolite_xlsx"),
                "Неизвестный формат экспорта.")
        self.check_index(i)
        if op in ("xlsx","fft_csv"):
            require(c in a.trace(i)["channels"], "Укажите канал для выбранного анализа.")
        return a.batch(op, i, c, periods, **export_options(result_label, unit))[0]
