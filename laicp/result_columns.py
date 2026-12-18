"""Column sets for the three quantitative views. Computation stays in the SDK task."""
from math import sqrt, isfinite
from statistics import stdev

from . import calibration, reduction
from .series import require

# Key, numeric header, localized description. Value always leads each group.
_SIGNAL = {
    "sd": ("SD", "Стандартное отклонение", "Standard deviation"),
    "rsd": ("RSD, %", "Относительное стандартное отклонение", "Relative standard deviation"),
    "se": ("SE", "Стандартная ошибка среднего", "Standard error of the mean"),
    "error": ("2SE", "Удвоенная стандартная ошибка", "Twice the standard error"),
}
_PPM = {
    "u": ("u", "Стандартная неопределённость", "Standard uncertainty"),
    "error": ("2u", "Расширенная неопределённость, k = 2", "Expanded uncertainty, k = 2"),
    "relative": ("u, %", "Относительная стандартная неопределённость", "Relative standard uncertainty"),
    "threshold": ("3SD", "Оценочный порог для пары", "Estimated threshold for this pair"),
    "lod": ("LOD", "Предел обнаружения по методике", "Method detection limit"),
    "loq": ("LOQ", "Предел количественного определения", "Method quantification limit"),
    "reporting": ("RL", "Порог выдачи по методике", "Method reporting limit"),
}
FIELDS = {
    "net": {**_SIGNAL, "threshold": ("3SD", "Порог по исходному фону", "Raw background threshold")},
    "normalized": {**_SIGNAL, "threshold": ("3SD/I", "Порог при фиксированном ВС", "Threshold at fixed IS")},
    "ppm": _PPM,
}
HINT = {
    "net": "SD и SE относятся к чистому сигналу. 3SD — оценочный порог одного отсчёта по исходному фону.",
    "normalized": "Разброс рассчитан по общим отсчётам Aᵢ/Iᵢ с Iᵢ > 0. 3SD/I — оценка при фиксированном уровне ВС.",
    "ppm": "Неопределённость по учтённым вкладам каждой пары. 3SD — оценка. LOD, LOQ и RL берутся только из методики.",
}


def selection(view, options):
    selected = options.get("extras", [])
    require(isinstance(selected, list) and all(type(k) is str and k in FIELDS[view] for k in selected)
            and len(set(selected)) == len(selected) and (not selected or options.get("metric", "value") == "value"),
            "Проверьте выбор столбцов.")
    return [k for k in FIELDS[view] if k in selected]


def caption(view, selected, lang):
    text = "Столбцы" if lang == "ru" else "Columns"
    labels = [v[0] for k, v in FIELDS[view].items() if k in selected]
    summary = ", ".join(labels) if len(labels) <= 2 else "+" + str(len(labels))
    return text + ("  ·  " + summary if summary else "") + "…"


def headers(view, channels, suffix, extras):
    for c in channels:
        yield f"{c}, {suffix}"
        for k in extras:
            code = FIELDS[view][k][0]
            unit = "" if view == "normalized" or code.endswith("%") else ", " + suffix
            yield f"{c}, {code}{unit}"


def signal_columns(a, i, ic, channels, extras):
    """Reuse the same masked native signals as the corresponding value column."""
    from .series_results import _normalized
    from .detection import detection_report
    result = {}
    if not extras or a.items[i].get("role") == "blank":
        return result
    thresholds = {}
    if "threshold" in extras:
        if ic:
            thresholds = {c: (v, note) for c, v, note in _normalized(a, i, ic, "lod")}
        else:
            thresholds = {r["channel"]: (r["threshold_net"] or None, r["status"])
                          for r in detection_report(a, i)["rows"]}
    stats = a.stats(i)
    denom = a.signal(i, ic) if ic and calibration.valid_channel(stats, ic) else None
    for c in channels:
        if not calibration.valid_channel(stats, c):
            continue
        row = result[c] = {"threshold": thresholds.get(c, (None, ""))}
        if extras == ["threshold"]:
            continue
        if ic:
            if denom is None:
                continue
            data = [x/y for x, y in reduction.valid_pairs(a.signal(i, c), denom)]
            n = len(data)
            if n < 2 or not all(map(isfinite, data)):
                continue
            sd = stdev(data)
        else:
            sd, n = stats[c]["sd"], stats[c]["n"]
        if n >= 2 and sd is not None:
            for key, value in (("sd", sd), ("se", sd/sqrt(n)), ("error", 2*sd/sqrt(n))):
                row[key] = value, f"N = {n}"
    return result


def ppm_columns(a, i, results, keys, extras):
    from .series_results import _pair_cells
    if not keys or not extras:
        return {}
    budget = (_pair_cells(a, i, results, keys, "error")
              if set(extras) & {"u", "error", "relative"} else {})
    threshold = _pair_cells(a, i, results, keys, "threshold") if "threshold" in extras else {}
    output = {}
    internal = calibration.selected_internals(a, i)
    for pair in keys:
        columns = output[pair] = {}
        for c in results:
            if c in internal:
                continue
            cells = columns[c] = {}
            if pair in budget:
                two, note = budget[pair].get(c, (None, ""))
                cells["error"] = two, note
                cells["u"] = (two / 2 if two is not None else None), note
            if pair in threshold:
                cells["threshold"] = threshold[pair].get(c, (None, ""))
            rule = a.settings.get("limits", {}).get(c, {})
            for k in ("lod", "loq", "reporting"):
                if k in rule:
                    cells[k] = rule[k], rule["source"]
    return output


def append(values, notes, row, first, extras, cells, value):
    for key in extras:
        if key in ("rsd", "relative"):
            v, msg = cells.get("sd" if key == "rsd" else "u", (None, ""))
            v = 100 * v / value if v is not None and value is not None and value > 0 else None
        else:
            v, msg = cells.get(key, (None, ""))
        if msg:
            notes[f"{row}-{first + len(values)}"] = msg
        values.append(v if v is not None and isfinite(v) else None)
