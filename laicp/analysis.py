"""Numerics shared by the workbench, figures and tabular export."""

from collections import defaultdict
from functools import cached_property, lru_cache, partial
from itertools import pairwise
from math import isfinite
from statistics import fmean, median, stdev

from . import calibration as cal
from . import masks, reduction, blanks
from .series import DEFAULT_DESPIKE_THRESHOLD, PERIODS, positive, require
from .spectrum import spectrum


FULL_SIGNAL_STAGES = frozenset(("raw", "filtered", "background_net", "net", "ratio", "raw_net"))


def window(pair):
    return slice(pair[0], pair[1] + 1)


def _display_width(t, laser, periods, smooth):
    require(type(smooth) is int and smooth in (0, 3, 5, 11, 21)
            and type(periods) is int and periods in PERIODS and not (smooth and periods),
            "Выберите одно окно усреднения по отсчётам или периодам лазера.")
    if not periods:
        return min(len(t), smooth or 1)
    require(positive(laser), "Сначала укажите положительную частоту лазера.")
    dt = (t[-1] - t[0]) / (len(t) - 1)
    require(dt > 0 and all(abs((b-a)/dt - 1) <= .02 + 1e-12 for a, b in pairwise(t)),
            "Для усреднения по периодам нужен равномерный шаг всей записи (отклонение до 2 %).")
    count = periods / laser / dt
    require(count >= 2 - 1e-9, "Меньше двух отсчётов в окне. Увеличьте число периодов.")
    require(count <= len(t) + 1e-9, "Окно усреднения длиннее всей записи.")
    return int(count + .5)


def _moving_mean(values, width):
    """Centred windows, clipped at both ends. Even widths include one more point on the left."""
    if width == 1:
        return values.copy()
    left = width // 2
    right = width - left
    lo = hi = count = 0
    total = correction = 0.
    result = []

    def add(x):
        # Compensate roundoff so a large peak cannot erase a small denominator on leaving.
        nonlocal total, correction
        s = total + x
        correction += (total-s) + x if abs(total) >= abs(x) else (x-s) + total
        total = s

    for j in range(len(values)):
        if j - left > lo:
            if values[lo] is not None:
                add(-values[lo])
                count -= 1
            lo += 1
        end = min(j + right, len(values))
        while hi < end:
            if values[hi] is not None:
                add(values[hi])
                count += 1
            hi += 1
        result.append((total + correction) / count if values[j] is not None else None)
    return result


def _bin_means(values, groups):
    result = []
    for indices in groups:
        kept = [values[j] for j in indices if values[j] is not None]
        result.append(fmean(kept) if kept else None)
    return result


def _paired_grid(item, raw, averaged, c, ic, average):
    """Re-average only mismatched masks, using the same readings for both channels."""
    if average and item.get("masks") and list(masks.valid_runs(item, c)) != list(masks.valid_runs(item, ic)):
        x, y = raw[c], raw[ic]
        return (average([v if d is not None else None for v, d in zip(x, y)]),
                average([d if v is not None else None for v, d in zip(x, y)]))
    return averaged[c], averaged[ic]


def _spikes(values, pair, threshold=DEFAULT_DESPIKE_THRESHOLD):
    """Isolated Hampel outliers in full seven-point windows inside one interval."""
    candidates = {}
    for j in range(pair[0] + 3, pair[1] - 2):
        sample = values[j-3:j+4]
        center = median(sample)
        limit = threshold * 1.4826 * median(abs(v - center) for v in sample)
        if limit and abs(values[j] - center) > limit:
            candidates[j] = (abs(values[j-1] - center) <= limit and
                             abs(values[j+1] - center) <= limit)
    return [j for j, isolated in candidates.items()
            if isolated and j - 1 not in candidates and j + 1 not in candidates]


def _processed(values, pair, indices):
    # Always take medians from the original values, even for overlapping windows.
    data = values[window(pair)]
    for j in indices:
        if pair[0] <= j <= pair[1]:
            data[j - pair[0]] = median(values[j-3:j+4])
    return data


def active_stages(item, channel):
    """Only reuse the saved numbers for the exact integration that produced them."""
    snapshot = item.get("extensions", {}).get(channel)
    if snapshot and snapshot["bg"] == item["bg"] and snapshot["signal"] == item["signal"]:
        return snapshot["stages"]
    return {}


def saved_baseline(item, channel):
    """Return a plugin's pointwise CPS prediction on the native time grid, if active."""
    return active_stages(item, channel).get("background", {}).get("model")


def background_off(item, channel):
    """A saved channel-specific background takes precedence over the native setting."""
    return item.get("background") == "off" and "background" not in active_stages(item, channel)


def local_method(item, c):
    """Return only an active per-channel choice, not the native default for an anchor."""
    method = item.get("local_background", {}).get(c)
    if method and item.get("background") != "off" and "background" not in active_stages(item, c):
        return method
    return None


def set_background(item, mode):
    """An explicit bypass removes active background overrides, preserving filters."""
    item["background"] = mode
    if mode == "off":
        item.pop("local_background", None)
    if mode == "off" and item.get("extensions"):
        for channel in list(item["extensions"]):
            stages = active_stages(item, channel)
            if "background" in stages:
                del stages["background"]
                if not stages:
                    del item["extensions"][channel]
        if not item["extensions"]:
            del item["extensions"]


def filtered_values(values, item, channel):
    """Borrow the native grid before background subtraction. Callers must not edit it."""
    snapshot = active_stages(item, channel).get("despike")
    return snapshot["values"] if snapshot is not None else values


def processed_window(values, item, channel, key, indices):
    """A saved filter has its own output, not necessarily a seven-point median."""
    saved = active_stages(item, channel).get("despike")
    data = saved["values"][window(item[key])] if saved is not None else _processed(values, item[key], indices)
    return masks.with_gaps(item, channel, data, item[key][0]) if key == "signal" else data


def local_line(row, times):
    """Evaluate the same centred fit on signal, profile and full acquisition grids."""
    t0, y0 = row["local_origin"]
    return [y0 + row["local_slope"]*(t-t0) for t in times]


def raw_stats(trace, item):
    if item.get("unmarked"):
        return {}
    result = {}
    dwells = trace.get("metadata", {}).get("dwell_s")
    threshold = item.get("despike_threshold", DEFAULT_DESPIKE_THRESHOLD)
    for c, values in trace["channels"].items():
        stages = active_stages(item, c)
        masks.check_filter(item, c, stages)
        indices = []
        if "despike" in stages:
            filtered = stages["despike"]["values"]
            indices = sorted(j for lo, hi in (item["bg"], item["signal"])
                             for j in range(lo, hi + 1) if values[j] != filtered[j])
        elif item.get("despike", False):
            indices = sorted(_spikes(values, item["bg"], threshold)
                             + [j for run in masks.valid_runs(item, c) for j in _spikes(values, run, threshold)])
        bg_data = processed_window(values, item, c, "bg", indices)
        native = processed_window(values, item, c, "signal", indices)
        data = native
        if item.get("masks"):
            data = [v for v in native if v is not None]
            require(len(data) >= 2, f"{c} · Оставьте минимум два отсчёта сигнала после исключений.")
        mean = fmean(data)
        model = stages.get("background", {}).get("model")
        local = local_method(item, c)
        predicted = trend = None
        if local == "linear":
            from .trends import line
            fit = line(trace["time"][window(item["bg"])], bg_data)
            trend = dict(local_origin=[fit["t0"], fit["y0"]], local_slope=fit["slope"])
            predicted = local_line(trend, trace["time"][window(item["signal"])])
            trend["local_limits"] = [predicted[0], predicted[-1]]
        elif model is not None:
            predicted = model[window(item["signal"])]
        if background_off(item, c):
            blank, net, sd = None, mean, stdev(data)
        elif predicted is not None:
            # Keep each retained reading paired with the prediction at its original time.
            baseline = [b for v, b in zip(native, predicted, strict=True) if v is not None]
            blank = fmean(baseline)
            residuals = [v-b for v, b in zip(data, baseline, strict=True)]
            net, sd = fmean(residuals), stdev(residuals)
        else:
            background = median if (local or item.get("background")) == "median" else fmean
            blank = stages["background"]["value"] if "background" in stages else background(bg_data)
            net, sd = mean - blank, stdev(data)
        result[c] = dict(bg=blank, bg_sd=stdev(bg_data), mean=mean, net=net, sd=sd, n=len(data),
                         replaced=len(indices), replaced_indices=indices,
                         rsd=100 * sd / net if net > 0 else None)
        if local:
            result[c]["local_background"] = local
        if trend is not None:
            result[c].update(trend)
        if blank is None:
            result[c]["status"] = "Без вычитания фона"
        elif "background" in stages and masks.has_mask(item, c):
            result[c]["status"] = "Маска исключает отсчёты из сигнала. Фон плагина остаётся фиксированным."
        raw_bg = values[window(item["bg"])]
        dwell = dwells.get(c) if isinstance(dwells, dict) else None
        result[c]["bg_observed"] = dict(mean=fmean(raw_bg), zeros=raw_bg.count(0), samples=len(raw_bg),
                                        step=1/dwell if positive(dwell) and dwell >= 1e-15 else None)
    return result


class Analysis:
    """One revision of a series. A new instance is built after any edit."""

    def __init__(self, raw, settings):
        self.raw = raw
        self.settings = settings
        self.items = settings["items"]
        self.cal = settings["cal"]
        self.internal = self.cal["internal"]
        self.standard = self.cal["standard"]
        self.known = self.cal["ppm"]
        self.references = cal.references(self.cal)
        self.materials = cal.materials(self.cal)
        self.internals = cal.internals(self.cal)
        self.reduction = settings.get("reduction", reduction.DEFAULT)
        require(isinstance(self.reduction, str) and self.reduction in reduction.MODES,
                "Неизвестный способ расчёта отношения к ВС.")
        from .drift import enabled
        drift = settings.get("drift", {})
        self._signal_drift = bool(drift and (not drift.get("downhole") or enabled(dict(drift, downhole=False))))
        self.local_stats = lru_cache(maxsize=2048)(self._local_stats)
        self.stats = lru_cache(maxsize=2048)(self._stats)
        self._paired_window = lru_cache(maxsize=4096)(self._paired_stats)
        self._reduce = lru_cache(maxsize=4096)(self._reduced_pair)
        from .downhole import fit
        self.downhole_fit = lru_cache(maxsize=4096)(partial(fit, self))
        self.fft = lru_cache(maxsize=4)(self._fft)

    def trace(self, i):
        return self.raw["traces"][self.items[i]["trace"]]

    @cached_property
    def drift(self):
        from .drift import Drift
        return Drift(self)

    def trend_summary(self):
        return self.drift.report()

    def _local_stats(self, i):
        return raw_stats(self.trace(i), self.items[i])

    def _stats(self, i):
        if self.items[i].get("unmarked"):
            return {}
        if not self._signal_drift:
            return self.local_stats(i)
        return {c: self.drift.reduce(i, c) for c in self.trace(i)["channels"]}

    def factor(self, i, c):
        pairs = cal.factors(self, i, c)
        return pairs[0]["factor"] if len(pairs) == 1 else None

    def signal(self, i, c, local=False):
        """Native signal-window grid, with None for excluded detector readings."""
        if self.items[i].get("unmarked"):
            return []
        if not local and self._signal_drift:
            return self.drift.signal(i, c)
        row = self.local_stats(i)[c]
        data = processed_window(self.trace(i)["channels"][c], self.items[i], c, "signal", row["replaced_indices"])
        if row["bg"] is None:
            return data
        model = saved_baseline(self.items[i], c)
        if row.get("local_background") == "linear" or model is not None:
            cut = window(self.items[i]["signal"])
            base = model[cut] if model is not None else local_line(row, self.trace(i)["time"][cut])
            return [v-b if v is not None else None for v, b in zip(data, base, strict=True)]
        return [v - row["bg"] if v is not None else None for v in data]

    def _paired_stats(self, i, c, ic, local):
        """Compare like times, even when the analyte and IS have different exclusions."""
        stats = self.local_stats(i) if local else self.stats(i)
        if c not in stats or ic not in stats:
            return None, None, None
        item = self.items[i]
        if c == ic or not item.get("masks") or list(masks.valid_runs(item, c)) == list(masks.valid_runs(item, ic)):
            return stats[c]["net"], stats[ic]["net"], stats[c]["n"]
        common = [(x, y) for x, y in zip(self.signal(i, c, local), self.signal(i, ic, local))
                  if x is not None and y is not None]
        if len(common) < 2:
            return None, None, len(common)
        return fmean(x for x, _ in common), fmean(y for _, y in common), len(common)

    def paired_rates(self, i, c, ic, local=False):
        """Real mean rates in CPS, independent of the selected ratio estimator."""
        return self._paired_window(i, c, ic, local)[:2]

    def _reduced_pair(self, i, c, ic, local):
        """Signed Q and the number of paired readings for this estimator."""
        stats = self.local_stats(i) if local else self.stats(i)
        if not (cal.valid_channel(stats, c) and cal.valid_channel(stats, ic)):
            return None, None
        if self.reduction == reduction.DEFAULT:
            x, y, n = self._paired_window(i, c, ic, local)
            q = x / y if y and y > 0 else None
            return (q if q is not None and isfinite(q) else None), n
        return reduction.pointwise(self.reduction, self.signal(i, c, local), self.signal(i, ic, local))

    def reduced_pair(self, i, c, ic, local=False):
        return self._reduce(i, c, ic, local)

    def reduced_ratio(self, i, c, ic, local=False):
        return self._reduce(i, c, ic, local)[0]

    def calibration_ratio(self, i, c, ic, reference):
        """Concentration for an assigned pair can use a reference-specific correction."""
        from . import downhole
        if downhole.applies(self, i):
            model, _ = downhole.select(self, i, reference, c, ic)
            return downhole.reduce(self, i, c, ic, model) if model else ((None, None), (None, None))
        return self.reduced_pair(i, c, ic), self.paired_rates(i, c, ic)

    def _sample_reason(self, i, c, ic, ratio, count, rates=None):
        if count is not None and count < 2:
            return ("В пробе меньше двух общих отсчётов аналита и ВС." if self.reduction == reduction.DEFAULT
                    else "В пробе меньше двух общих отсчётов с чистым сигналом ВС > 0.")
        if ratio is None or ratio <= 0:
            if self.reduction == reduction.DEFAULT:
                x, y = self.paired_rates(i, c, ic) if rates is None else rates
                if y is not None and y <= 0:
                    return "Чистый сигнал ВС в образце ≤ 0."
                if x is not None and x <= 0:
                    return "Чистый сигнал аналита в образце ≤ 0."
            return "Отношение к ВС в пробе должно быть конечным и положительным."
        return "Концентрация вне численного диапазона."

    def results(self, i):
        stats = self.stats(i)
        ic = cal.primary(self, i)
        # Display the mean of simultaneous ratios independently of the user's
        # calibration reduction. Reuse the IS trace for all analytes.
        internal = (self.signal(i, ic) if cal.valid_channel(stats, ic)
                    and self.items[i].get("role") != "blank" else None)
        out = {}
        for c, row in stats.items():
            ratio = self.reduced_ratio(i, c, ic)
            mean_ratio, paired_n = None, 0
            if internal is not None and cal.valid_channel(stats, c):
                if self.reduction == "mean_ratios":
                    mean_ratio, paired_n = self.reduced_pair(i, c, ic)
                else:
                    values = internal if c == ic else self.signal(i, c)
                    mean_ratio, paired_n = reduction.pointwise("mean_ratios", values, internal)
            pairs, estimates, issues = [], [], {}
            # Use assignment order, not local trace indices. The SDK may send
            # only this sample and a single reference in its own numbering.
            for position, (j, key, k, reason) in enumerate(cal.coefficients(self, i, c)):
                if k is None:
                    issues[str(position)] = reason
                    continue
                pair = dict(reference=j, internal=key, factor=k)
                (q, count), rates = self.calibration_ratio(i, c, key, j)
                estimate = cal.estimate(pair, q)
                if estimate is None:
                    issues[str(position)] = self._sample_reason(i, c, key, q, count, rates)
                pairs.append(pair)
                estimates.append(estimate)
            factor = pairs[0]["factor"] if len(pairs) == 1 else None
            if i in self.references:
                ppm = self.references[i].get(c)
            elif c in cal.selected_internals(self, i) and self.items[i].get("role", "sample") == "sample":
                ppm = cal.internal_value(self, i, c)
            else:
                ppm = cal.median_valid(estimates)
            out[c] = dict(row, ratio=ratio, mean_ratio=mean_ratio, mean_ratio_n=paired_n,
                          ppm=ppm, factor=factor, two_se=2 * row["sd"] / row["n"] ** .5)
            if issues:
                out[c]["pair_issues"] = issues
            if self.cal.get("references") or self.cal.get("internals"):
                out[c]["pairs"] = [dict(p, ppm=v) for p, v in zip(pairs, estimates)]
        return out

    def _fft(self, i, c):
        item = self.items[i]
        if item.get("unmarked"):
            return dict(spectrum([], [], None), error="Укажите интервалы фона и сигнала.")
        trace = self.trace(i)
        cut = blanks.cut(item, trace) if item.get("role") == "blank" else window(item["signal"])
        observed = blanks.selection(item, trace) if item.get("role") == "blank" else item
        if masks.has_mask(observed, c):
            return dict(spectrum(trace["time"][cut], [], item["laser"]),
                        error="БПФ недоступно для окна с исключёнными отсчётами. Выберите непрерывный участок.")
        return spectrum(trace["time"][cut], trace["channels"][c][cut], item["laser"])

    def full_signal(self, i, periods=0, smooth=0):
        """Return full acquisition stages. Display averages never change integration."""
        return self._display_signal(i, periods, smooth)

    def _display_signal(self, i, periods, smooth, kind=None):
        """Compute only the requested stage for long series, or all stages for a single record."""
        require(type(i) is int and 0 <= i < len(self.items), "Выберите измерение.")
        item, trace = self.items[i], self.trace(i)
        t = trace["time"]
        width = _display_width(t, item.get("laser"), periods, smooth)
        raw_only = item.get("role") == "blank" or item.get("unmarked")
        internal = "" if raw_only else cal.primary(self, i)
        wanted = FULL_SIGNAL_STAGES if kind is None else {kind}
        output = {key: {} for key in ("raw", "filtered", "raw_net", "background_net", "net", "ratio")}
        corrected = not raw_only and bool(wanted & {"net", "ratio"})
        stats = self.stats(i) if corrected and self._signal_drift else {}
        unavailable = [c for c, row in stats.items() if not row.get("gain_ok", True)]
        native = {}
        for c, values in trace["channels"].items():
            if "raw" in wanted:
                output["raw"][c] = _moving_mean(values, width)
            if raw_only or kind == "raw":
                continue
            filtered = filtered_values(values, item, c)
            if kind != "raw_net" and item.get("despike") and "despike" not in active_stages(item, c):
                # The native filter only replaces isolated outliers in the two
                # integration windows. A saved recipe instead owns its complete grid.
                indices = self.local_stats(i)[c]["replaced_indices"]
                filtered = _processed(values, (0, len(t) - 1), indices)
            if "filtered" in wanted:
                output["filtered"][c] = _moving_mean(masks.with_gaps(item, c, filtered), width)
            if kind == "filtered":
                continue
            baseline = self.drift.full_baseline(i, c)
            if "raw_net" in wanted:
                raw_net = [v-b for v, b in zip(values, baseline, strict=True)]
                raw_net = masks.with_gaps(item, c, raw_net)
                output["raw_net"][c] = _moving_mean(raw_net, width) if width > 1 else raw_net
            if kind == "raw_net":
                continue
            clean = [v-b for v, b in zip(filtered, baseline, strict=True)]
            clean = masks.with_gaps(item, c, clean)
            if "background_net" in wanted:
                output["background_net"][c] = _moving_mean(clean, width)
            if corrected:
                row = stats.get(c, {})
                gain = row.get("gain", 1.)
                net = [v * gain if v is not None else None for v in clean] if gain != 1 else clean
                if row.get("level_slope"):
                    # The spot fit belongs to its signal interval. Never extrapolate
                    # it through the background, washout or other spots in this file.
                    net[window(item["signal"])] = self.drift.signal(i, c)
                output["net"][c] = _moving_mean(net, width) if width > 1 else net
                if width > 1 and item.get("masks") and "ratio" in wanted:
                    native[c] = net
        invalid = 0
        if "ratio" in wanted:
            denominator = output["net"].get(internal)
            if denominator is not None:
                invalid = sum(d is not None and d <= 0 for d in denominator)
            elif internal:
                invalid = len(t)
            for c, values in output["net"].items():
                if denominator is None or internal in unavailable or c in unavailable:
                    output["ratio"][c] = [None] * len(t)
                else:
                    x, y = _paired_grid(item, native, output["net"], c, internal,
                                        (lambda v: _moving_mean(v, width)) if native else None)
                    output["ratio"][c] = [v/d if v is not None and d and d > 0 else None for v, d in zip(x, y)]
        return dict(output, time=t.copy(), width=width, internal=internal, invalid=invalid,
                    gain_unavailable=unavailable)

    def series_signals(self, kind, smooth=0, periods=0, *, indices=None):
        """One native-grid record per integration, including repeated uses of a trace.

        Sliding display averages apply to full-record stages only. Concentrations
        use the integration's own calibration and complete profile bins.
        """
        require(isinstance(kind, str) and (kind == "ppm" or kind in FULL_SIGNAL_STAGES),
                "Неизвестный вид сигнала серии.")
        traces, missing, invalid = [], [], 0
        selected = set(indices) if indices is not None else None
        for i, item in enumerate(self.items):
            if selected is not None and i not in selected:
                traces.append({})
                continue
            channels = self.trace(i)["channels"]
            values = {}
            if kind == "raw" and not smooth and not periods:
                values = {c: v.copy() for c, v in channels.items()}
            elif kind == "raw" or (item.get("role") != "blank" and not item.get("unmarked")):
                if kind == "ppm":
                    values, count = self._series_ppm(i)
                    invalid += count
                elif kind != "ratio" or cal.primary(self, i) in channels:
                    full = self._display_signal(i, periods, smooth, kind)
                    values = full[kind]
                    if kind == "ratio":
                        invalid += full["invalid"]
                        if (not any((v or 0) > 0 for v in full["net"][full["internal"]])
                                or full["internal"] in full["gain_unavailable"]):
                            values = {}
            if not values:
                missing.append(i)
            traces.append(values)
        return dict(traces=traces, missing=missing, invalid=invalid)

    def _series_ppm(self, i):
        item = self.items[i]
        if (i in self.references or item.get("role", "sample") != "sample"
                or not cal.assigned(self, i) or not cal.selected_internals(self, i)):
            return {}, 0
        profile, groups, used = self._profile(i, item.get("periods", 0))
        if not used:
            return {}, 0
        # Count a lost native scan only once, and only when no usable pair
        # has a positive internal signal. One bad denominator may be redundant.
        invalid = sum(len(groups[k]) if groups else 1 for k in range(len(profile["time"]))
                      if all((profile["net"][c][k] or 0) <= 0 for c in used)
                      and any(profile["net"][c][k] is not None for c in used))
        if not any(v is not None for values in profile["ppm"].values() for v in values):
            return {}, invalid
        first, last = item["signal"]
        n = len(self.trace(i)["time"])
        available = {}
        if groups and item.get("masks"):
            for key in used:
                available[key] = bytearray(n)
                for lo, hi in masks.valid_runs(item, key):
                    available[key][lo:hi + 1] = b"\x01" * (hi - lo + 1)
        result = {}
        for c, values in profile["ppm"].items():
            native = [None] * n
            if groups:
                for indices, value in zip(groups, values):
                    native[first + indices[0]:first + indices[-1] + 1] = [value] * len(indices)
                if available:
                    native = masks.with_gaps(item, c, native)
                    internals = {p["internal"] for p in cal.factors(self, i, c)}
                    for j in range(first, last + 1):
                        if native[j] is not None and not any(available[key][j] for key in internals):
                            native[j] = None
            else:
                native[first:last + 1] = values
            result[c] = native
        return result, invalid

    def profile(self, i, periods=0):
        """Bin net CPS before forming ratios. Do not retain partial last bins."""
        return self._profile(i, periods)[0]

    def _profile(self, i, periods):
        """Also return native bin membership and the internal channels used."""
        s = self.items[i]
        if s.get("unmarked"):
            return dict(time=[], elapsed=[], distance=[], net={}, ratio={}, ppm={}), None, set()
        cut = window(s["signal"])
        tr = self.trace(i)
        t = tr["time"][cut]
        stats = self.stats(i)
        net = native = {c: self.signal(i, c) for c in tr["channels"]}
        require(type(periods) is int and periods in PERIODS, "Неизвестное окно.")
        groups = None
        if periods:
            require(s["laser"], "Сначала укажите частоту лазера.")
            dt = (t[-1] - t[0]) / (len(t) - 1)
            require(max(abs((b - a) / dt - 1) for a, b in zip(t, t[1:])) <= .02 + 1e-12,
                    "Для усреднения нужен равномерный шаг (отклонение до 2 %).")
            length = periods / s["laser"]
            require(length / dt >= 2 - 1e-9, "Меньше двух отсчётов в окне. Увеличьте число периодов.")
            bins = defaultdict(list)
            full = int((t[-1] - t[0] + dt) / length + 1e-9)
            require(full >= 2, "Слишком длинное окно для выбранного интервала.")
            for j, time in enumerate(t):
                k = int((time - t[0]) / length + 1e-9)
                if k < full:
                    bins[k].append(j)
            groups = list(bins.values())

            def average(values):
                return _bin_means(values, groups)

            t = average(t)
            net = {c: average(v) for c, v in net.items()}
        elapsed = [v - tr["time"][cut.start] for v in t]
        distance = [v * s["speed"] for v in elapsed] if s["speed"] and s["kind"] == "profile" else []
        ic = cal.primary(self, i)
        ratios, ppm, used = {}, {}, set()
        for c in net:
            paired = {}
            def rates(key):
                if key not in paired:
                    paired[key] = _paired_grid(s, native, net, c, key, average if groups else None)
                return paired[key]
            ok = cal.valid_channel(stats, c) and cal.valid_channel(stats, ic)
            ratios[c] = ([v / d if v is not None and d and d > 0 else None for v, d in zip(*rates(ic))]
                         if ok else [None] * len(t))
            pairs = cal.factors(self, i, c)
            used.update(p["internal"] for p in pairs)
            from . import downhole
            terms = []
            for p in pairs:
                key = p["internal"]
                if downhole.applies(self, i):
                    model, _ = downhole.select(self, i, p["reference"], c, key)
                    x, y = downhole.corrected(self, i, c, key, model, analyte=native[c], internal=native[key])
                    if groups:
                        corrected = {c: x, key: y}
                        x, y = _paired_grid(s, corrected, {k: average(v) for k, v in corrected.items()},
                                            c, key, average)
                else:
                    x, y = rates(key)
                terms.append((p, x, y))
            ppm[c] = ([cal.median_valid(cal.pair_value(p, x[j], y[j]) for p, x, y in terms)
                       for j in range(len(t))] if terms else [None] * len(t))
        profile = dict(time=t, elapsed=elapsed, distance=distance, net=net, ratio=ratios, ppm=ppm)
        return profile, groups, used


def sparkline(trace, count=44):
    data = list(trace["channels"].values())
    n = len(trace["time"])
    stride = max(1, n // count)
    return [sum(col[j] for col in data) for j in range(0, n, stride)]
