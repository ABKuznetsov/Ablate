"""Ablate application API v1. A client owns its presentation state.

No Qt, event loop, widget, clipboard, path dialog or display is required.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Protocol

from .adapter import CoreAnalysis, article_package
from .analysis import FULL_SIGNAL_STAGES, active_stages, background_off, local_method, set_background
from .background import segments
from . import calibration as cal
from .integration import WindowPreview, edit_interval, plan
from .series import DEFAULT_DESPIKE_THRESHOLD, require, validate, set_intervals
from .drift import enabled
from .session import Session
from .trends import background_overlay

API_VERSION = 1
ROLES = {"sample": "Образец", "reference": "Стандарт", "blank": "Холостая проба"}
KINDS = {"spot": "Точка", "profile": "Профиль"}
PERIODS = {0: "Без усреднения", 1: "1 период", 3: "3 периода", 5: "5 периодов", 10: "10 периодов"}
SIGNAL_STAGES = {
    "raw": "Исходный сигнал, CPS",
    "filtered": "После удаления выбросов",
    "background_net": "После вычитания фона",
    "net": "После коррекции чувствительности",
    "ratio": "Отношение к ВС",
    "ppm": "Концентрации, ppm",
    "raw_net": "Исходный сигнал − фон, CPS",
}
_SIGNAL_AXES = {
    "raw": "Интенсивность, CPS", "filtered": "После фильтра, CPS",
    "background_net": "Без фона, CPS", "net": "Чистый сигнал, CPS",
    "ratio": "Отношение к ВС", "ppm": "Содержание, ppm", "raw_net": "Исходный − фон, CPS",
}
_UNCHANGED = object()


def _applied_overlay(item, channel, fits, times, constant):
    if background_off(item, channel):
        return {}
    if local_method(item, channel) == "linear":
        return background_overlay(fits, times)
    plugin = active_stages(item, channel).get("background", {})
    if "model" in plugin:
        return segments(zip(times, plugin["model"], strict=True))
    return background_overlay(fits, times, plugin.get("value", constant))


def period_options(item, trace, full_record=False):
    """Valid period choices with approximate widths in samples."""
    from .analysis import _display_width, window
    if not item.get("laser") or (not full_record and (item.get("role") == "blank" or item.get("unmarked"))):
        return {}
    t = trace["time"] if full_record else trace["time"][window(item["signal"])]
    options = {}
    for k in PERIODS:
        if not k:
            continue
        try:
            width = _display_width(t, item["laser"], k, 0)
        except ValueError:
            continue
        dt = (t[-1] - t[0]) / (len(t) - 1)
        if full_record or (t[-1] - t[0] + dt) / (k / item["laser"]) + 1e-9 >= 2:
            options[k] = width
    return options


class Interpreter(Protocol):
    def component(self, node: dict, children: list): ...


def compose(interpreter: Interpreter, *, plan=None):
    """Render a fresh, SDK-checked layout into an interpreter's own objects."""
    from .composition import layout_plan

    def build(node):
        return interpreter.component(node, [build(child) for child in node.get("children", [])])
    return build(layout_plan() if plan is None else plan)


@dataclass(frozen=True)
class View:
    index: int
    channel: str
    channels: tuple[str, ...]
    mode: str = "raw"
    distance: bool = True
    log: bool = False
    separate: bool = False
    trends: bool = False
    periods: int | None = None
    role: str = "sample"
    kind: str = ""
    full_record: bool = False
    smooth: int = 0
    timeline_mode: str = "raw"


@dataclass
class ProcessingDraft:
    original: CoreAnalysis
    preview: CoreAnalysis
    index: int
    targets: list[int]
    periods: int
    ready: bool = False

    def preview_background(self, channels):
        """For the per-channel dialog only. Preview CPS, never a partial calibration."""
        rows = self.preview.preview_background(self.index, channels)
        self.ready = True
        return rows

    def compute(self):
        if self.periods and len(self.targets) > 1:
            self.preview.batch("validate_profiles", self.index, None, self.periods, targets=self.targets)
        elif self.periods:
            self.preview.profile(self.index, self.periods)
        rows = self.preview.results(self.index)
        self.ready = True
        return rows


class Shell:
    """Live session and commands. View-only operations never change the project."""

    def __init__(self, session=None):
        self.session = session if session is not None else Session()
        self._drag_preview = None

    def chart(self, view: View) -> dict:
        a = self.session.analysis
        i = view.index
        self.session.check_index(i)
        item = a.items[i]
        tr = a.trace(i)
        keys = view.channels
        kind = view.mode
        if item.get("unmarked") and kind not in ("raw", "timeline", "trend"):
            raise ValueError("Сначала задайте фон и сигнал.")
        if kind == "trend":
            report = a.trend_summary()
            rows = [r for r in report["rows"].get(view.channel, [])
                    if (not view.kind or r["kind"] == view.kind)
                    and (view.role == "all" or r["role"] == view.role)]
            return dict(rows=rows, background_rows=report["rows"].get(view.channel, []),
                        channel=view.channel, active=i, clock=report["clock"])
        out = dict(log=view.log, windows=None, markers=[], error=None, missing=[],
                   separate=view.separate and kind != "fft")
        if kind == "timeline":
            mode = view.timeline_mode
            require(mode in SIGNAL_STAGES, "Неизвестный вид сигнала серии.")
            transformed = mode != "raw" or view.smooth or view.periods
            out.update(a.timeline(() if transformed else keys), ylabel=_SIGNAL_AXES[mode])
            processed = None
            layers = getattr(a, "layers", None)
            stage = None
            if transformed:
                cached = None
                if layers is not None:
                    sources = [i if a.items[s["index"]]["trace"] == item["trace"] else s["index"]
                               for s in out["segments"]]
                    stage = layers.stage(a, mode, view.smooth, view.periods or 0, sources)
                    cached = layers.processed(stage, keys, len(out["x"]), sources)
                if cached is None:
                    processed = (layers.signals(a, stage, keys, mode, view.smooth, view.periods or 0)
                                 if layers is not None else a.series_signals(mode, view.smooth, view.periods or 0))
                    out["series"] = {c: [] for c in keys}
                else:
                    out["series"], out["missing"] = cached
            offset = 0
            for segment in out["segments"]:
                j = segment["index"]
                active = a.items[j]["trace"] == item["trace"]
                region = item if active else a.items[j]
                bounds = None if region.get("role") == "blank" else {
                    k: list(region[k]) for k in ("bg", "signal") if region[k]}
                if mode == "raw" and region.get("role") == "blank" and "blank_range" in region:
                    bounds = {"bg": list(region["blank_range"])}
                segment.update(offset=offset, windows=bounds, name=region["name"])
                if active:
                    segment.update(origin=tr["time"][0], channels=tuple(tr["channels"]))
                    out.update(active=j, windows=bounds)
                if processed is not None:
                    source = i if active else j
                    if source in processed["missing"]:
                        out["missing"].append(source)
                    for c, line in out["series"].items():
                        if offset:
                            line.append(None)
                        array = processed["traces"][source].get(c)
                        line.extend(array if array is not None else [None]*len(a.trace(j)["time"]))
                offset += len(a.trace(j)["time"]) + 1
            if processed is not None and stage is not None:
                layers.remember(stage, out["series"], out["missing"])
            if transformed and not any(
                    any(v is not None for v in line) for line in out["series"].values()):
                out["error"] = {"ratio": "Нет отношений. Проверьте выбор ВС и его чистый сигнал.",
                                "ppm": "Для профилей ppm проверьте калибровку измерений."}.get(
                                    mode, "Нет данных для выбранных каналов.")
        elif kind in FULL_SIGNAL_STAGES and (view.full_record or kind not in ("net", "ratio")):
            if kind != "raw" and item.get("role") == "blank":
                raise ValueError("Для холостой пробы доступны исходный сигнал и БПФ.")
            values = tr["channels"]
            if kind != "raw" or view.full_record and (view.smooth or view.periods):
                p = a.full_signal(i, view.periods or 0, view.smooth)
                values = p[kind]
                if getattr(a, "layers", None) is not None:
                    a.layers.remember_signal(a, i, keys, kind, view.smooth, view.periods or 0, p)
                if kind == "ratio":
                    out["missing"] = [c for c in keys if all(v is None for v in values[c])]
                    if not p["internal"]:
                        out["error"] = "Назначьте внутренний стандарт в «Калибровке» или в привязке эталонов."
                    elif p["internal"] not in tr["channels"]:
                        out["error"] = f"В измерении нет канала ВС {p['internal']}. Проверьте привязку."
                    elif (p["internal"] in p["gain_unavailable"] or
                          all(c in p["gain_unavailable"] for c in keys)):
                        out["error"] = "Для расчёта отношения недоступна поправка чувствительности."
                    elif len(out["missing"]) == len(keys):
                        out["error"] = "Нет положительного чистого сигнала внутреннего стандарта."
            out.update(x=tr["time"], series={c: values[c] for c in keys},
                       xlabel="Время, с", ylabel=_SIGNAL_AXES[kind])
            if item.get("role") != "blank":
                out["windows"] = {k: list(item[k]) for k in ("bg", "signal") if item[k]}
            elif "blank_range" in item:
                out["windows"] = {"bg": list(item["blank_range"])}
        elif kind == "fft":
            f = a.fft(i, view.channel)
            markers = []
            for n, hz in enumerate(f["harmonics"], 1):
                folded = item["laser"] * n >= f["nyquist"]
                if not any(abs(v-hz) < f["resolution"] for v, _ in markers):
                    markers.append((hz, (str(n) if n>1 else "")+"f"+("′" if folded else "")))
            out.update(x=f["freq"], series={view.channel: f["amplitude"]}, xlabel="Частота, Гц",
                       ylabel="Амплитуда, CPS", markers=markers, error=f["error"])
        else:
            if item.get("role") == "blank":
                raise ValueError("Для холостой пробы доступны исходный сигнал и БПФ.")
            if kind not in ("net", "ratio", "ppm"):
                raise ValueError("Неизвестный вид графика.")
            p = a.profile(i, item.get("periods", 0) if view.periods is None else view.periods)
            path = bool(p["distance"]) and view.distance
            series = {c: p[kind][c] for c in keys}
            missing = [c for c in keys if not any(v is not None for v in series[c])]
            out.update(x=p["distance"] if path else p["elapsed"], series=series, missing=missing,
                       xlabel="Расстояние, мкм" if path else "Время от начала сигнала, с", ylabel=_SIGNAL_AXES[kind],
                       error="Нет данных. Проверьте калибровку." if len(missing)==len(keys) else None)
        overlay = view.trends and (view.timeline_mode if kind == "timeline" else kind) in ("raw", "filtered")
        if kind != "timeline" and item.get("unmarked"):
            return out
        if (overlay
                and a.settings.get("drift", {}).get("background") in ("robust", "poisson", "series")):
            # Two integrations on one acquisition can use different plugin models.
            shared = (kind == "timeline" and a.settings["drift"]["background"] in ("robust", "poisson")
                      and not any(s.get("extensions") or s.get("local_background") or s.get("background") == "off"
                                  for s in a.items))
            models = a.overlays if shared else {}
            missing = set(keys).difference(models)
            models.update({c: {} for c in missing})
            sources = [(i, 0.)] if kind != "timeline" else [
                (i if s["index"] == out["active"] else s["index"], s["start"]-a.trace(s["index"])["time"][0])
                for s in out["segments"]]
            for j, offset in sources if missing else ():
                if a.items[j].get("role") == "blank" or a.items[j].get("unmarked"):
                    continue
                for c, result in a.results(j).items():
                    if c in missing and "background_curve" in result:
                        for k, part in segments(result["background_curve"], offset).items():
                            models[c][f"{j}-{k}"] = part
            out["trends"] = {c: models[c] for c in keys}
        elif overlay:
            local = a.settings.get("drift", {}).get("background", "local") == "local"
            if kind != "timeline":
                fits = a.trends(i)
                rows = a.results(i) if (local or item.get("local_background")) and item.get("role") != "blank" else {}
                out["trends"] = {c: _applied_overlay(
                    item, c, fits[c], tr["time"], rows.get(c, {}).get("bg") if local or local_method(item, c) else None)
                    for c in keys}
            else:
                fits = a.background_fits()
                models = {c: {} for c in keys}
                for s in out["segments"]:
                    j = i if s["index"] == out["active"] else s["index"]
                    times = a.trace(j)["time"]
                    shift = s["start"] - times[0]
                    for c in models.keys() & fits[j].keys():
                        fit = fits[j][c]
                        constant = fit.get("local_level") if local or local_method(a.items[j], c) else None
                        parts = _applied_overlay(a.items[j], c, {"bg": fit}, times, constant)
                        for k, fit in parts.items():
                            models[c][f"{j}-{k}"] = dict(fit, time=[t+shift for t in fit["time"]])
                out["trends"] = models
        return out

    def _drift_settings(self, config):
        params = self.session.history.settings
        require(params["items"], "Для коррекции дрейфа импортируйте измерения.")
        params["drift"] = dict(config)
        validate(self.session.raw, params)
        if not enabled(config):
            params.pop("drift")
        return params

    def drift(self, config, commit=False):
        params = self._drift_settings(config)
        current = self.session.analysis
        if params == current.settings:
            return None if commit else current.trend_summary()
        preview = current.preview
        if commit:
            self.session._commit_owned(params)
            if preview is not None and preview.settings == params:
                # The SDK preview belongs to exactly this input and validated revision.
                self.session.adopt_revision(preview)
            return
        if preview is None or preview.settings != params:
            current.preview = current.fork(params)
        return current.preview.trend_summary()

    def drift_detail(self, config, i, channel):
        params = self._drift_settings(config)
        require(0 <= i < len(params["items"]) and channel in self.session.analysis.trace(i)["channels"],
                "Для выбранной записи нет этого канала.")
        return self.session.analysis.fork(params).drift_detail(i, channel)

    def processing_draft(self, i, background, despike, periods, same_kind=False, model=None,
                         despike_threshold=_UNCHANGED, pool=_UNCHANGED, *, background_only=False, targets=None):
        """Freeze preview inputs. Omit the threshold to keep each target's setting."""
        self.session.check_index(i)
        current = self.session.analysis
        params = self.session.history.settings
        items = params["items"]
        require(items[i].get("role") != "blank", "Для холостых проб обработка не применяется.")
        if targets is None:
            targets = [i] if not same_kind else [
                j for j, s in enumerate(items)
                if s["kind"] == items[i]["kind"] and s.get("role") != "blank"]
        else:
            require(not same_kind and isinstance(targets, (list, tuple)) and i in targets and
                    all(type(j) is int and 0 <= j < len(items) and items[j].get("role") != "blank"
                        for j in targets), "Выделите текущее измерение. Холостые пробы пропускаются.")
            targets = list(dict.fromkeys(targets))
        for j in targets:
            previous = items[j].get("background", "mean")
            if background_only or previous != background:
                if model not in ("linear", "poisson") or not background_only or "off" in (previous, background):
                    set_background(items[j], background)
            if background_only:
                continue
            items[j].update(despike=despike, periods=periods)
            if despike_threshold is not _UNCHANGED:
                # Previewing a legacy project at its implicit default is a no-op.
                if ("despike_threshold" in items[j] or type(despike_threshold) is not int
                        or despike_threshold != DEFAULT_DESPIKE_THRESHOLD):
                    items[j]["despike_threshold"] = despike_threshold
        if model is not None and model != params.get("drift", {}).get("background", "local"):
            params.setdefault("drift", {})["background"] = model
            params["drift"].pop("pool", None)
            if not enabled(params["drift"]):
                del params["drift"]
        if pool is not _UNCHANGED:
            params.setdefault("drift", {})["pool"] = pool
        validate(self.session.raw, params)
        preview = current.fork(params)
        return ProcessingDraft(current, preview, i, targets, 0 if background_only else periods)

    def background_draft(self, i, background, model, same_kind=False, pool=_UNCHANGED, *, targets=None):
        """Only change the series baseline and the relevant window statistic."""
        return self.processing_draft(i, background, None, 0, same_kind, model,
                                     pool=pool, background_only=True, targets=targets)

    def local_background_draft(self, i, channels, method):
        """Preview an explicit per-channel decision on one integration, keeping series nodes intact."""
        self.session.check_index(i)
        current = self.session.analysis
        settings = self.session.history.settings
        item = settings["items"][i]
        require(item.get("role") != "blank" and method in ("mean", "median", "linear", None)
                and isinstance(channels, (list, tuple)) and channels
                and all(isinstance(c, str) and c in current.trace(i)["channels"] for c in channels),
                "Выберите каналы одного измерения.")
        overrides = item.setdefault("local_background", {})
        for c in channels:
            if method is None:
                overrides.pop(c, None)
                continue
            require(item.get("background") != "off", "Сначала включите вычитание фона.")
            require("background" not in active_stages(item, c), "Для выбранного канала действует фон плагина.")
            overrides[c] = method
        if not overrides:
            item.pop("local_background", None)
        validate(self.session.raw, settings)
        return ProcessingDraft(current, current.fork(settings), i, [i], 0)

    def commit_processing(self, draft):
        require(draft.ready and self.session.analysis is draft.original,
                "Данные изменились. Обновите предпросмотр.")
        if draft.preview.settings != self.session.analysis.settings:
            self.session.edit(draft.preview.settings)
            self.session.adopt_revision(draft.preview)

    def rename(self, name, *, index=None):
        require(type(name) is str and 0 < len(name.strip()) <= 160 and name.strip().isprintable(),
                "Укажите название до 160 символов.")
        settings = self.session.history.settings
        if index is None:
            target = settings
        else:
            self.session.check_index(index)
            target = settings["items"][index]
        target["name"] = name.strip()
        self.session._commit_owned(settings)
        return target["name"]

    def duplicate_region(self, index):
        self.session.check_index(index)
        settings = self.session.history.settings
        item = settings["items"][index]
        require(not item.get("unmarked") and item.get("role") != "blank", "Сначала задайте фон и сигнал.")
        names = {entry["name"] for entry in settings["items"] if entry["trace"] == item["trace"]}
        stem = re.sub(r" · (?:окно|участок) \d+$", "", item["name"])[:142]
        number = 2
        while f"{stem} · участок {number}" in names:
            number += 1
        settings["items"].append({**item, "name": f"{stem} · участок {number}",
                                  "auto": item["auto"] or self.session.lock_intervals})
        self.session._commit_owned(settings)
        return len(settings["items"]) - 1

    def removal_changes_bindings(self, index):
        self.session.check_index(index)
        return any(index in ids for item in self.session.analysis.items
                   for ids in item.get("element_references", {}).values())

    def remove_region(self, index):
        self.session.check_index(index)
        settings = self.session.history.settings
        require(len(settings["items"]) > 1, "Для пустого проекта используйте команду «Новый проект».")
        cal.remove_item(settings, index)
        self.session._commit_owned(settings, removed=index)
        return min(index, len(settings["items"])-1)

    def processing(self, i, background, despike, periods, same_kind=False, commit=False, model=None,
                   despike_threshold=_UNCHANGED, pool=_UNCHANGED):
        draft = self.processing_draft(i, background, despike, periods, same_kind, model, despike_threshold, pool)
        rows = draft.compute()
        if commit:
            self.commit_processing(draft)
        return rows

    def measurement(self, i, kind, role, laser, speed, same_kind=False, *, gases=None):
        """Store the acquisition settings and optional frequency/speed propagation together."""
        self.session.check_index(i)
        params = self.session.history.settings
        from .gases import store as store_gases
        store_gases(params, gases)
        items = params["items"]
        require(kind in KINDS and role in ROLES, "Выберите тип измерения и роль.")
        require(i not in self.session.analysis.references or role != "blank",
                "Сначала снимите выбор эталона в калибровке.")
        current = items[i]
        if role != "blank":
            current.pop("blank_range", None)
            current.pop("blank_anchor", None)
            current.pop("blank_masks", None)
        elif current.get("role") != "blank":
            current["blank_anchor"] = True
            if current.get("masks"):
                current["blank_masks"] = current.pop("masks")
        if role != "reference" and i not in self.session.analysis.references:
            current.pop("comparison", None)
            current.pop("pending_standard", None)
        if role == "blank" and current.get("unmarked"):
            set_intervals(current, [0, 1], [2, 3], auto=True)
            current["whole_trace"] = True
        elif role != "blank" and current.pop("whole_trace", False):
            current.update(unmarked=True, included=False, auto=True, bg=[], signal=[])
        current.update(kind=kind, role=role, speed=speed)
        for j, item in enumerate(items):
            if j != i and (not same_kind or item["kind"] != kind or item.get("role") == "blank"):
                continue
            if item["laser"] != laser or item.get("role") == "blank":
                item["periods"] = 0
            item["laser"] = laser
            if kind == "profile":
                item["speed"] = speed
        if params != self.session.analysis.settings:
            self.session.edit(params)

    def window_info(self, i, bounds=None):
        """Times refer to actual sample positions, including during drag previews."""
        self.session.check_index(i)
        a = self.session.analysis
        item = a.items[i]
        if item.get("role") == "blank":
            return {}
        t = a.trace(i)["time"]
        info = {}
        for key in ("bg", "signal"):
            pair = (bounds if bounds is not None else item).get(key)
            if not pair:
                continue
            start, end = pair
            info[key] = dict(start=t[start], end=t[end], duration=t[end]-t[start], count=end-start+1)
        return info

    def interval_preview(self, i, channel, bounds):
        """Preview a single change without writing revisions or rerunning the series."""
        self.session.check_index(i)
        a = self.session.analysis
        item = a.items[i]
        key = next((k for k in ("bg", "signal") if bounds and bounds.get(k) and item[k]
                    and list(bounds[k]) != item[k]), None)
        if key is None:
            self._drag_preview = None
            return None
        anchor = (a, i, channel, key)
        if not self._drag_preview or self._drag_preview[0] != anchor:
            self._drag_preview = anchor, WindowPreview(a.trace(i), channel, item[key])
        return dict(key=key, **self._drag_preview[1].measure(bounds[key]))

    def create_interval(self, i, key, begin, end):
        """Snap the first two typed values for a missing window to the acquisition grid."""
        from .integration import _nearest
        self.session.check_index(i)
        a = self.session.analysis
        item = a.items[i]
        require(item.get("unmarked") and key in ("bg", "signal") and not item[key])
        times = a.trace(i)["time"]
        require(times[0] <= begin < end <= times[-1], "Проверьте порядок и пределы времени записи.")
        bounds = {k: item[k] for k in ("bg", "signal")}
        bounds[key] = [_nearest(times, begin), _nearest(times, end)]
        self.intervals(i, **bounds)

    def change_interval(self, i, key, field, value):
        self.session.check_index(i)
        a = self.session.analysis
        item = a.items[i]
        require(key in ("bg", "signal") and item.get("role") != "blank", "Выберите окно фона или сигнала.")
        bounds = {k: item[k] for k in ("bg", "signal")}
        bounds[key] = edit_interval(a.trace(i)["time"], bounds[key], field, value)
        self.intervals(i, **bounds)

    def intervals(self, i, bg, signal):
        self.session.check_index(i)
        params = self.session._interval_settings(i)
        item = params["items"][i]
        set_intervals(item, bg, signal)
        if item.get("periods"):
            self.session.analysis.fork(params).profile(i, item["periods"])
        self.session._commit_owned(params)

    def integrate(self, groups, kind="all", selection=None, commit=False):
        """Preview all selected roles. Apply only the agreed rows in one reversible edit."""
        require(groups and (set(groups) == {"all"} or set(groups) <= {"sample", "reference"}),
                "Выберите образцы, стандарты или обе группы.")
        a = self.session.analysis
        rows = [r for role, bounds in groups.items() for r in plan(a, bounds, role, kind)]
        rows.sort(key=lambda r: r["index"])
        if not commit:
            return rows
        targets = {r["index"]: r for r in rows}
        chosen = set(targets if selection is None else selection)
        require(chosen and chosen <= targets.keys(), "Выберите области из списка.")
        params = self.session.history.settings
        seen = set()
        existing = {}
        for i, item in enumerate(a.items):
            if item.get("role") != "blank":
                key = (item["trace"], tuple(item["bg"]), tuple(item["signal"]))
                existing.setdefault(key, set()).add(i)
        for i in chosen:
            r = targets[i]
            require(not r["error"], f'{a.items[i]["name"]} · {r["error"]}')
            trace = a.items[i]["trace"]
            require(trace not in seen, "Выберите по одной области на исходную запись.")
            seen.add(trace)
            key = (trace, tuple(r["bg"]), tuple(r["signal"]))
            require(not (existing.get(key, set()) - {i}), "Такие границы уже есть в другой области записи.")
            set_intervals(params["items"][i], r["bg"], r["signal"])
        self.session.edit(params)
        return rows

    def regions(self):
        """One record per integration, including duplicates of a single source trace."""
        a = self.session.analysis
        rows = []
        for i, item in enumerate(a.items):
            tr = a.trace(i)
            t = tr["time"]
            role = "reference" if i in a.references else item.get("role", "sample")
            blank = role == "blank"
            pair = item.get("blank_range", (0, len(t)-1)) if blank else item["signal"]
            ids = cal.assigned(a, i) if role == "sample" else []
            refs = ", ".join(f"№{j+1} {a.materials[j] or a.items[j]['name']}" for j in ids)
            internals = ", ".join(f"{c} {cal.internal_value(a, i, c) or '—'}"
                                  for c in cal.selected_internals(a, i)) if role == "sample" else ""
            rows.append(dict(index=i, trace=item["trace"], name=item["name"], source=tr["source"],
                             external=a.materials.get(i, refs), internal=internals,
                             kind=item["kind"], role=role, standard=i in a.references,
                             included=item.get("included", True), auto=not blank and item["auto"],
                             bg=None if blank or not item["bg"] else [t[j] for j in item["bg"]],
                             signal=[t[j] for j in pair] if pair else None,
                             count=pair[1]-pair[0]+1 if pair else 0,
                             duration=t[pair[1]]-t[pair[0]] if pair else None))
        return rows

    def include_regions(self, indices, enabled):
        params = self.session.history.settings
        for i in set(indices):
            require(type(i) is int and 0 <= i < len(params["items"]), "Выберите область.")
            item = params["items"][i]
            if not item.get("unmarked") and item.get("included", True) != enabled:
                item["included"] = enabled
        self.session._commit_owned(params)

    def publish(self, i, channel, spec, *, result_label=None, unit="ppm"):
        self.session.check_index(i)
        return article_package(self.session, i, channel, spec, result_label=result_label, unit=unit)
