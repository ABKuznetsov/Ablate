"""Interpret logical result-table coordinates for any frontend."""
from dataclasses import asdict

from .result_explanation import ResultCell
from .series_results import pair_keys

MEASUREMENT_FIELDS = ("bg", "mean", "net", "mean_ratio", "sd", "rsd", "ratio", "ppm", "two_se")
BLANK_FIELDS = ("n", "mean", "sd", "two_se", "rsd")
_DETAIL_COLUMNS = {
    "Фон, CPS": "bg", "Среднее, CPS": "mean", "Чистый, CPS": "net", "Среднее Aᵢ / Iᵢ": "mean_ratio",
    "SD, CPS": "sd", "RSD, %": "rsd", "Отношение к ВС": "ratio", "Концентрация, ppm": "ppm",
    "Фон до, CPS": "bg_local", "Чистый до, CPS": "net_before", "Множитель дрейфа": "gain",
    "2SE, CPS": "two_se", "N сигнала": "n", "Заменено в обоих окнах": "replaced", "N отношений": "mean_ratio_n",
}
_PAIR_COLUMNS = {"Оценка, ppm": "ppm", "Множитель": "factor", "u пары, ppm": "u",
                 "2u пары, ppm": "two_u", "u пары, %": "u_percent"}
_DETECTION_COLUMNS = {
    "Порог измеренного, CPS": "detection_raw_threshold", "Чистый до поправок, CPS": "detection_net",
    "u типа A чистого, CPS": "detection_u_net", "Средний фон, CPS": "detection_bg", "SD фона, CPS": "detection_bg_sd",
    "Средний сигнал, CPS": "detection_mean", "SD сигнала, CPS": "detection_sd",
    "n фона": "detection_n_bg", "n сигнала": "detection_n_signal",
}
_VALUE = {
    "net": {"value": "net", "error": "two_se", "lod": "net_threshold"},
    "normalized": {"value": "normalized", "error": "normalized_two_se", "lod": "normalized_threshold"},
    "ppm": {"value": "ppm", "error": "two_u", "lod": "lod"},
}
_EXTRA = {
    "net": {"SD": "sd", "RSD, %": "rsd", "SE": "se", "2SE": "two_se", "3SD": "net_threshold"},
    "normalized": {"SD": "normalized_sd", "RSD, %": "normalized_rsd", "SE": "normalized_se",
                   "2SE": "normalized_two_se", "3SD/I": "normalized_threshold"},
    "ppm": {"u": "u", "2u": "two_u", "u, %": "u_percent", "3SD": "pair_threshold",
            "LOD": "lod", "LOQ": "loq", "RL": "reporting"},
}
_TOPICS = {
    "net": "signal", "normalized": "ratio", "ppm": "concentration", "blanks": "blank", "limits": "limits",
    "detection": "limits", "quality": "quality", "reduction": "ratio", "uncertainty": "uncertainty",
    "summary": "results", "details": "trace",
}


def _address(a, index, channel, metric, unit, reference=None, internal=""):
    if metric and channel in a.trace(index)["channels"]:
        return asdict(ResultCell(index, channel, metric, reference, internal, unit))
    return None


def measurement(a, index, channel, column, unit, *, compact=False):
    blank = a.items[index].get("role") == "blank"
    fields = BLANK_FIELDS if blank and compact else MEASUREMENT_FIELDS
    reference, internal = None, ""
    if 1 <= column <= len(fields):
        metric = fields[column-1]
    else:
        position = column - len(fields) - (3 if compact else 1)
        pairs = pair_keys(a, index) if position >= 0 else []
        if len(pairs) > 1 and 0 <= position < len(pairs):
            reference, internal = pairs[position]
            metric = "ppm"
        else:
            metric = "n" if compact and not blank and column == len(fields)+1 else None
    if blank and metric not in BLANK_FIELDS:
        metric = None
    return dict(topic="blank" if blank else "results",
                target=_address(a, index, channel, metric, unit, reference, internal))


def _quantitative(a, index, view, headers, row, column, options):
    first = 6 if "Внешний эталон" in headers else 5 if view == "normalized" else 4
    if not first <= column < len(headers)-1:
        return None, None, None, ""
    channel, _, suffix = headers[column].partition(", ")
    suffix_without_unit = suffix.removesuffix(", CPS").removesuffix(", ppm")
    extras = options.get("extras", [])
    width = 1 + len(extras)
    metric = (_EXTRA[view].get(suffix_without_unit) if (column-first) % width
              else _VALUE[view][options.get("metric", "value")])
    reference, internal = None, ""
    if view == "ppm":
        if "Внешний эталон" in headers:
            ref = row[4]
            if ref:
                reference, internal = int(ref[1:].split()[0])-1, row[5]
        else:
            keys = pair_keys(a, index)
            if len(keys) == 1:
                reference, internal = keys[0]
    elif view == "normalized":
        internal = row[4]
    return channel, metric, reference, internal


def series(a, report, position, column, options, unit):
    """Use source row and logical column, independent of sorting and presentation."""
    view = report["view"]
    topic = _TOPICS.get(view, "results")
    if not 0 <= position < len(report["ids"]):
        return dict(topic=topic, target=None)
    headers, values = report["rows"][0], report["rows"][position+1]
    if not 0 <= column < len(headers):
        return dict(topic=topic, target=None)
    cell = f"{position}-{column}"
    note = report["cell_notes"].get(cell) or report["missing"].get(cell, "")
    selection = dict(topic=topic, target=None, caption=headers[column], note=note)
    members = report["ids"][position]
    if len(members) != 1:
        selection["note"] = report["note"]
        return selection
    index = members[0]
    channel = values[headers.index("Канал")] if "Канал" in headers else None
    field = headers[column]
    reference, internal = None, ""
    if view in _VALUE:
        channel, metric, reference, internal = _quantitative(a, index, view, headers, values, column, options)
    elif view == "details" and "№ эталона" in headers:
        reference = values[headers.index("№ эталона")]-1
        internal = values[headers.index("ВС")]
        metric = _PAIR_COLUMNS.get(field)
        if field == "Медиана, ppm":
            metric, reference, internal = "ppm", None, ""
        if metric == "factor":
            unit = "ppm"
    elif view == "details":
        metric = _DETAIL_COLUMNS.get(field)
    elif view == "blanks":
        metric = {"N": "n", "Среднее, CPS": "mean", "SD, CPS": "sd",
                  "2SE, CPS": "two_se", "RSD, %": "rsd"}.get(field)
    elif view == "detection":
        metric = _DETECTION_COLUMNS.get(field)
        if field == "Порог чистого, CPS" and values[column]:
            metric = "net_threshold"
    elif view == "uncertainty":
        metric = {"C, ppm": "ppm", "u, ppm": "u", "2u, ppm": "two_u", "u, %": "u_percent"}.get(field)
        if values[column] is None:
            metric = None
    elif view == "limits":
        metric = {"LOD, ppm": "lod", "LOQ, ppm": "loq", "RL, ppm": "reporting",
                  "Чистый, CPS": "net"}.get(field)
        if values[column] is None:
            metric = None
    else:
        selection["note"] = note or report["note"]
        metric = None
    selection["target"] = _address(a, index, channel, metric, unit, reference, internal)
    return selection

