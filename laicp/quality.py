"""Check held-out acquisitions against a certificate, without changing calibration."""
from collections import defaultdict
from math import isfinite
import re
from statistics import fmean, stdev

from . import calibration as cal
from .analysis import Analysis
from .drift import material
from .series import require
from .standards import matched_key, validate_record


_KINDS = {"spot": "Точка", "profile": "Профиль"}
_DEPENDENT = "Материал совпадает с эталоном калибровки или дрейфа. Проверка не является независимой."
_NO_KNOWN = "В карточке нет значения для канала"


def _used(a):
    """Every window of a calibrant or gain control trace is ineligible."""
    config = a.settings.get("drift", {})
    indices = set(a.references)
    for i, item in enumerate(a.items):
        control = config.get(item["kind"])
        if control and item.get("included", True) and material(a, i) == control:
            indices.add(i)
    return indices


def eligible_indices(a) -> list[int]:
    blocked = {a.items[i]["trace"] for i in _used(a)}
    return [i for i, item in enumerate(a.items) if item.get("included", True)
            and item.get("role") != "blank" and item["trace"] not in blocked]


def _same_material(a, used, record):
    def key(name):
        return re.sub(r"[\s_-]+", "", name).casefold()

    names = {key(material(a, i)) for i in used}
    names.update(key(card["name"]) for card in a.cal.get("library", {}).values())
    return key(record["name"]) in names


def _as_samples(a, indices, values):
    """Run held-out references as unknowns. Only missing IS inputs may come from the certificate."""
    items = a.items.copy()
    borrowed = {}
    changed = False
    for i in indices:
        if items[i].get("role") != "reference" or not items[i].get("included", True):
            continue
        changed = True
        item = items[i] = dict(items[i], role="sample")
        for c in cal.selected_internals(a, i):
            if cal.internal_value(a, i, c) is not None or c not in a.trace(i)["channels"]:
                continue
            key = matched_key(values, c)
            if key:
                ppm = borrowed[i, c] = values[key]
                if c == a.internal:
                    item["internal_ppm"] = ppm
                else:
                    item["internal_values"] = {**item.get("internal_values", {}), c: ppm}
    return (Analysis(a.raw, dict(a.settings, items=items)) if changed else a), borrowed


def _rows(a, indices, record, borrowed):
    values = record["values"]
    channels = dict.fromkeys(c for i in indices for c in a.trace(i)["channels"])
    known_values = {c: values.get(matched_key(values, c)) for c in channels}
    for i in indices:
        item = a.items[i]
        included = item.get("included", True)
        internals = cal.selected_internals(a, i)
        result = a.results(i) if included else {}
        for c, known in known_values.items():
            measured = None
            notes = []
            if not included:
                notes.append("Измерение исключено из сводки")
            elif c not in result:
                notes.append("Канал не измерен")
            elif c in internals:
                notes.append("Канал выбран как ВС и не проверяется")
                if (i, c) in borrowed:
                    notes.append(f"{borrowed[i, c]} ppm из проверочной карточки")
                elif cal.internal_value(a, i, c) is None:
                    notes.append("Не задана концентрация ВС")
            else:
                measured = result[c]["ppm"]
                if measured is None or not isfinite(measured):
                    measured = None
                    if not cal.assigned(a, i):
                        notes.append("Не выбран внешний эталон")
                    elif not internals:
                        notes.append("Не выбран ВС")
                    elif not any(cal.internal_value(a, i, ic) for ic in internals):
                        notes.append("Не задана концентрация ВС")
                    else:
                        notes.append("Не удалось рассчитать ppm")
                if result[c].get("status"):
                    notes.append(result[c]["status"])
                if known is None:
                    notes.append(_NO_KNOWN)
            delta = measured - known if measured is not None and known is not None else None
            yield dict(index=i, trace=item["trace"], name=item["name"], kind=item["kind"], channel=c,
                       internal=", ".join(internals), is_internal=c in internals,
                       measured=measured, known=known, delta=delta,
                       absolute=abs(delta) if delta is not None else None,
                       bias=100*delta/known if delta is not None else None, status=" · ".join(notes))


def _summary(rows, dependent):
    groups = defaultdict(list)
    for row in rows:
        if not row["is_internal"]:
            groups[row["kind"], row["channel"]].append(row)
    for (kind, channel), group in groups.items():
        known = group[0]["known"]
        windows = defaultdict(list)
        for row in group:
            if row["measured"] is not None:
                windows[row["trace"]].append(row["measured"])
        # Give each acquisition equal weight regardless of its number of windows.
        means = [fmean(values) for values in windows.values()]
        n = len(means)
        mean = fmean(means) if n else None
        sd = stdev(means) if n >= 2 else None
        notes = [_DEPENDENT] if dependent else []
        if known is None:
            notes.append(_NO_KNOWN)
        if any(len(values) > 1 for values in windows.values()):
            notes.append("Окна одной записи усреднены")
        if n < 2:
            notes.append("Одна запись, SD и RSD не определены" if n else "Нет результатов в ppm")
        yield dict(kind=kind, channel=channel, known=known, n=n, mean=mean, sd=sd,
                   bias=100*(mean-known)/known if n and known is not None else None,
                   rsd=100*sd/mean if sd is not None and mean > 0 else None, status=" · ".join(notes))


def quality_report(a: Analysis, indices: list[int], record: dict) -> dict:
    record = validate_record(record)
    require(type(indices) is list and indices and
            all(type(i) is int and 0 <= i < len(a.items) for i in indices),
            "Выберите измерения для проверки.")
    require(len(indices) == len(set(indices)), "Одно измерение выбрано несколько раз.")
    used = _used(a)
    blocked = {a.items[i]["trace"] for i in used}
    for i in indices:
        item = a.items[i]
        require(item.get("role") != "blank", "Холостую пробу нельзя использовать для проверки.")
        require(item["trace"] not in blocked,
                f"«{item['name']}» уже участвует в калибровке или поправке чувствительности.")
    dependent = _same_material(a, used, record)
    warnings = [_DEPENDENT] if dependent else []
    if any(not a.items[i].get("included", True) for i in indices):
        warnings.append("Исключённые измерения не участвуют в расчёте.")
    analysis, borrowed = _as_samples(a, indices, record["values"])
    if borrowed:
        channels = ", ".join(sorted({c for _, c in borrowed}))
        warnings.append(f"Для отложенных эталонов недостающие концентрации ВС ({channels}) взяты "
                        "из проверочной карточки только для этого расчёта.")
    rows = list(_rows(analysis, indices, record, borrowed))
    summary = list(_summary(rows, dependent))
    if not any(row["bias"] is not None for row in rows):
        warnings.append("Нет рассчитанных концентраций для сравнения с карточкой.")
    return dict(record=record, rows=rows, summary=summary, warnings=warnings)


def quality_table(report):
    yield ["Контрольный материал", "№", "Измерение", "№ записи", "Тип", "Канал", "ВС", "Измерено, ppm",
           "В карточке, ppm", "Разность, ppm", "Модуль разности, ppm", "Отклонение, %", "Статус"]
    for r in report["rows"]:
        yield [report["record"]["name"], r["index"]+1, r["name"], r["trace"]+1, _KINDS[r["kind"]],
               r["channel"], r["internal"], r["measured"], r["known"], r["delta"], r["absolute"],
               r["bias"], r["status"]]


def repeatability_table(report):
    yield ["Контрольный материал", "Тип", "Канал", "Число записей", "Среднее, ppm", "В карточке, ppm",
           "Смещение, %", "SD, ppm", "RSD, %", "Статус"]
    for r in report["summary"]:
        yield [report["record"]["name"], _KINDS[r["kind"]], r["channel"], r["n"], r["mean"],
               r["known"], r["bias"], r["sd"], r["rsd"], r["status"]]
