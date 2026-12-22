"""Screening thresholds and a conditional Type A component from raw windows."""

from math import hypot, isfinite, sqrt
from statistics import fmean, stdev

from . import calibration as cal
from . import reduction
from .analysis import active_stages, background_off, raw_stats
from .drift import enabled
from .series import require
from .uncertainty import local_mean


_SOURCES = (
    "https://goldbook.iupac.org/terms/view/L03540",
    "https://www.epa.gov/sites/default/files/2016-12/documents/mdl-procedure_rev2_12-13-2016.pdf",
    "https://www.nist.gov/pml/nist-technical-note-1297/nist-tn-1297-appendix-law-propagation-uncertainty",
)

_NO_SUBTRACTION = "Без вычитания фона порог и неопределённость не оцениваются."


def _simple(item):
    return item.get("background", "mean") == "mean" and not item.get("despike")


def _windows(a, i):
    """Keep the original arithmetic means even when a different model is active."""
    item = a.items[i]
    if item.get("role") == "blank":
        trace = a.trace(i)
        from .blanks import inspect
        _, rows = inspect(a, i)
        counts = {r[1] for r in rows}
        return counts.pop() if len(counts) == 1 else "По каналам", 0, {
            c: dict(bg=mean, bg_sd=sd, mean=None, sd=None, net=None, u_net=None, n_bg=n)
            for c, n, mean, sd, *_ in rows}

    nb, ns = (item[k][1] - item[k][0] + 1 for k in ("bg", "signal"))
    original = (_simple(item) and not item.get("local_background")
                and not any(active_stages(item, c) for c in item.get("extensions", {})))
    stats = a.local_stats(i) if original else raw_stats(
        a.trace(i), dict(item, background="mean", despike=False, extensions={}, local_background={}))
    data = {}
    for c, r in stats.items():
        data[c] = {k: r[k] for k in ("bg", "bg_sd", "mean", "sd", "net")}
        data[c]["n_signal"] = r["n"]
        data[c]["u_net"] = hypot(r["sd"] / sqrt(r["n"]), r["bg_sd"] / sqrt(nb))
    return nb, ns, data


def _restriction(a, i, role, j, ic, c):
    if role == "blank":
        return "Холостая проба. Фон по всей записи, окна сигнала нет."
    if a.items[i].get("background") == "off" or (j is not None and a.items[j].get("background") == "off"):
        return _NO_SUBTRACTION
    if role == "reference":
        return "Для эталона состав задаётся отдельно. Расчёт ppm доступен для образца."
    from .downhole import applies
    if applies(a, i):
        return "Для Downhole используйте пределы, подтверждённые лабораторной методикой."
    if a.reduction != reduction.DEFAULT:
        return "Порог и повторяемость в ppm доступны только для отношения средних."
    if j is None or not ic:
        return "Для ppm нужны один назначенный эталон и один внутренний стандарт (ВС)."
    if a.items[i]["trace"] == a.items[j]["trace"]:
        return "Образец и эталон используют одну запись."
    if any(active_stages(a.items[k], channel) for k in (i, j) for channel in (c, ic)):
        return "Для оценки в ppm нужны исходные окна без обработки плагинами."
    # A regional background model may still have four explicit local means for this pair.
    if (enabled(dict(a.settings.get("drift", {}), background="local", downhole=False))
            or any(a.items[k].get("despike") or not local_mean(a, k, channel)
                   for k in (i, j) for channel in (c, ic))):
        return "Для оценки в ppm нужны локальные средние без фильтра и поправок в образце и эталоне."
    if not cal.internal_value(a, i, ic) or not a.references[j].get(ic):
        return "Укажите концентрацию ВС в образце и эталоне."
    return ""


def pair_threshold(a, i, c, j, ic, factor, sd):
    """Single-reading screening threshold for one assigned calibration pair."""
    restriction = _restriction(a, i, "sample", j, ic, c)
    if restriction:
        return None, restriction
    if not sd:
        return None, "SD фона равна нулю. Порог по такому фону недостоверен."
    _, internal = a.paired_rates(i, c, ic)
    if internal is None or internal <= 0:
        return None, "Нужны общие отсчёты и положительный чистый сигнал ВС."
    value = cal.pair_value({"factor": factor}, 3 * sd, internal)
    return (value, "3 SD") if value else (None, "Порог в ppm вне численного диапазона.")


def _ppm(a, i, j, ic, sample, reference, row):
    """Use exactly the calibration slope used by Analysis.results for this pair."""
    c = row["channel"]
    if c == ic:
        return "Концентрация ВС задана."
    if ic not in sample or ic not in reference or c not in reference:
        return "В образце или эталоне отсутствует канал аналита или ВС."
    if not a.references[j].get(c):
        return "Не задана концентрация аналита в эталоне."
    # Unequal masks change both the IS level and the scatter entering the
    # concentration. Re-integrate that pair only, on matching acquisition times.
    def common(k, left, right):
        if not a.items[k].get("masks"):
            return left, right
        x, y = a.signal(k, c), a.signal(k, ic)
        pairs = [(r, s) for r, s in zip(x, y) if r is not None and s is not None]
        if len(pairs) < 2:
            return None, None
        lo, hi = a.items[k]["bg"]
        return tuple(dict(data, net=fmean(v), u_net=hypot(stdev(v) / sqrt(len(v)),
                          data["bg_sd"] / sqrt(hi - lo + 1))) for data, v in zip((left, right), zip(*pairs)))

    analyte, internal = common(i, row, sample[ic])
    ref, ref_internal = common(j, reference[c], reference[ic])
    if analyte is None or ref is None:
        return "Меньше двух общих отсчётов аналита и ВС."
    inputs = (internal, ref, ref_internal)
    if any(v["net"] <= 0 for v in inputs):
        return "Нужны положительные чистые сигналы ВС и аналита в эталоне и ВС в образце."
    pairs = cal.factors(a, i, c)
    if len(pairs) != 1 or not isfinite(pairs[0]["factor"]) or pairs[0]["factor"] <= 0:
        return "Не удалось определить коэффициент калибровки."
    values = {ic: internal["net"]}
    # This conversion uses only the response and IS level. It remains meaningful
    # for samples whose analyte signal is indistinguishable from background.
    limit = cal.combine(pairs, values, row["threshold_net"])
    if limit is not None and isfinite(limit) and limit > 0:
        row["threshold_ppm"] = limit
    if analyte["net"] <= 0:
        return "Чистый сигнал аналита ≤ 0. Для него оценка повторяемости в ppm недоступна."
    ppm = cal.combine(pairs, values, analyte["net"])
    if ppm is None or not isfinite(ppm) or ppm <= 0:
        return "Значение ppm вне численного диапазона."
    row["ppm"] = ppm
    u = ppm * hypot(*(v["u_net"] / v["net"] for v in (analyte, *inputs)))
    if not isfinite(u) or u <= 0:
        return "Разброс отсутствует или оценка повторяемости в ppm вне численного диапазона."
    row["u_ppm"] = u
    if u >= ppm:
        return "Вклад повторяемости не меньше самой оценки в ppm. Линейное приближение ненадёжно."
    if any(v["net"] <= 3 * v["bg_sd"] for v in inputs):
        return "Сигнал ВС либо сигнал аналита в эталоне на уровне шума. Оценка в ppm ненадёжна."
    return ""


def detection_report(a, index: int) -> dict:
    """Diagnostics for one Analysis item. No automatic changes or censoring."""
    require(type(index) is int and 0 <= index < len(a.items), "Выберите измерение.")
    item = a.items[index]
    role = "reference" if index in a.references else item.get("role", "sample")
    refs, internals = cal.assigned(a, index), cal.selected_internals(a, index)
    j = refs[0] if role == "sample" and len(refs) == 1 else None
    ic = internals[0] if role == "sample" and len(internals) == 1 else ""
    nb, ns, sample = _windows(a, index)
    references = {}
    individual = role == "sample" and bool(item.get("element_references"))
    rows, restrictions = [], {}
    for c, local in sample.items():
        ids = cal.assigned(a, index, c)
        ref = ids[0] if role == "sample" and len(ids) == 1 else None
        restricted = _restriction(a, index, role, ref, ic, c)
        if restricted:
            restrictions[restricted] = None
        if not restricted and ref not in references:
            references[ref] = _windows(a, ref)[2]
        threshold = 3 * local["bg_sd"]
        row = dict(local, channel=c, threshold_net=threshold, threshold_raw=local["bg"] + threshold,
                   threshold_ppm=None, ppm=None, u_ppm=None,
                   reference=a.items[ref]["name"] if ref is not None else "")
        if role != "blank" and background_off(item, c):
            row.update(net=None, u_net=None, threshold_net=None, threshold_raw=None, status=_NO_SUBTRACTION)
            rows.append(row)
            continue
        warnings = []
        if not threshold:
            warnings.append("SD фона равна нулю. Порог по такому фону недостоверен.")
        elif ns and row["net"] <= threshold:
            warnings.append("Чистый сигнал не превышает 3 SD фона.")
        reason = restricted or _ppm(a, index, ref, ic, sample, references[ref], row)
        if reason:
            warnings.append(reason)
        if threshold and row["ppm"] is not None and row["threshold_ppm"] is None:
            warnings.append("Порог в ppm вне численного диапазона.")
        row["status"] = " ".join(warnings)
        rows.append(row)

    notes = [
        "Оценочный порог для отдельного отсчёта равен 3 SD фона в чистых CPS и среднему фону + 3 SD "
        "в измеренных CPS. Для подтверждения предела обнаружения метода нужны независимые холостые пробы.",
    ]
    if ns and all(row["threshold_net"] is None for row in rows):
        notes = []
    elif ns:
        notes.extend([
            "Чистый сигнал — разность средних исходных отсчётов до фильтрации и поправок. "
            "Стандартная неопределённость типа A для этого контраста равна √(SD² сигнала / n сигнала + "
            "SD² фона / n фона). SD рассчитаны с делителем n − 1.",
            "Предполагаются независимые отсчёты и постоянный уровень внутри каждого окна. "
            "Дрейф, неоднородность профиля и автокорреляция могут искажать оценку.",
        ])
    if not references:
        notes.extend(restrictions)
    else:
        notes.extend([
            "Порог в ppm пересчитан по коэффициенту одной калибровочной пары при измеренном уровне ВС.",
            "Вклад повторяемости в ppm получен умножением концентрации на корень из суммы квадратов "
            "относительных u чистых сигналов аналита и ВС в образце и эталоне. Приближение первого порядка "
            "предполагает малый относительный разброс и независимость каналов.",
            "Показан только вклад повторяемости отсчётов. Полная неопределённость концентрации требует "
            "учёта состава эталона, содержания ВС, матричных эффектов и других источников.",
        ])
    counts = {s.get("n_signal", ns) for s in sample.values()}
    if item.get("masks") or any(a.items[k].get("masks") for k in references):
        notes.append("В каждой паре усредняются только общие отсчёты аналита и ВС, минимум два.")
    return dict(index=index, name=item["name"], role=role, n_bg=nb,
                n_signal=counts.pop() if len(counts) == 1 else "По каналам",
                reference="По каналам" if individual else a.items[j]["name"] if j is not None else "", internal=ic,
                rows=rows, notes=notes, sources=list(_SOURCES))


def detection_table(report):
    yield ["Канал", "Чистый до поправок, CPS", "Порог чистого, CPS", "Порог измеренного, CPS",
           "u типа A чистого, CPS", "Порог, ppm", "Оценка, ppm", "u повторяемости, ppm",
           "Примечание", "Средний фон, CPS", "SD фона, CPS", "Средний сигнал, CPS", "SD сигнала, CPS",
           "n фона", "n сигнала", "Измерение", "Эталон", "ВС"]
    for r in report["rows"]:
        yield [r["channel"], r["net"], r["threshold_net"], r["threshold_raw"], r["u_net"],
               r["threshold_ppm"], r["ppm"], r["u_ppm"], r["status"], r["bg"], r["bg_sd"],
               r["mean"], r["sd"], r.get("n_bg", report["n_bg"]), r.get("n_signal", report["n_signal"]), report["name"],
               r["reference"], report["internal"]]
