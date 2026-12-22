"""Explain SDK results and expose the native readings used to calculate them."""
from dataclasses import dataclass
from math import isfinite, sqrt
from statistics import fmean, stdev

from . import blanks, calibration as cal, masks, reduction, units
from .analysis import active_stages, local_line, processed_window, saved_baseline, window
from .series import require

_STATS = {
    "n": ("Число отсчётов", "Reading count", "N = count(Xᵢ)", ""),
    "bg": ("Применённый фон", "Applied background", "mean(Bᵢ)", "CPS"),
    "mean": ("Средний сигнал", "Mean signal", "mean(Xᵢ)", "CPS"),
    "net": ("Чистый сигнал", "Net signal", "mean(Sᵢ)", "CPS"),
    "sd": ("Стандартное отклонение", "Standard deviation", "SD = √(Σ(Sᵢ − mean(S))² / (N − 1))", "CPS"),
    "rsd": ("Относительное стандартное отклонение", "Relative standard deviation", "RSD = 100 × SD / mean(S)", "%"),
    "se": ("Стандартная ошибка среднего", "Standard error of the mean", "SE = SD / √N", "CPS"),
    "two_se": ("Удвоенная стандартная ошибка", "Twice the standard error", "2SE = 2 × SD / √N", "CPS"),
    "gain": ("Множитель поправки чувствительности", "Sensitivity correction gain", "g = median(R) / R(t)", ""),
    "bg_local": ("Локальный фон", "Local background", "B", "CPS"),
    "net_before": ("Чистый сигнал до поправок серии", "Net signal before series correction", "mean(Sᵢ)", "CPS"),
    "replaced": ("Отсчётов заменено фильтром", "Readings replaced by filter", "count(Xᵢ ≠ rawᵢ)", ""),
}
_RATIO_FORMULAS = {
    "ratio_means": "Q = mean(Aᵢ) / mean(Iᵢ)",
    "mean_ratios": "Q = mean(Aᵢ / Iᵢ)",
    "median_ratios": "Q = median(Aᵢ / Iᵢ)",
}
_RATIO = {"ratio", "mean_ratio", "mean_ratio_n"}
_NORMALIZED = {"normalized", "normalized_sd", "normalized_rsd", "normalized_se",
               "normalized_two_se", "normalized_threshold"}
_CONCENTRATION = {"ppm", "factor", "u", "two_u", "u_percent", "pair_threshold", "lod", "loq", "reporting"}
DIAGNOSTICS = {
    "net_threshold": ("threshold_net", "Оценочный порог сигнала", "Estimated signal threshold",
                      "3SD_threshold = 3 × SD_background", "CPS"),
    "detection_raw_threshold": ("threshold_raw", "Порог на исходном сигнале", "Raw-signal threshold",
                                "B̄ + 3 × SD_background", "CPS"),
    "detection_net": ("net", "Чистый до поправок", "Net before corrections", "mean(X_signal) − mean(X_background)", "CPS"),
    "detection_u_net": ("u_net", "Неопределённость типа A", "Type A uncertainty",
                        "u = √(SD_signal²/N_signal + SD_background²/N_background)", "CPS"),
    "detection_bg": ("bg", "Средний исходный фон", "Raw background mean", "mean(X_background)", "CPS"),
    "detection_bg_sd": ("bg_sd", "SD исходного фона", "Raw background SD", "SD(X_background), N−1", "CPS"),
    "detection_mean": ("mean", "Средний исходный сигнал", "Raw signal mean", "mean(X_signal)", "CPS"),
    "detection_sd": ("sd", "SD исходного сигнала", "Raw signal SD", "SD(X_signal), N−1", "CPS"),
    "detection_n_bg": ("n_bg", "Отсчёты фона", "Background readings", "count(X_background)", ""),
    "detection_n_signal": ("n_signal", "Отсчёты сигнала", "Signal readings", "count(X_signal)", ""),
}
_METRICS = _STATS.keys() | _RATIO | _NORMALIZED | _CONCENTRATION | DIAGNOSTICS.keys()
_PAGE_SIZE = 200


@dataclass(frozen=True)
class ResultCell:
    """Project-relative address. Measurement and reference indices are zero-based."""
    index: int
    channel: str
    metric: str
    reference: int | None = None
    internal: str = ""
    unit: str = "ppm"


def word(lang, ru, en):
    return en if lang == "en" else ru


def _indices(a, i, c):
    require(type(i) is int and 0 <= i < len(a.items), "Неизвестное измерение.")
    trace = a.trace(i)
    require(type(c) is str and c in trace["channels"], "В записи нет этого канала.")
    return a.items[i], trace


def _cell(a, target):
    require(type(target) is dict and target.keys() <= ResultCell.__dataclass_fields__.keys()
            and {"index", "channel", "metric"} <= target.keys(), "Проверьте адрес результата.")
    cell = ResultCell(**target)
    _indices(a, cell.index, cell.channel)
    require(type(cell.metric) is str and cell.metric in _METRICS and type(cell.internal) is str
            and type(cell.unit) is str and cell.unit in units.UNITS, "Неизвестный показатель или единица.")
    require(cell.reference is None or type(cell.reference) is int and cell.reference in a.references,
            "Неизвестный внешний эталон.")
    return cell


def _entry(name, value, unit=""):
    return dict(name=name, value=value, unit=unit)


def _result(title, value, unit, formula, *, inputs=(), notes=(), sources=(), pairs=()):
    return dict(title=title, value=value, unit=unit, formula=formula, inputs=list(inputs),
                notes=list(filter(None, notes)), sources=list(sources), pairs=list(pairs))


def _source(a, i, c, region, lang, *, internal="", rule="none", raw=False, local=False, reference=None):
    item, trace = _indices(a, i, c)
    lo, hi = blanks.bounds(item, trace) if region == "blank" else item[region]
    title = {
        "bg": word(lang, "Фон", "Background"), "signal": word(lang, "Сигнал", "Signal"),
        "blank": word(lang, "Холостая проба", "Instrument blank"),
    }[region]
    channels = f"{c} / {internal}" if internal else c
    if reference is not None:
        title += f" · Downhole №{reference+1}"
    return dict(title=f"№{i + 1} {item['name']} · {channels} · {title}", index=i, channel=c,
                file=trace["source"], region=region, internal=internal, rule=rule, raw=raw, local=local,
                reference=reference, start=lo, end=hi, start_s=trace["time"][lo], end_s=trace["time"][hi], count=hi-lo+1)


def _paired_source(a, i, c, ic, mode, lang, reference=None):
    if ic in a.trace(i)["channels"]:
        yield _source(a, i, c, "signal", lang, internal=ic,
                      rule="common" if mode == reduction.DEFAULT else "positive", reference=reference)
        for ch in dict.fromkeys((c, ic)):
            if a.local_stats(i)[ch]["bg"] is not None:
                yield _source(a, i, ch, "bg", lang)


def _background(a, i, c, local, lang):
    item = a.items[i]
    base = a.local_stats(i)[c]
    stages = active_stages(item, c)
    mode = base.get("local_background") or item.get("background", "mean")
    drift = a.settings.get("drift", {}) if not local else {}
    if base["bg"] is None:
        return word(lang, "Вычитание фона отключено", "Background subtraction disabled"), "Bᵢ = 0"
    if "background" in stages:
        return word(lang, "Сохранённая модель фона плагина", "Saved plugin background model"), "Bᵢ = model(tᵢ)"
    if not base.get("local_background"):
        mode = drift.get("background", "local")
        if mode == "local":
            mode = item.get("background", "mean")
        elif mode in ("series", "robust", "poisson"):
            note = a.stats(i)[c].get("status", "")
            if "оставлен локальный фон" in note or "Локальный фон вне опор" in note:
                mode = item.get("background", "mean")
            elif mode == "poisson" and "Устойчивый фон серии" in note:
                mode = "robust"
    label, formula = {
        "mean": (("Локальный средний фон", "Local mean background"), "Bᵢ = mean(X_background)"),
        "median": (("Локальный медианный фон", "Local median background"), "Bᵢ = median(X_background)"),
        "linear": (("Линейный фон", "Linear background"), "Bᵢ = B₀ + β × (tᵢ − t₀)"),
        "series": (("Интерполяция фона серии", "Series background interpolation"), "Bᵢ = interpolate(B_anchors, tᵢ)"),
        "robust": (("Робастная модель фона", "Robust background model"), "Bᵢ = model_robust(tᵢ)"),
        "poisson": (("Счётная модель фона", "Counting background model"), "Bᵢ = model_Poisson(tᵢ)"),
    }.get(mode, (("Локальный фон", "Local background"), "Bᵢ = B_local"))
    return word(lang, *label), formula


def _stats(a, cell, lang):
    i, c, metric = cell.index, cell.channel, cell.metric
    ru, en, formula, unit = _STATS[metric]
    item = a.items[i]
    if item.get("role") == "blank":
        values = dict(zip(("n", "mean", "sd", "two_se", "rsd"),
                          next(r[1:] for r in blanks.inspect(a, i)[1] if r[0] == c)))
        if metric == "sd":
            formula = "SD = √(Σ(Xᵢ − mean(X))² / (N − 1))"
        elif metric == "rsd":
            formula = "RSD = 100 × SD / mean(X), mean(X) > 0"
        return _result(word(lang, ru, en), values.get(metric), unit, formula,
                       inputs=[_entry("N", values["n"]), _entry("mean(X)", values["mean"], "CPS"),
                               _entry("SD(X)", values["sd"], "CPS")],
                       sources=[_source(a, i, c, "blank", lang, raw=True)])
    row = a.stats(i)[c]
    local = metric in ("bg_local", "net_before")
    data = a.local_stats(i)[c] if local else row
    bg, bg_formula = _background(a, i, c, local, lang)
    n, sd = data["n"], data["sd"]
    defaults = {"gain": 1., "bg_local": data["bg"], "net_before": data["net"]}
    value = 2 * sd / n ** .5 if metric == "two_se" else sd / sqrt(n) if metric == "se" else row.get(metric, defaults.get(metric))
    gain, slope = data.get("gain", 1), data.get("level_slope", 0)
    uses_bg = metric not in ("n", "mean", "replaced")
    sources = []
    if (uses_bg and data["bg"] is not None) or metric == "replaced":
        sources.append(_source(a, i, c, "bg", lang, local=local))
    if metric != "bg_local":
        sources.append(_source(a, i, c, "signal", lang, local=local))
    notes = [row.get("status")]
    if metric == "rsd":
        formula += ", mean(S) > 0"
        if value is None:
            notes.append(word(lang, "Среднее чистого сигнала должно быть положительным.",
                              "The net mean must be positive."))
    if uses_bg:
        notes.append(bg)
        if metric in ("bg", "bg_local"):
            formula = f"B = mean(Bᵢ)\n{bg_formula}"
        else:
            formula += f"\nSᵢ = g × (Xᵢ − Bᵢ − b × (tᵢ − t_start))\n{bg_formula}"
    if slope:
        formula += "\nb = Σ((tᵢ − t̄)(Zᵢ − Z̄)) / Σ((tᵢ − t̄)²),  Zᵢ = Xᵢ − Bᵢ"
    inputs = [_entry("N", n), _entry("mean(X)", data["mean"], "CPS"), _entry("mean(S)", data["net"], "CPS"),
              _entry("SD(S)", sd, "CPS")]
    stage = active_stages(item, c)
    if "despike" in stage:
        inputs.append(_entry(word(lang, "Фильтр плагина", "Plugin filter"),
                             f"{stage['despike']['id']} {stage['despike']['version']}"))
    elif item.get("despike"):
        from .series import DEFAULT_DESPIKE_THRESHOLD
        threshold = item.get("despike_threshold", DEFAULT_DESPIKE_THRESHOLD)
        formula += "\nHampel: Mᵢ = median(rawᵢ₋₃…rawᵢ₊₃),  Lᵢ = k × 1.4826 × median(|rawⱼ − Mᵢ|)"
        notes.append(word(lang, "Изолированные выбросы за порогом заменены медианой окна.",
                          "Isolated readings beyond the limit are replaced with the window median."))
        inputs.append(_entry("k", threshold))
    if uses_bg:
        inputs.extend((_entry("B", data["bg"], "CPS"), _entry("b", slope, "CPS/s"), _entry("g", gain)))
        if "local_origin" in data:
            origin, level = data["local_origin"]
            inputs.extend((_entry("t₀", origin, "s"), _entry("B₀", level, "CPS"),
                           _entry("β", data["local_slope"], "CPS/s")))
        elif bg_formula == "Bᵢ = B₀ + β × (tᵢ − t₀)":
            from .trends import line
            trace = a.trace(i)
            samples = processed_window(trace["channels"][c], item, c, "bg", data["replaced_indices"])
            fit = line(trace["time"][window(item["bg"])], samples)
            inputs.extend((_entry("t₀", fit["t0"], "s"), _entry("B₀", fit["y0"], "CPS"),
                           _entry("β", fit["slope"], "CPS/s")))
        if counting := data.get("count_background"):
            formula += "\nB_node = counts / exposure"
            inputs.extend((_entry("counts", counting["counts"]), _entry("exposure", counting["exposure"], "s"),
                           _entry("B_node", counting["rate"], "CPS")))
        control = a.settings.get("drift", {}).get(a.items[i]["kind"]) if not local else ""
        if control:
            from .drift import interpolate
            kind = a.items[i]["kind"]
            points, target, _ = a.drift.responses(kind, c)
            inputs.append(_entry(word(lang, "Материал контроля", "Sensitivity reference"), control))
            if points and row.get("gain_ok"):
                time = a.drift._centre(i, c)
                inputs.extend((_entry("t", time, "s"), _entry("median(R)", target, "CPS"),
                               _entry("R(t)", interpolate(points, time), "CPS")))
                inputs.extend(_entry(f"R({time})", level, "CPS") for time, level in points)
                formula += "\ng = median(R) / R(t),  R(t) = interpolate(R_controls, t)"
    substitutions = {"rsd": f"100 × {sd!r} / {data['net']!r}",
                     "se": f"{sd!r} / √{n}", "two_se": f"2 × {sd!r} / √{n}"}
    if value is not None and metric in substitutions:
        formula += f"\n= {substitutions[metric]} = {value!r}"
    return _result(word(lang, ru, en), value, unit, formula, inputs=inputs, notes=notes, sources=sources)


def _ratio(a, cell, lang):
    from .series_results import _normalized
    from .result_columns import signal_columns

    i, c, metric = cell.index, cell.channel, cell.metric
    ic = cell.internal or cal.primary(a, i)
    mode = a.reduction if metric == "ratio" else "mean_ratios"
    title = word(lang, "Отношение к ВС", "Internal-standard ratio")
    formula, note = _RATIO_FORMULAS[mode], ""
    if ic not in a.trace(i)["channels"]:
        return _result(title, None, "", formula, notes=[word(lang, "ВС отсутствует в записи", "IS channel unavailable")])
    _, count = (a.reduced_pair(i, c, ic) if metric == "ratio" else
                reduction.pointwise(mode, a.signal(i, c), a.signal(i, ic)))
    x, y = a.paired_rates(i, c, ic)
    inputs = [_entry(word(lang, "Внутренний стандарт", "Internal standard"), ic), _entry("N", count)]
    if mode == reduction.DEFAULT:
        inputs.extend((_entry("mean(A)", x, "CPS"), _entry("mean(I)", y, "CPS")))
    else:
        positives = [v for _, v in reduction.valid_pairs(a.signal(i, c), a.signal(i, ic))]
        if positives:
            inputs.append(_entry("mean(I) · Iᵢ > 0", fmean(positives), "CPS"))
    units_label = ""
    if metric in _RATIO:
        value = a.results(i)[c][metric] if ic == cal.primary(a, i) else a.reduced_ratio(i, c, ic)
        if metric == "mean_ratio_n":
            title = word(lang, "Число отношений", "Ratio count")
            formula, value = "N = count(Aᵢ / Iᵢ)", count or 0
    else:
        kind = {"normalized_two_se": "error", "normalized_threshold": "lod"}.get(metric, "value")
        value, note = next((v, n) for ch, v, n in _normalized(a, i, ic, kind) if ch == c)
        if metric in ("normalized_sd", "normalized_rsd", "normalized_se", "normalized_two_se"):
            stats = signal_columns(a, i, ic, [c], ["sd", "se", "error"]).get(c, {})
            sd = stats.get("sd", (None, ""))[0]
            inputs.append(_entry("SD(Aᵢ / Iᵢ)", sd))
            if metric == "normalized_sd":
                value, formula = sd, "SD(Aᵢ / Iᵢ)"
            elif metric == "normalized_rsd":
                value = 100 * sd / value if sd is not None and value is not None and value > 0 else None
                formula, units_label = "RSD = 100 × SD(Aᵢ / Iᵢ) / Q", "%"
            elif metric == "normalized_se":
                value, formula = stats.get("se", (None, ""))[0], "SE = SD(Aᵢ / Iᵢ) / √N"
            else:
                formula = "2SE = 2 × SD(Aᵢ / Iᵢ) / √N"
        if metric == "normalized_threshold":
            formula = "3SD/I = 3 × SD_background / mean(Iᵢ)"
            inputs.append(_entry("SD_background", a.stats(i)[c]["bg_sd"], "CPS"))
    note_rule = (word(lang, "Общие синхронные отсчёты", "Common simultaneous readings") if mode == reduction.DEFAULT
                 else word(lang, "Общие синхронные отсчёты с Iᵢ > 0", "Common simultaneous readings with Iᵢ > 0"))
    return _result(title, value, units_label, formula, inputs=inputs, notes=[note_rule, note],
                   sources=_paired_source(a, i, c, ic, mode, lang))


def _reference_source(a, j, c):
    from .standards import matched_key, value_info

    material = a.materials.get(j, "")
    card = a.cal.get("library", {}).get(material)
    if not card:
        return material
    info = value_info(card, matched_key(card["values"], c))
    if card["values"].get(matched_key(card["values"], c)) != a.references[j].get(c):
        return " · ".join(filter(None, (material, "Ручное значение / Manual value")))
    return " · ".join(filter(None, (material, info["source"], info["revision"])))


def _concentration(a, cell, lang):
    from .detection import pair_threshold
    from .longerich import DOI, estimates
    from .uncertainty import Budget

    i, c, metric, j, ic = cell.index, cell.channel, cell.metric, cell.reference, cell.internal
    ppm_label = units.title(cell.unit)
    row = a.results(i)[c]
    concentration = word(lang, "Концентрация", "Concentration")
    if i in a.references or c in cal.selected_internals(a, i):
        source = _reference_source(a, i, c)
        known = row["ppm"] if metric == "ppm" and (j is None or c == ic) else None
        return _result(concentration, units.convert(known, cell.unit), ppm_label, "",
                       inputs=[_entry("C", known, "ppm")],
                       notes=[word(lang, "Заданное содержание", "Assigned concentration"), source])

    if metric in ("loq", "reporting") or metric == "lod" and j is None:
        return _result(metric.upper(), None, ppm_label, "", notes=[
            word(lang, "Предел не задан методикой", "Limit is missing from the method")])

    selected = [p for p in estimates(a, i, c, Budget(a, i)) if (j is None or p["j"] == j)
                and (not ic or p["ic"] == ic)]
    usable = [p for p in selected if p["ppm"] is not None]
    primary = selected[0] if j is not None and selected else usable[0] if len(usable) == 1 else {}
    pair_results, sources = [], []
    equation = "C = Q_sample × K\nK = (C_IS,sample × C_A,ref / C_IS,ref) / Q_ref"
    for p in selected:
        ref, internal = p["j"], p["ic"]
        x, y, xr, yr, ci, cr, cir = p["terms"]
        inputs = [_entry("N_sample", p["ratio_count"]), _entry("N_ref", p["ref_ratio_count"]),
                  _entry("Q_sample", p["ratio"]), _entry("Q_ref", p["ref_ratio"])]
        if a.reduction == reduction.DEFAULT:
            inputs.extend([_entry("mean(A_sample)", x, "CPS"), _entry("mean(I_sample)", y, "CPS"),
                           _entry("mean(A_ref)", xr, "CPS"), _entry("mean(I_ref)", yr, "CPS")])
        inputs.extend([_entry("C_IS,sample", ci, "ppm"), _entry("C_A,ref", cr, "ppm"),
                       _entry("C_IS,ref", cir, "ppm"), _entry("K", p["factor"], "ppm")])
        if model := p["downhole"]:
            inputs.extend(_entry(f"Downhole · {key}", model[key], unit) for key, unit in
                          (("t0", "s"), ("end", "s"), ("ratio", ""), ("slope", "1/s"), ("n", ""), ("r2", "")))
        pair_results.append(dict(reference=ref, internal=internal,
                                 title=f"№{ref + 1} {a.items[ref]['name']} · {internal}",
                                 value=p["ppm"], unit="ppm", status=p["status"], inputs=inputs,
                                 assigned_sources=[_reference_source(a, ref, ch) for ch in (c, internal)]))
        for k in (i, ref):
            if not a.items[k].get("unmarked") and c in a.trace(k)["channels"]:
                sources.extend(_paired_source(a, k, c, internal, a.reduction, lang, ref if model else None))

    notes, inputs = [DOI], []
    if metric == "ppm":
        value = row["ppm"] if j is None else primary.get("ppm")
        if j is None and len(usable) > 1:
            equation = "C = median(C₁, …, Cₙ)\nCₖ = Q_sample,k × Kₖ\n" + equation.split("\n", 1)[1]
    elif metric == "factor":
        value = primary.get("factor")
        concentration = word(lang, "Коэффициент калибровки", "Calibration factor")
    elif metric in ("lod", "pair_threshold"):
        lo, hi = a.items[i]["bg"]
        sd = stdev(a.trace(i)["channels"][c][lo:hi+1])
        value = None
        if primary.get("factor") is not None:
            value, note = pair_threshold(a, i, c, primary["j"], primary["ic"], primary["factor"], sd)
            notes.append(note)
            inputs.append(_entry("mean(I)", a.paired_rates(i, c, primary["ic"])[1], "CPS"))
        inputs.append(_entry("SD_background", sd, "CPS"))
        sources.insert(0, _source(a, i, c, "bg", lang, raw=True))
        equation = "3SD_ppm = (3 × SD_background / mean(I_sample)) × K\n" + equation.split("\n", 1)[1]
        concentration = word(lang, "Оценочный порог", "Estimated threshold")
    else:
        budget = primary.get("budget") or {}
        value = budget.get({"u_percent": "percent"}.get(metric, metric))
        if value is not None and j is not None and metric == "u_percent":
            # Series columns use u derived from the same 2u column.
            value = 100 * (budget["two_u"] / 2) / primary["ppm"]
        notes.append(budget.get("status") or word(lang, "Нет бюджета для этой ячейки", "No budget for this cell"))
        contribution_names = ("signal_sample", "bg_sample", "signal_ref", "bg_ref", "C_IS,sample", "C_A,ref", "C_IS,ref")
        inputs = [_entry(f"u({name})", part, "ppm") for name, part in zip(contribution_names, budget.get("parts", ()))]
        if budget and a.reduction == reduction.DEFAULT:
            for k in (i, primary["j"]):
                sources.extend(_source(a, k, ch, "bg", lang) for ch in (c, primary["ic"])
                               if ch in a.trace(k)["channels"])
        equation = "u(C) = √Σ(uₖ²)\n2u = 2 × u(C)\nu% = 100 × u(C) / C"
        if primary:
            inputs.append(_entry("C", primary["ppm"], "ppm"))
        concentration = word(lang, "Неопределённость концентрации", "Concentration uncertainty")
    if metric != "u_percent":
        inputs.append(_entry(word(lang, "Множитель единиц", "Display unit factor"), units.FACTORS[cell.unit]))
        value = units.convert(value, cell.unit)
    substitution = _RATIO_FORMULAS[a.reduction]
    if any(p["downhole"] for p in selected):
        from .downhole import DOI
        equation += "\nD(t) = 1 + slope × (t − t₀) / Q₀\nA′ᵢ = Aᵢ / D(tᵢ)"
        substitution = substitution.replace("Aᵢ", "A′ᵢ")
        notes.append(DOI)
    equation += "\n" + substitution
    unique = {(s["index"], s["region"], s["channel"], s["internal"], s["raw"], s["rule"], s["reference"]): s
              for s in sources}
    return _result(concentration, value, "%" if metric == "u_percent" else ppm_label, equation,
                   inputs=inputs, sources=unique.values(), notes=notes, pairs=pair_results)


def explain(a, target, lang="ru"):
    cell = _cell(a, target)
    i, c, metric = cell.index, cell.channel, cell.metric
    item, trace = _indices(a, i, c)
    rule = a.settings.get("limits", {}).get(c, {})
    if item.get("unmarked"):
        report = _result(word(lang, "Ожидаются интервалы", "Integration windows required"), None, "", "")
    elif metric in ("lod", "loq", "reporting") and metric in rule:
        value = rule[metric]
        report = _result(metric.upper() if metric != "reporting" else "RL", units.convert(value, cell.unit),
                         units.title(cell.unit), "", inputs=[_entry("C", value, "ppm")],
                         notes=[word(lang, "Предел задан методикой", "Limit specified by the method"), rule["source"]])
    elif metric in _STATS:
        report = _stats(a, cell, lang)
    elif metric in _RATIO or metric in _NORMALIZED:
        report = _ratio(a, cell, lang)
    elif metric in DIAGNOSTICS:
        report = _diagnostic(a, i, c, metric, lang)
    elif item.get("role") == "blank":
        report = _result(word(lang, "Холостая проба", "Instrument blank"), None, "", "")
    else:
        report = _concentration(a, cell, lang)
    return dict(report, metric=metric, index=i, measurement=item["name"], channel=c, file=trace["source"])


def _diagnostic(a, i, c, metric, lang):
    from .detection import detection_report

    data = detection_report(a, i)
    row = next(x for x in data["rows"] if x["channel"] == c)
    key, ru, en, formula, unit = DIAGNOSTICS[metric]
    value = row.get(key, data.get(key))
    sources = [_source(a, i, c, "blank" if data["role"] == "blank" else "bg", lang, raw=True)]
    if data["role"] != "blank" and key in ("net", "u_net", "mean", "sd", "n_signal"):
        sources.append(_source(a, i, c, "signal", lang, raw=True))
    terms = [("N_background", row.get("n_bg", data["n_bg"]), ""), ("SD_background", row["bg_sd"], "CPS"),
             ("mean(X_background)", row["bg"], "CPS"), ("N_signal", row.get("n_signal", data["n_signal"]), ""),
             ("SD_signal", row["sd"], "CPS"), ("mean(X_signal)", row["mean"], "CPS")]
    return _result(word(lang, ru, en), value if metric != "net_threshold" or value else None, unit, formula,
                   inputs=[_entry(*entry) for entry in terms], notes=[row["status"]], sources=sources)


def _baseline(a, i, c, item, times, local):
    row = a.local_stats(i)[c]
    if row["bg"] is None:
        return [0.] * len(times)
    if not local and a.settings.get("drift"):
        return a.drift.full_baseline(i, c)[window(item["signal"])]
    model = saved_baseline(item, c)
    if model is not None:
        return model[window(item["signal"])]
    if row.get("local_background") == "linear":
        return local_line(row, times)
    return [row["bg"]] * len(times)


def readings(a, source, offset, lang="ru"):
    """Page through native acquisition indices, with the exact calculation mask."""
    i, c, region = (source.get(key) for key in ("index", "channel", "region"))
    item, trace = _indices(a, i, c)
    raw, local = source.get("raw", False), source.get("local", False)
    ic, rule = source.get("internal", ""), source.get("rule", "none")
    reference = source.get("reference")
    require(type(offset) is int and offset >= 0 and type(raw) is bool and type(local) is bool
            and type(ic) is str and (not ic or ic in trace["channels"])
            and rule in ("none", "common", "positive") and bool(ic) == (rule != "none")
            and not item.get("unmarked") and (region == "blank" if item.get("role") == "blank"
                 else region in ("bg", "signal")) and (not ic or region == "signal"),
            "Проверьте адрес отсчётов.")
    model = None
    if reference is not None:
        from . import downhole
        require(type(reference) is int and reference in a.references and region == "signal" and bool(ic),
                "Проверьте адрес отсчётов Downhole.")
        model, reason = downhole.select(a, i, reference, c, ic)
        require(model is not None, reason)
    desc = _source(a, i, c, region, lang, internal=ic, rule=rule, raw=raw, local=local, reference=reference)
    lo, end = desc["start"], desc["end"]+1
    start = lo + min(offset, desc["count"])
    indices = range(start, min(start + _PAGE_SIZE, end))
    y, t = trace["channels"][c], trace["time"]
    columns = ["#", "t, s", word(lang, "Исходный, CPS", "Raw, CPS")]
    used = word(lang, "Учтён", "Used")
    if region == "blank":
        valid = set(masks.valid_indices(blanks.selection(item, trace), c))
        columns.append(used)
        rows = [[j+1, t[j], y[j], j in valid] for j in indices]
    elif region == "bg":
        if raw:
            rows = [[j+1, t[j], y[j]] for j in indices]
        else:
            columns.append(word(lang, "После фильтра, CPS", "Filtered, CPS"))
            filtered = processed_window(y, item, c, "bg", a.local_stats(i)[c]["replaced_indices"])
            rows = [[j+1, t[j], y[j], filtered[j-lo]] for j in indices]
    elif raw:
        valid = set(masks.valid_indices(item, c))
        columns.append(used)
        rows = [[j+1, t[j], y[j], j in valid] for j in indices]
    else:
        filtered = processed_window(y, item, c, "signal", a.local_stats(i)[c]["replaced_indices"])
        signal = a.signal(i, c, local=local)
        base = _baseline(a, i, c, item, t[lo:end], local)
        columns.extend([word(lang, "После фильтра, CPS", "Filtered, CPS"), "Bᵢ, CPS", "Aᵢ, CPS"])
        rows = [[j+1, t[j], y[j], filtered[j-lo], base[j-lo], signal[j-lo]] for j in indices]
        if model:
            columns.extend(["D(tᵢ)", "A′ᵢ, CPS"])
        internal = a.signal(i, ic, local=local) if ic else None
        if ic:
            iy = trace["channels"][ic]
            columns.extend([f"{ic} · " + word(lang, "Исходный, CPS", "Raw, CPS"), "Iᵢ, CPS"])
            if rule == "positive":
                columns.append("Aᵢ / Iᵢ")
        columns.append(used)
        for j, row in zip(indices, rows):
            x = signal[j-lo]
            if model:
                factor = model.factor(min(t[j]-t[lo], model.end))
                x = x/factor if x is not None else None
                row.extend((factor, x))
            keep = x is not None
            if internal is not None:
                v = internal[j-lo]
                keep = keep and v is not None and (rule == "common" or v > 0)
                row.extend([iy[j], v])
                if rule == "positive":
                    q = x / v if keep else None
                    row.append(q if q is not None and isfinite(q) else None)
            row.append(keep)
    return dict(source=desc, columns=columns, rows=rows, offset=start-lo, total=desc["count"])


def display(value):
    if value is None:
        return "—"
    if isinstance(value, float):
        return repr(value)
    return str(value)


def explanation_text(report, lang):
    lines = [f"№{report['index']+1} {report['measurement']} · {report['channel']}",
             report["file"], "", f"{report['title']} = {display(report['value'])} {report['unit']}".rstrip(),
             report["formula"], ""]
    lines.extend(f"{p['name']} = {display(p['value'])} {p['unit']}".rstrip() for p in report["inputs"])
    for pair in report["pairs"]:
        lines.extend(["", pair["title"], f"C = {display(pair['value'])} ppm · {pair['status']}"])
        lines.extend(f"{p['name']} = {display(p['value'])} {p['unit']}".rstrip() for p in pair["inputs"])
        lines.extend(dict.fromkeys(filter(None, pair["assigned_sources"])))
    if report["notes"]:
        lines.extend(["", *report["notes"]])
    if report["sources"]:
        lines.extend(["", word(lang, "Записи и интервалы", "Acquisitions and windows")])
        lines.extend(f"{s['title']} · {s['file']} · {s['start_s']}–{s['end_s']} s" for s in report["sources"])
    if report.get("revision"):
        lines.extend(["", word(lang, "Ревизия", "Revision") + " " + report["revision"]])
    return "\n".join(lines)

