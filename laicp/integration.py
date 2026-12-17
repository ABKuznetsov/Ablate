"""Preview one pair of integration intervals on each selected measurement."""

from bisect import bisect_left
from collections.abc import Sequence
from math import ulp
from statistics import fmean
from sys import float_info

from .analysis import Analysis
from .series import require


_ZONES = {"bg": "Фон", "signal": "Сигнал"}


class WindowPreview:
    """Read-only feedback during a drag. Use raw scans, even for hidden channels."""

    def __init__(self, trace, channel, pair):
        self.channels = trace["channels"]
        self.active = self.channels[channel]
        start, end = pair
        self.left, self.stop = start, end + 1
        self.mean = fmean(self.active[start:end+1])
        self.maxima = {key: max(v[start:end+1]) for key, v in self.channels.items()}

    def measure(self, pair):
        start, end = pair
        stop = end + 1
        # A tenfold jump is a visual cue only. Never remove the new peak.
        ranges = [(a, b) for a, b in ((start, min(stop, self.left)),
                                       (max(start, self.stop), stop)) if a < b]
        ratio, channel = 0., None
        if ranges:
            for key, prior in self.maxima.items():
                if prior <= 0:
                    continue
                v = self.channels[key]
                incoming = max(max(v[a:b]) for a, b in ranges)
                if incoming >= 10 * prior and incoming / prior > ratio:
                    ratio, channel = incoming / prior, key
        return dict(before=self.mean, after=fmean(self.active[start:stop]),
                    peak_channel=channel, peak_ratio=ratio if channel else None)


def _separate(bg, signal):
    return bg[1] < signal[0] or signal[1] < bg[0]


def _nearest(times, target):
    """As in the single-analysis editor, a tie selects the later sample."""
    i = bisect_left(times, target)
    # Decimal midpoints such as 0.15 can be one binary step off centre.
    if i and target - times[i-1] + 2 * ulp(target) < times[i] - target:
        return i - 1
    return i


def edit_interval(times, pair, field, value) -> list[int]:
    """Snap one edit in seconds to a new inclusive pair on the original time grid."""
    require(field in ("start", "end", "duration"), "Неизвестный параметр интервала.")
    require(type(value) in (float, int) and abs(value) <= float_info.max,
            "Введите конечное число секунд.")
    require(isinstance(times, Sequence) and len(times) >= 2
            and all(type(t) in (float, int) and abs(t) <= float_info.max for t in times)
            and all(times[j-1] < times[j] for j in range(1, len(times))),
            "Нужны хотя бы два отсчёта со строго возрастающим временем.")
    require(isinstance(pair, (list, tuple)) and len(pair) == 2 and all(type(j) is int for j in pair)
            and 0 <= pair[0] < pair[1] < len(times), "Проверьте исходные границы интервала.")
    start, end = pair
    target = value
    if field == "duration":
        require(value > 0, "Длительность должна быть положительной.")
        target = times[start] + value
    # Permit arithmetic round-off, bounded by the local sampling interval
    # even on grids with very small steps or a large absolute time origin.
    require(abs(target) <= float_info.max, "Время вне пределов записи.")
    tolerance = 4 * ulp(max(1, abs(target)))
    require(times[0] - target <= min(tolerance, (times[1] - times[0]) / 4)
            and target - times[-1] <= min(tolerance, (times[-1] - times[-2]) / 4),
            "Время вне пределов записи.")
    index = _nearest(times, max(times[0], min(times[-1], target)))
    if field == "start":
        start = index
    else:
        end = index
    require(start < end, "В интервале нужны хотя бы два отсчёта. Начало должно быть раньше конца.")
    return [start, end]


def plan(analysis, windows: dict, role="all", kind="all") -> list[dict]:
    """Return inclusive bounds and row diagnostics without recording any edits."""
    require(role in ("all", "sample", "reference"), "Неизвестная роль измерения.")
    require(kind in ("all", "spot", "profile"), "Неизвестный тип измерения.")
    validate_windows(windows)
    return _planned_rows(analysis, windows, role, kind)


def validate_windows(windows):
    require(isinstance(windows, dict) and windows.keys() == _ZONES.keys(),
            "Укажите интервалы фона и сигнала.")
    for key, label in _ZONES.items():
        bounds = windows[key]
        require(isinstance(bounds, (list, tuple)) and len(bounds) == 2
                and all(type(t) in (float, int) and abs(t) <= float_info.max for t in bounds),
                f"{label}. Укажите две границы в секундах.")
        require(bounds[0] < bounds[1], f"{label}. Начало интервала должно быть раньше конца.")
    require(_separate(windows["bg"], windows["signal"]), "Фон и сигнал не должны пересекаться.")


def _planned_rows(analysis, windows, role, kind):
    rows = []
    items = list(analysis.items)
    check_profiles = []
    for i, item in enumerate(analysis.items):
        if item.get("role") == "blank" or (kind != "all" and item["kind"] != kind):
            continue
        category = "reference" if i in analysis.references else item.get("role", "sample")
        if role != "all" and category != role:
            continue
        times = analysis.trace(i)["time"]
        row = dict(index=i, bg=None, signal=None, error="")
        rows.append(row)
        errors = []
        for key, label in _ZONES.items():
            start, end = windows[key]
            if start < times[0] or end > times[-1]:
                errors.append(f"{label} вне пределов записи ({times[0]:.8g}–{times[-1]:.8g} с).")
                continue
            a, b = _nearest(times, start), _nearest(times, end)
            if a == b:
                errors.append(f"{label}. В интервале нужны хотя бы два отсчёта.")
                continue
            row[key] = [a, b]
        if errors:
            row["error"] = " ".join(errors)
        elif not _separate(row["bg"], row["signal"]):
            row["error"] = "После привязки к отсчётам интервалы фона и сигнала пересекаются."
        else:
            items[i] = dict(item, bg=row["bg"], signal=row["signal"])
            if item.get("periods", 0):
                check_profiles.append(row)

    if check_profiles:
        preview = Analysis(analysis.raw, dict(analysis.settings, items=items))
        for row in check_profiles:
            i = row["index"]
            try:
                preview.profile(i, items[i]["periods"])
            except ValueError as exc:
                row["error"] = str(exc)
    return rows
