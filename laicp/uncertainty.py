"""Paired first-order propagation for a single Longerich estimate, independent of Qt."""
from copy import deepcopy
from math import hypot, isfinite, sqrt
from statistics import stdev

from . import calibration as cal
from . import reduction
from .analysis import active_stages, background_off, local_method, processed_window, saved_baseline
from .series import require
from .standards import matched_key, reference_id


def local_mean(a, i, channel):
    """Whether subtraction actually uses this channel's arithmetic window mean."""
    item = a.items[i]
    method = local_method(item, channel)
    if method:
        return method == "mean"
    return (a.settings.get("drift", {}).get("background", "local") == "local"
            and item.get("background", "mean") == "mean"
            and "background" not in active_stages(item, channel))


def _identity(a, j):
    if j not in a.references:
        return "sample"
    material = a.materials.get(j, "")
    record = a.cal.get("library", {}).get(material)
    return "reference:" + material + ":" + (reference_id(record) if record else "")


def inputs(a, i):
    """Only apply a manual uncertainty to the same nominal value, role and material."""
    rows = []
    internal = cal.selected_internals(a, i)
    for j in [i, *cal.assigned(a, i)]:
        item = a.items[j]
        identity = _identity(a, j)
        material = a.materials.get(j, "")
        record = a.cal.get("library", {}).get(material)
        # Core canonicalizes parameter mappings. Use the original acquisition
        # order for reference rows and the user's explicit priority for ISs.
        channels = internal
        if i != j:
            measured = a.trace(j)["channels"]
            channels = [c for c in measured if c in a.references[j]]
            channels.extend(sorted(a.references[j].keys() - measured.keys()))
        for c in channels:
            ppm = cal.internal_value(a, j, c)
            if not ppm:
                continue
            entry = item.get("composition_u", {}).get(c)
            u = entry[2] if entry and entry[:2] == [identity, ppm] else None
            source = None
            if record:
                key = matched_key(record["values"], c)
                if record["values"].get(key) == ppm:
                    source = record["uncertainty"].get(key)
            rows.append(dict(index=j, name=item["name"], role="sample" if i == j else "reference",
                             channel=c, material=material, ppm=ppm, source=source, u=u))
    return rows


def set_inputs(a, i, values):
    """Build a new revision. Shared reference measurements are updated once."""
    available = {(row["index"], row["channel"]): row for row in inputs(a, i)}
    require(values.keys() <= available.keys(), "Изменились составы или привязки эталонов.")
    settings = deepcopy(a.settings)
    for (j, c), u in values.items():
        item = settings["items"][j]
        entries = item.setdefault("composition_u", {})
        if u is None:
            entries.pop(c, None)
        else:
            require(type(u) in (float, int) and 0 <= u <= 1e15, "Укажите u в ppm от 0 до 10¹⁵.")
            entries[c] = [_identity(a, j), available[j, c]["ppm"], u]
        if not entries:
            del item["composition_u"]
    return settings


class Budget:
    """Cache per-window series only for the lifetime of a requested sample report."""
    def __init__(self, a, i):
        self.a, self.i = a, i
        self.entries = inputs(a, i)
        self.u = {(r["index"], r["channel"]): r["u"] for r in self.entries}
        self._data = {}
        self._ratios = {}

    def _values(self, j, c, window, rate=None):
        key = (j, c, window)
        if key not in self._data:
            a = self.a
            item, row = a.items[j], a.stats(j)[c]
            if window == "signal" and (a.settings.get("drift") or saved_baseline(item, c) is not None
                                       or local_method(item, c) == "linear"):
                values = a.signal(j, c)
            else:
                values = processed_window(a.trace(j)["channels"][c], item, c, window, row["replaced_indices"])
            # Local background is subtracted before the sensitivity correction.
            gain = row.get("gain", 1.) if window == "bg" else 1.
            self._data[key] = [v * gain if v is not None else None for v in values]
        if rate is None:
            rate = self.a.stats(j)[c]["net"]
        return [v / rate if v is not None else None for v in self._data[key]]

    def _relative(self, j, c, ic, window):
        key = (j, c, ic, window)
        if key not in self._ratios:
            rate, internal = self.a.paired_rates(j, c, ic)
            x, y = self._values(j, c, window, rate), self._values(j, ic, window, internal)
            # Var(X/meanX - Y/meanY) includes the observed within-scan covariance.
            samples = [v-w for v, w in zip(x, y) if v is not None and w is not None]
            self._ratios[key] = stdev(samples) / sqrt(len(samples))
        return self._ratios[key]

    def pair(self, j, c, ic, ppm):
        a, i = self.a, self.i
        empty = dict(u=None, two_u=None, percent=None, parts=[None]*7)
        from .downhole import applies
        if applies(a, i):
            return dict(empty, status="Для Downhole бюджет неопределённости с вкладом модели пока недоступен.")
        if any(background_off(a.items[k], ch) for k in (i, j) for ch in (c, ic)):
            return dict(empty, status="Без вычитания фона неопределённость концентрации не оценивается.")
        if a.reduction != reduction.DEFAULT:
            return dict(empty, status="Аналитическая оценка u доступна только для отношения средних.")
        if a.items[i]["trace"] == a.items[j]["trace"]:
            return dict(empty, status="Образец и эталон используют одну запись.")
        drift = a.settings.get("drift", {})
        warnings = []
        parts = []
        for k in (i, j):
            parts.append(ppm * self._relative(k, c, ic, "signal"))
            local = all(local_mean(a, k, ch) for ch in (c, ic))
            parts.append(ppm * self._relative(k, c, ic, "bg") if local else None)
        if None in parts:
            warnings.append("Модель фона принята фиксированной.")
        if any(a.items[k].get("despike") or "despike" in active_stages(a.items[k], ch)
               for k in (i, j) for ch in (c, ic)):
            warnings.append("После фильтра.")
        if any(drift.get(k) for k in ("level_spots", "spot", "profile")):
            warnings.append("Поправки фиксированы.")
        for k, channel in ((i, ic), (j, c), (j, ic)):
            u = self.u.get((k, channel))
            parts.append(ppm * u / cal.internal_value(a, k, channel) if u is not None else None)
        missing = parts[-3:].count(None)
        if missing:
            warnings.append(f"Не задано u составов — {missing} из 3.")
        total = hypot(*(x for x in parts if x is not None))
        if not isfinite(2 * total) or not isfinite(100 * total / ppm):
            return dict(empty, status="За пределами численного диапазона.")
        if not total:
            return dict(empty, parts=parts, status="Нет измеримого разброса или заданного вклада.")
        if total >= ppm:
            warnings.append("u ≥ C, линейная оценка ненадёжна.")
        if a.items[i]["kind"] == "profile":
            warnings.append("Возможна неоднородность профиля.")
        return dict(u=total, two_u=2*total, percent=100*total/ppm, parts=parts,
                    status=" ".join(warnings) or "Учтены семь вкладов.")
