"""Longerich, Jackson & Günther (1996), doi:10.1039/JA9961100899."""
from math import isfinite

from . import reduction
from .series import DEFAULT_COUNT_POOL

DOI = "https://doi.org/10.1039/JA9961100899"


def factor(c_n, c_ref, c_n_ref, r_ref, r_n_ref=1.):
    """Supply the two mean rates, or the reduced reference ratio alone.

    Keep the historical order of arithmetic for the ratio of means.
    """
    k = c_n * c_ref / c_n_ref * r_n_ref / r_ref
    return k if isfinite(k) and k > 0 else None


def concentration(analyte, internal, k):
    """Use a ratio of integrated rates, or of rates in the current profile bin."""
    if analyte is None or internal is None or internal <= 0:
        return None
    return from_ratio(analyte / internal, k)


def from_ratio(ratio, k):
    if k is None or ratio is None or ratio <= 0:
        return None
    ppm = ratio * k
    return ppm if isfinite(ppm) and ppm > 0 else None


def estimates(a, i, c, budget):
    """Expose the actual terms of each assigned pair, including unusable ones."""
    from dataclasses import asdict
    from . import calibration as cal, downhole
    for j, ic, k, reason in cal.coefficients(a, i, c):
        model = None
        if downhole.applies(a, i):
            model, _ = downhole.select(a, i, j, c, ic)
        if model:
            (ratio, count), (r, n) = downhole.reduce(a, i, c, ic, model)
            (ref_ratio, ref_count), reference_rates = downhole.reduce(a, j, c, ic, model)
        else:
            (ratio, count), (r, n) = a.calibration_ratio(i, c, ic, j)
            ref_ratio, ref_count = a.reduced_pair(j, c, ic)
            reference_rates = a.paired_rates(j, c, ic)
        pointwise = a.reduction != reduction.DEFAULT
        if not reason:
            if pointwise:
                if count < 2:
                    reason = "В пробе меньше двух общих отсчётов с чистым сигналом ВС > 0."
                elif ratio is None or ratio <= 0:
                    reason = "Отношение к ВС в пробе должно быть конечным и положительным."
            elif r is None:
                reason = "В пробе меньше двух общих отсчётов аналита и ВС."
        ppm = from_ratio(ratio, k)
        sensitivity = n/k if not pointwise and not model and k and n and n > 0 else None
        if sensitivity is not None and not isfinite(sensitivity):
            sensitivity = None
        if not reason and ppm is None:
            reason = ("Чистый сигнал ВС в образце ≤ 0." if not pointwise and n <= 0 else
                      "Чистый сигнал аналита в образце ≤ 0." if not pointwise and r <= 0 else
                      "Концентрация вне численного диапазона.")
        terms = [r, n, *reference_rates,
                 cal.internal_value(a, i, ic), a.references[j].get(c), a.references[j].get(ic)]
        uncertainty = budget.pair(j, c, ic, ppm) if ppm is not None else None
        yield dict(j=j, ic=ic, ppm=ppm, factor=k, S=sensitivity, status=reason or "Учтено",
                   terms=terms, budget=uncertainty, ratio=ratio, ref_ratio=ref_ratio,
                   ratio_count=count, ref_ratio_count=ref_count, downhole=asdict(model) if model else None)


def sheets(a, i, meta):
    from . import calibration as cal
    from .reporting import local_rows
    from .series import require
    from .uncertainty import Budget

    item = a.items[i]
    require(i not in a.references and item.get("role", "sample") == "sample",
            "Для расчёта концентраций выберите образец.")
    budget = Budget(a, i)
    internals = cal.selected_internals(a, i)
    refs = cal.assigned(a, i)
    pointwise = a.reduction != reduction.DEFAULT
    method = reduction.MODES[a.reduction]
    concentrations = [["Канал", "C, ppm", "Пар", "Статус", "u, ppm", "2u, ppm", "u, %", "Вклады"]]
    pairs = [["Канал", "№ эталона", "Эталон", "ВС", "S, CPS/ppm", "C, ppm", "Статус"]]
    signals = [["Канал", "№ эталона", "ВС", "R пробы", "R ВС пробы", "R эталона", "R ВС эталона",
                "C ВС пробы", "C эталона", "C ВС эталона"]]
    if pointwise:
        signals[0].extend(["Q пробы", "Q эталона", "N отношений пробы", "N отношений эталона"])
    errors = [["Канал", "№ эталона", "ВС", "C, ppm", "u, ppm", "2u, ppm", "u, %", "Условия",
               "Сигнал пробы", "Фон пробы", "Сигнал эталона", "Фон эталона",
               "C ВС пробы", "C эталона", "C ВС эталона"]]
    compositions = [["№", "Измерение", "Материал", "Канал", "C, ppm", "u, ppm", "Запись источника"]]
    for v in budget.entries:
        compositions.append([v["index"]+1, v["name"], v["material"], v["channel"], v["ppm"], v["u"], v["source"]])
    count = 0
    for c, result in a.results(i).items():
        valid = []
        last = ""
        for pair in estimates(a, i, c, budget):
            j, ic, ppm, u = (pair[k] for k in ("j", "ic", "ppm", "budget"))
            last = pair["status"]
            pairs.append([c, j+1, a.items[j]["name"], ic, pair["S"], ppm, last])
            signals.append([c, j+1, ic, *pair["terms"]])
            if pointwise:
                signals[-1].extend([pair["ratio"], pair["ref_ratio"], pair["ratio_count"], pair["ref_ratio_count"]])
            if u is not None:
                valid.append(u)
                errors.append([c, j+1, ic, ppm, u["u"], u["two_u"], u["percent"], u["status"], *u["parts"]])
        note = ""
        if c in internals:
            status = "ВС · задано" if result["ppm"] else "Укажите C ВС в пробе."
        elif valid:
            count += 1
            status = (method if pointwise else "Longerich (1996)") if len(valid) == 1 else "Медиана пар"
            note = valid[0]["status"] if len(valid) == 1 or pointwise else "См. погрешности пар. Общие входные данные."
        elif not refs or not internals:
            status = "Назначьте внешний эталон и ВС."
        else:
            status = last if len(cal.assigned(a, i, c)) * len(internals) == 1 else "Причины на листе «Пары»."
        u = valid[0] if len(valid) == 1 else {}
        concentrations.append([c, result["ppm"], len(valid), status, u.get("u"), u.get("two_u"),
                               u.get("percent"), note])
    meta.extend([["Метод", method if pointwise else "Longerich, Jackson & Günther (1996)"], ["Источник", DOI],
                 ["Измерение", item["name"]], ["№", i+1],
                 ["R", "Средний чистый сигнал за окно в CPS с выбранными поправками."],
                 ["C", "Массовая концентрация элемента, ppm. ВС — внутренний стандарт."]])
    if pointwise:
        meta.extend([
            ["Q", "Отношения чистых сигналов аналита и ВС рассчитываются по отсчётам. "
             "Нужно минимум два общих отсчёта с ВС > 0. Средние R приведены для справки."],
            ["Расчёт", "C = C ВС пробы × (C эталона / C ВС эталона) × (Q пробы / Q эталона). "
             "Для нескольких пригодных пар Ablate берёт медиану C."],
            ["Погрешности", "Для отношений по отсчётам S и аналитическая оценка u не рассчитываются."],
        ])
        if a.reduction == "median_ratios":
            meta.append(["Медиана отношений", "https://vsc.code-pages.usgs.gov/petro/tools/lasertram/explanation/"])
    else:
        meta.extend([
            ["Чувствительность", "S = (R эталона / C эталона) × (R ВС пробы / R ВС эталона) × (C ВС эталона / C ВС пробы)"],
            ["Расчёт", "C = R пробы / S. Для нескольких пригодных пар Ablate берёт медиану C."],
            ["Погрешности", "Абсолютные вклады в ppm. u — корень из суммы квадратов учтённых вкладов. "
             "2u при k = 2 не гарантирует 95 % охват. Пустая ячейка означает пропущенный вклад."],
            ["Предпосылки", "Ковариацию каналов учитывали в окне сигнала и при локальном среднем фона обоих каналов. "
             "Отсчёты, окна, заданные составы и записи "
             "считаются независимыми. Возможны автокорреляция, неоднородность и систематические эффекты."],
            ["Распространение", "https://www.nist.gov/pml/nist-technical-note-1297/nist-tn-1297-appendix-law-propagation-uncertainty"]])
    drift = a.settings.get("drift", {})
    overrides = list(local_rows(a, [i, *refs]))
    meta.append(["Модель фона серии" if overrides else "Фон",
                 "off" if item.get("background") == "off" else drift.get("background", "local")])
    meta.extend(overrides)
    if not pointwise and any(a.items[k].get("masks") for k in [i, *refs]):
        meta.append(["Исключения", "В каждой паре усредняются только общие отсчёты аналита и ВС, минимум два."])
    if drift.get("background") == "poisson":
        meta.append(["Окон для редкого счёта", drift.get("pool", DEFAULT_COUNT_POOL) or "Вся серия"])
    note = (f"Рассчитано каналов — {count}. Погрешности учитывают только указанные вклады. "
            "См. листы «Пары» и «Погрешности»." if count else
            "Нет расчётных концентраций. Проверьте привязки и ppm в «Калибровке», затем причины на листе «Пары».")
    if count and pointwise:
        note = f"{method}. Рассчитано каналов — {count}. Отношения и число отсчётов показаны на листе «Сигналы»."
    return {"Концентрации": concentrations, "Пары": pairs, "Погрешности": errors,
            "Сигналы": signals, "Составы": compositions}, note
