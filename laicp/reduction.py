"""Time reduction of paired net signals for internal-standard calibration."""
from math import isfinite
from statistics import fmean, median


DEFAULT = "ratio_means"
MODES = {
    DEFAULT: "Отношение средних",
    "mean_ratios": "Среднее отношений",
    "median_ratios": "Медиана отношений",
}


def valid_pairs(analyte, internal):
    return ((x, y) for x, y in zip(analyte, internal, strict=True)
            if x is not None and y is not None and y > 0)


def pointwise(mode, analyte, internal):
    """Reduce only simultaneous readings. Keep signed analyte residuals.

    An IS at or below its modelled background cannot normalize that scan.
    N counts the paired readings actually used, before any averaging for display.
    """
    aggregate = {"mean_ratios": fmean, "median_ratios": median}[mode]
    ratios = [x / y for x, y in valid_pairs(analyte, internal)]
    n = len(ratios)
    if n < 2 or not all(map(isfinite, ratios)):
        return None, n
    try:
        q = aggregate(ratios)
    except OverflowError:
        return None, n
    return (q if isfinite(q) else None), n
