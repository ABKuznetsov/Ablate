"""Opt-in linear downhole fractionation model for spot concentrations."""
from dataclasses import dataclass
from math import isfinite
from statistics import fmean

from . import reduction

TITLE = ("Фракционирование в точках · Downhole", "Spot fractionation · Downhole")
TIP = ("Линейная поправка по назначенному эталону. Используйте одинаковые условия абляции и одинаковое начало окон сигнала.",
       "Linear correction fitted to the assigned reference. Use matching ablation conditions and aligned signal starts.")
DOI = "https://doi.org/10.1029/2009GC002618"


@dataclass(frozen=True)
class Model:
    start: float
    end: float
    t0: float
    ratio: float
    slope: float
    n: int
    r2: float | None

    def factor(self, t):
        return 1 + self.slope * (t - self.t0) / self.ratio


def applies(a, i):
    return a.settings.get("drift", {}).get("downhole", False) and a.items[i]["kind"] == "spot"


def times(a, i):
    lo, hi = a.items[i]["signal"]
    t = a.trace(i)["time"][lo:hi+1]
    return [v - t[0] for v in t]


def fit(a, j, c, ic):
    from .trends import line
    item = a.items[j]
    if item["kind"] != "spot" or item.get("unmarked"):
        return None
    x, y = a.signal(j, c), a.signal(j, ic)
    t = times(a, j)
    points = [(z, v/d) for z, v, d in zip(t, x, y, strict=True) if v is not None and d is not None and d > 0]
    if len(points) < 3 or not all(isfinite(q) for _, q in points):
        return None
    z, q = zip(*points)
    try:
        trend = line(z, q)
    except (ArithmeticError, ValueError):
        return None
    if trend["y0"] <= 0:
        return None
    model = Model(t[0], t[-1], trend["t0"], trend["y0"], trend["slope"], len(points), trend["r2"])
    return model if all(isfinite(model.factor(v)) and model.factor(v) > 0 for v in (t[0], t[-1])) else None


def select(a, i, j, c, ic):
    """A pair must have matching spot records and a model covering both windows."""
    from .analysis import background_off
    sample, reference = a.items[i], a.items[j]
    if reference["kind"] != "spot":
        return None, "Downhole: нужен внешний эталон, измеренный в точке."
    if i != j and sample["trace"] == reference["trace"]:
        return None, "Downhole: образцу и эталону нужны отдельные записи."
    laser, standard = sample.get("laser"), reference.get("laser")
    if laser and standard and laser != standard:
        return None, "Downhole: частоты лазера образца и эталона различаются."
    if any(c not in a.trace(k)["channels"] or ic not in a.trace(k)["channels"] for k in (i, j)):
        return None, "Downhole: нет канала аналита или ВС."
    if any(background_off(a.items[k], ch) for k in (i, j) for ch in (c, ic)):
        return None, "Downhole: вычтите фон у аналита и ВС в образце и эталоне."
    model = a.downhole_fit(j, c, ic)
    if model is None:
        return None, "Downhole: по эталону нет пригодной положительной линейной модели."
    time = a.trace(i)["time"]
    lo, hi = sample["signal"]
    duration = time[hi] - time[lo]
    if duration > model.end + 1e-9 * max(1, model.end):
        return None, "Downhole: окно образца выходит за время модели эталона."
    return model, ""


def corrected(a, i, c, ic, model, *, analyte=None, internal=None):
    x = a.signal(i, c) if analyte is None else analyte
    y = a.signal(i, ic) if internal is None else internal
    return ([v / model.factor(min(t, model.end)) if v is not None else None
             for t, v in zip(times(a, i), x, strict=True)], y)


def reduce(a, i, c, ic, model):
    x, y = corrected(a, i, c, ic, model)
    common = [(v, d) for v, d in zip(x, y, strict=True) if v is not None and d is not None]
    n = len(common)
    r = fmean(v for v, _ in common) if n >= 2 else None
    s = fmean(d for _, d in common) if n >= 2 else None
    if a.reduction != reduction.DEFAULT:
        q, n = reduction.pointwise(a.reduction, x, y)
    else:
        q = r/s if r is not None and s and s > 0 else None
        q = q if q is not None and isfinite(q) else None
    return (q, n), (r, s)

