"""Fast diagnostics, kept separate from exported quantitative estimates."""
from math import sqrt
from statistics import fmean, median, stdev
from . import calibration as cal, masks, review


def background_comparison(a, index, channel):
    """Compare counterfactual reductions. No alternative is committed or selected."""
    from .analysis import Analysis, active_stages
    from .drift import enabled
    if a.items[index].get("unmarked"):
        raise ValueError("Сначала задайте фон и сигнал.")
    internal = cal.primary(a, index)
    if any("background" in active_stages(item, c) for item in a.items
           for c in (channel, internal) if c):
        raise ValueError("Для сравнения отключите сохранённую модель фона плагина.")
    rows = []
    for model, statistic in (("local", "mean"), ("local", "median"), ("linear", "mean"),
                             ("series", "mean"), ("robust", "mean"), ("poisson", "mean")):
        settings = dict(a.settings, items=[dict(s, background=statistic) for s in a.items])
        for item in settings["items"]:
            item.pop("local_background", None)
        config = dict(settings.get("drift", {}), background=model)
        if model != "poisson":
            config.pop("pool", None)
        settings["drift"] = config if enabled(config) else {}
        variant = Analysis(a.raw, settings)
        result = variant.results(index)[channel]
        start, end = a.items[index]["signal"]
        ratios = variant.full_signal(index)["ratio"].get(channel, [])
        valid = [v for v in ratios[start:end+1] if v is not None]
        rows.append([statistic if model == "local" else model, result["bg"], result["net"],
                     result.get("ratio"), fmean(valid) if valid else None, median(valid) if valid else None,
                     len(valid), result["ppm"] if review.sample(a, index)
                     and channel not in cal.selected_internals(a, index) else None, result.get("status", "")])
    return rows


def stability(item, trace, bounds=None):
    """Relative standard error of *raw* counts, for exploring interval edges only."""
    s = dict(item, signal=bounds["signal"]) if bounds else item
    for channel, values in trace["channels"].items():
        sample = [values[i] for i in masks.valid_indices(s, channel)]
        n = len(sample)
        mean = fmean(sample) if n else 0
        se = stdev(sample) / sqrt(n) if n > 1 else None
        yield channel, n, 100 * se / abs(mean) if mean and se is not None else None


def inspect_series(a, states, min_count=5, rsd_limit=30, saturation=None, *, calibration=True, channel=None):
    """Review candidates, never a rejection rule. All thresholds come from the form."""
    for i, item in enumerate(a.items):
        if not item.get("included", True) or item.get("role") == "blank" or item.get("unmarked"):
            continue
        reasons = []
        if states[i] in ("stale", "error", "partial", "not_calculated", "qc_warning"):
            reasons.append(review.LABELS[states[i]])
        if calibration and review.sample(a, i):
            if not cal.assigned(a, i, channel):
                by_kind = "reference_ids" not in item and a.cal.get("reference_mode") == "kind"
                reasons.append("Нет эталона того же типа" if by_kind else "Нет внешнего эталона")
            elif "reference_ids" not in item:
                reasons.append(review.automatic_label(a))
            internal = cal.selected_internals(a, i)
            if not internal or not all(cal.internal_value(a, i, c) for c in internal):
                reasons.append("Не задан ВС или его содержание")
        if min_count > item["bg"][1]-item["bg"][0]+1:
            reasons.append("Короткое окно фона")
        if reasons:
            yield i, "", " · ".join(reasons)
        if channel and channel not in a.trace(i)["channels"]:
            yield i, channel, "Нет канала"
        for key, values in a.trace(i)["channels"].items():
            if channel and channel != key:
                continue
            issues = []
            sig = [values[j] for j in masks.valid_indices(item, key)]
            bg = values[item["bg"][0]:item["bg"][1]+1]
            if len(sig) < min_count:
                issues.append("Мало отсчётов сигнала")
            for sample, caption in ((sig, "Сигнал"), (bg, "Фон")):
                if rsd_limit and len(sample) > 1 and (mean := fmean(sample)):
                    rsd = 100 * stdev(sample)/abs(mean)
                    if rsd > rsd_limit:
                        issues.append(f"{caption} · RSD {rsd:.1f} %")
            if saturation and any(v >= saturation for v in sig):
                issues.append("Достигнут заданный порог CPS")
            if issues:
                yield i, key, " · ".join(issues)
