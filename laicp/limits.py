"""Laboratory method limits in ppm, independent of the raw 3 SD diagnostic."""
from math import isfinite
import re
from statistics import stdev

from . import calibration, units
from .series import require


FIELDS = ("lod", "loq", "reporting")
COLUMNS = ["LOD, ppm", "LOQ, ppm", "Порог выдачи, ppm", "Источник"]
HEADER = ["№", "Измерение", "Канал", "Статус", "Выдача", "Оценка, ppm", "Чистый, CPS",
          *COLUMNS[:3], "3 SD фона, CPS", "Источник"]


def validate(limits):
    """Allow a method to carry limits for channels absent from this acquisition."""
    require(type(limits) is dict, "Проверьте пределы методики.")
    for channel, rule in limits.items():
        require(type(channel) is str and re.fullmatch(r"[A-Z][a-z]?[0-9]{0,3}", channel),
                "Проверьте название канала в пределах методики.")
        require(type(rule) is dict and rule.keys() <= {*FIELDS, "source"}
                and rule.keys() & set(FIELDS),
                f"{channel} · Укажите хотя бы один предел.")
        source = rule.get("source")
        require(type(source) is str and source.strip() and source.isprintable() and len(source) <= 512,
                f"{channel} · Укажите источник пределов одной строкой до 512 символов.")
        for field in FIELDS:
            if field in rule:
                value = rule[field]
                require(type(value) in (float, int) and 0 < value <= 1_000_000,
                        f"{channel} · Предел должен быть положительным и не превышать 100 мас. %.")
        if "lod" in rule and "loq" in rule:
            require(rule["lod"] < rule["loq"], f"{channel} · LOQ должен быть больше LOD.")


def channels(a, limits):
    order = dict.fromkeys(c for i in range(len(a.items)) for c in a.trace(i)["channels"])
    order.update(limits)
    return list(order)


def _estimate(a, i, channel, result):
    """Do not mix signed estimates into the positive-only concentration model."""
    if result["ppm"] is not None:
        return result["ppm"], ""
    pairs = result.get("pairs")
    if pairs is None:
        pairs = calibration.factors(a, i, channel)
    if not pairs:
        return None, "Без калибровки"
    estimates = []
    for pair in pairs:
        (ratio, _), _ = a.calibration_ratio(i, channel, pair["internal"], pair["reference"])
        if ratio is not None and ratio <= 0:
            value = ratio * pair["factor"]
            if isfinite(value):
                estimates.append(value)
    value = calibration.median_valid(estimates)
    if value is None or not isfinite(value):
        return None, "Не рассчитано"
    return value, ""


def _classification(value, rule):
    if "lod" in rule and value < rule["lod"]:
        return "Ниже LOD"
    if "loq" in rule and value < rule["loq"]:
        return "От LOD до LOQ" if "lod" in rule else "Ниже LOQ"
    return "Рассчитано" if value > 0 else "Оценка ≤ 0"


def _status(a, i, channel, role, result, internal, rule):
    status, value, reporting = "", None, ""
    if channel not in a.trace(i)["channels"]:
        status = "Нет канала"
    elif role == "blank":
        status = "Холостая проба"
    elif role == "reference":
        status = "Эталон"
    elif channel in internal:
        status = "Внутренний стандарт"
    else:
        value, status = _estimate(a, i, channel, result)
    if not a.items[i].get("included", True):
        status = "Исключено"
    if not status:
        status = _classification(value, rule)
        threshold = rule.get("reporting")
        reporting = ("Порог не задан" if threshold is None else
                     "Ниже порога" if value < threshold else "Порог достигнут")
    return status, reporting, value


def table(a, unit="ppm", *, indices=None, selected=None, warnings_only=False):
    """One row per measurement/channel pair. Never censor or replace numeric values."""
    limits = a.settings.get("limits", {})
    validate(limits)
    order = channels(a, limits) if selected is None else list(selected)
    if warnings_only:
        order = [c for c in order if c in limits]
        if not order:
            return units.headers_and_rows([HEADER], unit)
    rows = [HEADER]
    for i, item in enumerate(a.items):
        if item.get("unmarked") or (indices is not None and i not in indices):
            continue
        role = "reference" if i in a.references else item.get("role", "sample")
        results = {} if role == "blank" else a.results(i)
        internal = calibration.selected_internals(a, i)
        start, end = item["bg"]
        for channel in order:
            rule = limits.get(channel, {})
            result = results.get(channel, {})
            status, reporting, value = _status(a, i, channel, role, result, internal, rule)
            screen = None
            if role != "blank" and result and result["bg"] is None:
                if role == "sample" and item.get("included", True) and channel not in internal:
                    status, reporting = "Без вычитания фона", ""
            elif not warnings_only:
                # Same screening statistic as detection_report, before any processing.
                from .blanks import readings
                raw = a.trace(i)["channels"].get(channel)
                if raw is not None:
                    screen = 3 * stdev(readings(item, a.trace(i), channel)[1] if role == "blank" else raw[start:end+1])
            if warnings_only and status not in ("Ниже LOD", "Ниже LOQ", "От LOD до LOQ") and reporting != "Ниже порога":
                continue
            rows.append([i + 1, item["name"], channel, status, reporting, value, result.get("net"),
                         *(rule.get(k) for k in FIELDS), screen, rule.get("source", "")])
    return units.headers_and_rows(rows, unit)
