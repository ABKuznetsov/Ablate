"""One serializable results sheet for an immutable analysis, without UI dependencies."""
from collections import defaultdict
from statistics import fmean, stdev

from . import calibration, review, blanks, standards_workflow
from .detection import detection_report, detection_table
from .export import pairs_table, results_table
from .longerich import sheets as longerich_sheets
from .quality import quality_report, quality_table, repeatability_table
from .series import require


VIEWS = {"ppm": "Концентрации, ppm", "net": "Интенсивности, CPS",
         "uncertainty": "Неопределённости", "detection": "Пределы обнаружения",
         "limits": "Пределы методики", "reduction": "Сравнение нормализации",
         "blanks": "Холостые пробы", "summary": "Сводка", "quality": "QA/QC", "details": "Детали расчёта"}
_KINDS = {"spot": "Точка", "profile": "Профиль"}
_ROLES = {"sample": "Образец", "reference": "Стандарт", "blank": "Холостая проба"}


def _role(a, i):
    return "reference" if i in a.references else a.items[i].get("role", "sample")


def _summary(a, samples, selected):
    if selected:
        require(type(selected) is list and all(type(i) is int and i in samples for i in selected)
                and len(selected) == len(set(selected)), "Для сводки выберите только включённые образцы.")
        samples = selected
    groups = defaultdict(list)
    for i in samples:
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


def sheet(a, view, options=None):
    """Keep row membership separate so review labels need no re-computation."""
    options = options or {}
    require(view in VIEWS and type(options) is dict, "Неизвестный лист результатов.")
    included = [i for i, item in enumerate(a.items) if item.get("included", True)]
    samples = [i for i in included if _role(a, i) == "sample"]
    ids, missing, coverage, cell_notes = [], {}, {}, {}
    readiness = {key: [] for key in ("calculated", "partial", "not_calculated", "qc_warning")}
    if view in ("ppm", "net"):
        ppm = view == "ppm"
        channels = list(dict.fromkeys(c for i in included for c in a.trace(i)["channels"]))
        unit = "ppm" if ppm else "CPS"
        rows = [["№", "Измерение", "Тип", "Роль", *(f"{c}, {unit}" for c in channels),
                 "Заданные значения" if ppm else "Предупреждение"]]
        for i in included:
            item, role = a.items[i], _role(a, i)
            results = {} if role == "blank" else a.results(i)
            values = [results.get(c, {}).get(view) for c in channels]
            for col, channel in enumerate(channels, 4):
                row = results.get(channel, {})
                if row.get("status"):
                    cell_notes[f"{len(ids)}-{col}"] = row["status"]
                if channel not in a.trace(i)["channels"]:
                    missing[f"{len(ids)}-{col}"] = "Нет канала"
                elif role == "blank":
                    missing[f"{len(ids)}-{col}"] = "Холостая проба"
                elif row.get(view) is None:
                    missing[f"{len(ids)}-{col}"] = (review.missing_reason(a, i, channel, row) if ppm
                                                    else "Не рассчитано")
            if ppm:
                assigned = (a.references[i] if i in a.references else calibration.selected_internals(a, i))
                comment = ", ".join(c for c, r in results.items() if c in assigned and r["ppm"] is not None)
                if role == "sample":
                    detail = coverage[str(i)] = review.coverage(a, i, results)
                    readiness[detail["state"]].append(i)
            else:
                warnings = defaultdict(list)
                for c, r in results.items():
                    if r.get("status"):
                        warnings[r["status"]].append(c)
                comment = " · ".join(", ".join(keys) + " · " + msg for msg, keys in warnings.items())
            rows.append([i + 1, item["name"], _KINDS[item["kind"]], standards_workflow.role_text(item, _ROLES[role]), *values, comment])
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
        for i in samples:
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
        rows, ids = _summary(a, samples, selected)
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
    if not details:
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
