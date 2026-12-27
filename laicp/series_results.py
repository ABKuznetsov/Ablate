"""One serializable results sheet for an immutable analysis, without UI dependencies."""
from collections import defaultdict
from statistics import fmean, stdev
from math import isfinite, sqrt

from . import calibration, review, blanks, standards_workflow, reduction, result_columns
from .detection import detection_report, detection_table, pair_threshold
from .export import pairs_table, results_table
from .longerich import sheets as longerich_sheets
from .quality import quality_report, quality_table, repeatability_table
from .series import require
from .uncertainty import Budget


VIEWS = {"net": "Сигнал, CPS", "normalized": "Сигнал, CPS / сигнал ВС", "ppm": "Концентрации, ppm",
         "uncertainty": "Неопределённости", "detection": "Пределы обнаружения",
         "limits": "Пределы методики", "reduction": "Сравнение нормализации",
         "blanks": "Холостые пробы", "summary": "Сводка", "quality": "QA/QC", "details": "Детали расчёта"}
PRIMARY_VIEWS = {k: VIEWS[k] for k in ("net", "normalized", "ppm", "quality", "details")}
EXTRA_VIEWS = {k: v for k, v in VIEWS.items() if k not in PRIMARY_VIEWS}
METRICS = {"value": "Значение", "error": "Погрешность", "lod": "Предел обнаружения"}
_METRIC_INFO = {
    ("normalized", "value"): ("Aᵢ/Iᵢ", "Среднее отношений чистых сигналов по общим отсчётам с положительным сигналом ВС. Без единиц."),
    ("normalized", "error"): ("2SE", "2SE = 2 × SD(Aᵢ/Iᵢ) / √N. Используются только общие отсчёты с Iᵢ > 0."),
    ("normalized", "lod"): ("3SD/I", "Оценочный порог отдельного отсчёта при фиксированном уровне ВС. 3 SD фона аналита / средний чистый сигнал ВС по общим отсчётам с Iᵢ > 0."),
    ("net", "error"): ("2SE", "2SE = 2 × SD / √N по оставшимся отсчётам. Не включает неопределённость калибровки."),
    ("ppm", "error"): ("2u", "2u по учтённым вкладам каждой пары. Ограничения указаны в подсказках."),
    ("net", "lod"): ("3SD", "Оценочный порог отдельного отсчёта по 3 SD фона до поправок. При нулевом SD оценка недоступна."),
    ("ppm", "lod"): ("LOD", "Приоритет у LOD из методики. Для остальных каналов показана оценка по 3 SD отдельно для каждой пары. Источник указан в строке."),
}


def pair_keys(a, i):
    """Union of actual channel assignments, preserving project order."""
    if not review.sample(a, i):
        return []
    internal = calibration.selected_internals(a, i)
    refs = dict.fromkeys(j for c in a.trace(i)["channels"] if c not in internal
                         for j in calibration.assigned(a, i, c))
    return [(j, ic) for j in refs for ic in internal]


def reference_name(a, j):
    material = a.materials.get(j, "")
    name = a.items[j]["name"]
    return f"№{j+1} {name}" + (" · " + material if material and material != name else "")


def filter_choices(a):
    """IDs stay distinct even for replicate acquisitions of a single material."""
    refs = {j: reference_name(a, j) + (" · Образец сравнения" if a.items[j].get("comparison") else "")
            for j in a.references}
    return refs, {ic: ic for ic in a.internals}


def _selection(options, key, possible):
    selected = options.get(key)
    if selected is None:
        return None
    require(type(selected) is list and all(type(x) is (int if key == "reference_ids" else str)
                                          and x in possible for x in selected),
            "Проверьте выбор стандартов.")
    return set(selected)


def _normalized(a, i, ic, metric):
    from .analysis import active_stages
    from .uncertainty import local_mean
    from .drift import enabled
    stats = a.stats(i)
    internal = a.signal(i, ic) if calibration.valid_channel(stats, ic) else None
    item = a.items[i]
    for c in a.trace(i)["channels"]:
        if internal is None or not calibration.valid_channel(stats, c):
            yield c, None, "Нет пригодного сигнала аналита или ВС."
            continue
        pairs = list(reduction.valid_pairs(a.signal(i, c), internal))
        n = len(pairs)
        if n < 2:
            yield c, None, "Меньше двух общих отсчётов с положительным сигналом ВС."
            continue
        vals = [x / y for x, y in pairs]
        note = f"N = {n}"
        if not all(map(isfinite, vals)):
            yield c, None, "За пределами численного диапазона."
            continue
        try:
            if metric == "value":
                value = fmean(vals)
            elif metric == "error":
                value = 2 * stdev(vals) / sqrt(n)
            elif c == ic:
                value, note = None, "Внутренний стандарт"
            elif (item.get("despike") or enabled(dict(a.settings.get("drift", {}), background="local", downhole=False))
                  or any(active_stages(item, ch) or not local_mean(a, i, ch) for ch in (ic, c))):
                value, note = None, "Для оценки нужны локальные средние без фильтра и поправок."
            else:
                value = 3 * stats[c]["bg_sd"] / fmean(y for _, y in pairs)
                if not value:
                    value, note = None, "SD фона равна нулю. Порог по такому фону недостоверен."
        except OverflowError:
            value, note = None, "За пределами численного диапазона."
        yield c, value if value is None or isfinite(value) else None, note


def _pair_cells(a, i, results, keys, metric):
    """Keep the original assignments and masks. Never substitute a different pair."""
    by_pair = {key: {} for key in keys}
    internal = calibration.selected_internals(a, i)
    budget = Budget(a, i) if metric == "error" else None
    limits = a.settings.get("limits", {})
    for c, row in results.items():
        if c in internal:
            for (_, ic), cells in by_pair.items():
                cells[c] = (row["ppm"] if metric == "value" and c == ic else None, "Внутренний стандарт")
            continue
        if metric in ("lod", "threshold"):
            lo, hi = a.items[i]["bg"]
            sd = stdev(a.trace(i)["channels"][c][lo:hi+1])
        estimates = {(p["reference"], p["internal"]): p for p in row.get("pairs", ())}
        for pos, (j, ic) in enumerate((j, ic) for j in calibration.assigned(a, i, c) for ic in internal):
            if (j, ic) not in by_pair:
                continue
            estimate = estimates.get((j, ic), {}) if "pairs" in row else row
            factor = estimate.get("factor")
            reason = row.get("pair_issues", {}).get(str(pos), "")
            value = None
            if metric == "lod" and "lod" in limits.get(c, {}):
                value, reason = limits[c]["lod"], limits[c]["source"]
            elif factor is not None:
                if metric in ("lod", "threshold"):
                    value, reason = pair_threshold(a, i, c, j, ic, factor, sd)
                else:
                    value = estimate.get("ppm")
                    if value is None:
                        reason = row.get("pair_issues", {}).get(str(pos), "Не рассчитано")
                    elif budget is not None:
                        u = budget.pair(j, c, ic, value)
                        value, reason = u["two_u"], u["status"]
            by_pair[j, ic][c] = value, reason
    return by_pair


def _matrix_lines(a, i, role, view, metric, results, keys):
    if view == "ppm" and keys:
        for key, cells in _pair_cells(a, i, results, keys, metric).items():
            yield key, cells
        return
    if metric == "value":
        cells = {c: (row.get(view), "") for c, row in results.items()}
    elif view == "ppm":
        cells = {}
        if role == "sample" and metric == "lod":
            for c, rule in a.settings.get("limits", {}).items():
                if c in results and "lod" in rule and c not in calibration.selected_internals(a, i):
                    cells[c] = rule["lod"], rule["source"]
    elif metric == "error":
        cells = {c: (row["two_se"], "") for c, row in results.items()}
    else:
        cells = {r["channel"]: (r["threshold_net"] or None, "3 SD" if r["threshold_net"] else r["status"])
                 for r in detection_report(a, i)["rows"]}
    yield None, cells


_KINDS = {"spot": "Точка", "profile": "Профиль"}
_ROLES = {"sample": "Образец", "reference": "Стандарт", "blank": "Холостая проба"}


def _role(a, i):
    return "reference" if i in a.references else a.items[i].get("role", "sample")


def summary_indices(a, selected):
    def eligible(i):
        return a.items[i].get("included", True) and _role(a, i) == "sample"
    if not selected:
        return [i for i in range(len(a.items)) if eligible(i)]
    require(type(selected) is list and all(type(i) is int and 0 <= i < len(a.items) and eligible(i) for i in selected)
            and len(selected) == len(set(selected)), "Для сводки выберите только включённые образцы.")
    return selected


def _summary(a, selected):
    groups = defaultdict(list)
    for i in summary_indices(a, selected):
        item = a.items[i]
        name = "Выбранные повторы" if selected else item["name"]
        internal = calibration.selected_internals(a, i)
        for channel, values in a.results(i).items():
            if channel not in internal:
                groups[name, item["kind"], channel].append((i, values["ppm"]))
    rows = [["Образец", "Тип", "Канал", "Число записей", "Среднее, ppm", "SD, ppm",
             "RSD, %", "№ измерений"]]
    ids = []
    for (name, kind, channel), members in groups.items():
        by_trace = defaultdict(list)
        for i, value in members:
            if value is not None:
                by_trace[a.items[i]["trace"]].append(value)
        values = [fmean(group) for group in by_trace.values()]
        mean = fmean(values) if values else None
        sd = stdev(values) if len(values) > 1 else None
        rsd = 100 * sd / mean if sd is not None and mean > 0 else None
        ids.append([i for i, _ in members])
        rows.append([name, _KINDS[kind], channel, len(values), mean, sd, rsd,
                     ", ".join(str(i + 1) for i in ids[-1])])
    return rows, ids


def view_options(view, filters, extras):
    options = {}
    if view == "ppm":
        options = {k: list(v) for k, v in filters.items()}
    elif view == "normalized" and "internal_ids" in filters:
        options["internal_ids"] = list(filters["internal_ids"])
    if extras.get(view):
        options["extras"] = list(extras[view])
    return options


def read_sheet(a, view, options):
    import json
    if view == "pairs":
        view, options = "details", dict(pairs=True)
    data, checkpoint = a.batch("series_sheet", 0, None, 0, view=view, options=options)
    return json.loads(data), checkpoint


def in_units(report, unit):
    if unit == "ppm":
        return report
    from . import units
    return dict(report, rows=units.headers_and_rows(report["rows"], unit),
                note=report["note"].replace("ppm", units.title(unit)))


def sheet(a, view, options=None):
    """Keep row membership separate so review labels need no re-computation."""
    if hasattr(a, "batch"):
        return read_sheet(a, view, options or {})[0]
    options = options or {}
    require(view in VIEWS and type(options) is dict, "Неизвестный лист результатов.")
    included = (i for i, item in enumerate(a.items) if item.get("included", True))
    ids, missing, coverage, cell_notes = [], {}, {}, {}
    readiness = {key: [] for key in ("calculated", "partial", "not_calculated", "qc_warning")}
    if view in ("ppm", "net", "normalized"):
        included = list(included)
        ppm = view == "ppm"
        internals = _selection(options, "internal_ids", a.internals) if view != "net" else None
        external = _selection(options, "reference_ids", a.references) if ppm else None
        filtered = external is not None or internals is not None
        metric = options.get("metric", "value")
        require(metric in METRICS, "Неизвестный показатель.")
        code, explanation = _METRIC_INFO.get((view, metric), ("", ""))
        channels = list(dict.fromkeys(c for i in included for c in a.trace(i)["channels"]))
        unit = "ppm" if ppm else "CPS"
        suffix = code if view == "normalized" else (code + ", " if code else "") + unit
        last = "Заданные значения" if ppm else "Предупреждение"
        if metric == "lod" and ppm:
            last = "Источник LOD"
        keys = {i: pair_keys(a, i) for i in included if _role(a, i) == "sample"} if ppm else {}
        split = ppm and (filtered or len(a.references) > 1 or len(a.internals) > 1)
        identity = ["№", "Измерение", "Тип", "Роль"]
        if view == "normalized":
            identity.append("ВС")
            last = "Примечание"
        if split:
            identity.extend(["Внешний эталон", "ВС"])
        extras = result_columns.selection(view, options)
        rows = [[*identity, *result_columns.headers(view, channels, suffix, extras), last]]
        sources = ppm and bool(set(extras) & {"lod", "loq", "reporting"})
        if sources:
            rows[0][-1] += " / Источники пределов"
        for i in included:
            item, role = a.items[i], _role(a, i)
            if view == "normalized":
                if role != "blank":
                    for ic in calibration.selected_internals(a, i):
                        if internals is not None and ic not in internals:
                            continue
                        cells = {c: (v, msg) for c, v, msg in _normalized(a, i, ic, metric)}
                        values = []
                        extra = result_columns.signal_columns(a, i, ic, channels, extras)
                        for c in channels:
                            col = len(identity) + len(values)
                            value, msg = cells.get(c, (None, "Нет канала"))
                            cell_notes[f"{len(ids)}-{col}"] = msg
                            values.append(value)
                            result_columns.append(values, cell_notes, len(ids), len(identity), extras, extra.get(c, {}), value)
                        rows.append([i+1, item["name"], _KINDS[item["kind"]],
                                     standards_workflow.role_text(item, _ROLES[role]), ic, *values,
                                     "" if any(v is not None for v in values) else "Нет расчёта"])
                        ids.append([i])
                continue
            results = {} if role == "blank" else a.results(i)
            if ppm and role == "sample":
                detail = coverage[str(i)] = review.coverage(a, i, results)
                readiness[detail["state"]].append(i)
            selected = keys.get(i)
            if filtered:
                if role == "blank" or (role == "reference" and external is not None and i not in external):
                    continue
                if role == "sample":
                    selected = [(j, ic) for j, ic in selected if (external is None or j in external)
                                and (internals is None or ic in internals)]
                    if not selected:
                        continue
            columns = (result_columns.ppm_columns(a, i, results, selected, extras) if ppm else
                       {None: result_columns.signal_columns(a, i, None, channels, extras)})
            for pair, cells in _matrix_lines(a, i, role, view, metric, results, selected):
                prefix = [i + 1, item["name"], _KINDS[item["kind"]], standards_workflow.role_text(item, _ROLES[role])]
                if split:
                    prefix.extend([reference_name(a, pair[0]), pair[1]] if pair else ["", ""])
                values, comments = [], defaultdict(list)
                extra = columns.get(pair, {})
                for c in channels:
                    col = len(prefix) + len(values)
                    row = results.get(c, {})
                    value, reason = cells.get(c, (None, ""))
                    cell = f"{len(ids)}-{col}"
                    if c not in a.trace(i)["channels"]:
                        missing[cell] = "Нет канала"
                    elif pair and c not in cells:
                        reason = "Для канала выбран другой эталон."
                    elif value is None and not reason:
                        if role == "blank":
                            reason = "Холостая проба"
                        elif ppm and metric == "value":
                            reason = review.missing_reason(a, i, c, row)
                        else:
                            reason = "Эталон" if role == "reference" else "Не рассчитано"
                        if metric == "value" and not pair:
                            missing[cell] = reason
                    if pair and not split and metric == "value" and value is None and c in results:
                        missing[cell] = review.missing_reason(a, i, c, row)
                    if reason or row.get("status"):
                        cell_notes[cell] = " · ".join(filter(None, (reason, row.get("status"))))
                    if ppm and metric == "lod" and value is not None:
                        comments[reason if reason == "3 SD" else "LOD · " + reason].append(c)
                    elif not ppm and row.get("status"):
                        comments[row["status"]].append(c)
                    values.append(value)
                    result_columns.append(values, cell_notes, len(ids), len(prefix), extras, extra.get(c, {}), value)
                if ppm and metric != "lod":
                    assigned = a.references[i] if i in a.references else [pair[1]] if pair else calibration.selected_internals(a, i)
                    comment = ", ".join(c for c, r in results.items() if c in assigned and r["ppm"] is not None)
                elif ppm:
                    comment = "  |  ".join(k + " · " + ", ".join(v) for k, v in comments.items())
                else:
                    comment = " · ".join(", ".join(v) + " · " + k for k, v in comments.items())
                if sources:
                    source_map = defaultdict(list)
                    for ch, fields in extra.items():
                        for k in ("lod", "loq", "reporting"):
                            if k in extras and k in fields:
                                source_map[fields[k][1]].append(ch)
                                break
                    comment = "  |  ".join(filter(None, [comment, *(source + " · " + ", ".join(keys_)
                                          for source, keys_ in source_map.items())]))
                rows.append([*prefix, *values, comment])
                ids.append([i])
        note = ("Концентрации эталонов и ВС — заданные значения. Для холостых проб ppm не рассчитываются."
                if ppm else "Чистый сигнал после поправок. Среднее холостой пробы приведено в деталях расчёта.")
        if ppm and not any(readiness[k] for k in ("calculated", "partial", "qc_warning")):
            note += " Нет результатов для требуемых аналитов. Проверьте список каналов, калибровку и содержание ВС."
        elif ppm and (readiness["partial"] or readiness["not_calculated"] or readiness["qc_warning"]):
            note += " " + " · ".join(f"{review.LABELS[k]} {len(v)}" for k, v in readiness.items() if v)
        skipped = sum(len(d.get("skipped", ())) for d in coverage.values())
        if skipped:
            note = f"Пропущено по фону · {skipped}. " + note
        if explanation:
            note = explanation
        if extras:
            note = result_columns.HINT[view] + " " + note
        if view == "normalized" and not ids:
            note = "Для нормирования выберите внутренний стандарт в разделе «Стандарты»."
        if split:
            note = "Каждая строка пробы соответствует одной паре эталона и ВС. " + note
    elif view in ("limits", "reduction"):
        from .limits import table
        from .method import comparison
        rows = list(table(a) if view == "limits" else comparison(a))
        ids = [[row[0] - 1] for row in rows[1:]]
        note = ("Оценки сохранены со знаком. Лабораторные пределы задаются в методике. 3 SD фона приведены для диагностики."
                if view == "limits" else
                "Те же интервалы и маски для пробы и эталонов. Размах рассчитан при наличии трёх оценок.")
    elif view == "uncertainty":
        rows = [["№", "Измерение", "Канал", "C, ppm", "Пар", "Статус", "u, ppm", "2u, ppm", "u, %", "Вклады"]]
        for i in summary_indices(a, None):
            result, _ = longerich_sheets(a, i, [])
            for entry in result["Концентрации"][1:]:
                rows.append([i + 1, a.items[i]["name"], *entry])
                ids.append([i])
        note = "Для одной пригодной пары показаны учтённые вклады. Для медианы пар общая u не рассчитывается."
        if a.reduction != "ratio_means":
            note = "Для поотсчётной нормализации общая неопределённость не рассчитана."
    elif view == "detection":
        rows = []
        for i in included:
            table = iter(detection_table(detection_report(a, i)))
            header = next(table)
            if not rows:
                rows.append(["№", header[15], *header[:15], *header[16:]])
            for entry in table:
                rows.append([i + 1, entry[15], *entry[:15], *entry[16:]])
                ids.append([i])
        note = ("Оценка для отдельного отсчёта по 3 SD фона. Для подтверждения предела обнаружения "
                "метода нужны независимые холостые пробы.")
    elif view == "blanks":
        rows = list(blanks.table(a))
        ids = [[r[0] - 1] for r in rows[1:]]
        note = "Для бланков рассчитана статистика фоновых отсчётов. Концентрации не назначаются."
    elif view == "summary":
        selected = options.get("indices")
        rows, ids = _summary(a, selected)
        note = ("Выбранные повторы разделены по типу измерения. " if selected else
                "Группы по одинаковому названию и типу измерения. ")
        note += "Показаны расчётные ppm без ВС. Окна одной записи усреднены. Для SD нужны две записи."
    elif view == "quality":
        record, selected = options.get("record"), options.get("indices")
        if not record or not selected:
            rows = []
            note = "Выберите отложенные измерения одного материала и независимую проверочную карточку."
        else:
            report = quality_report(a, selected, record)
            if options.get("repeatability"):
                rows = list(repeatability_table(report))
                ids = [[i for i in selected if a.items[i]["kind"] == r["kind"]] for r in report["summary"]]
            else:
                rows = list(quality_table(report))
                ids = [[r["index"]] for r in report["rows"]]
            note = " ".join(report["warnings"]) or "Проверьте независимость контрольного материала."
            rows[0].append("Источник")
            for row in rows[1:]:
                row.append(report["record"]["source"])
    elif options.get("pairs"):
        rows = list(pairs_table(a))
        ids = [[row[0] - 1] for row in rows[1:]]
        note = "Пары внешнего и внутреннего стандартов, чувствительность и вклады в неопределённость."
    else:
        details = iter(results_table(a))
        rows = [["№", *next(details)]]
        for i in included:
            for _ in a.trace(i)["channels"]:
                rows.append([i + 1, *next(details)])
                ids.append([i])
        note = "Исходные и скорректированные величины по каждому каналу включённых измерений."
    return dict(view=view, rows=rows, ids=ids, note=note, missing=missing, coverage=coverage,
                cell_notes=cell_notes, **readiness)


def display_rows(report):
    """Keep the original numeric sheet stable for consumers expecting the wide data layout."""
    details = report.get("coverage")
    if not details or "Внешний эталон" in report["rows"][0]:
        return report["rows"]
    header, *data = report["rows"]
    rows = [[*header, *review.COVERAGE_HEADERS]]
    for row, indices in zip(data, report["ids"], strict=True):
        rows.append([*row, *review.coverage_cells(details.get(str(indices[0])))])
    return rows


def marked_rows(report, statuses, label, name, demo=False):
    """Include the decision and the scope on each row, even in a filtered spreadsheet."""
    if len(report["rows"]) < 2:
        raise ValueError("На листе нет данных для экспорта.")
    rows = display_rows(report)
    yield [*rows[0], "Проверка измерений", "Статус результатов", "Серия", "Условия"]
    if demo:
        label = "Демонстрационные данные · " + label
    for row, indices in zip(rows[1:], report["ids"], strict=True):
        state = " · ".join(dict.fromkeys(statuses[i] for i in indices))
        yield [*row, state, label, name, report["note"]]
