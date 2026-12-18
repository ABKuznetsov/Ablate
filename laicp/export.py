"""Tables and figure data always come from the current revision."""

import csv
import io
from itertools import chain, islice
import re

from . import blanks, standards_workflow, calibration as cal
from .analysis import active_stages, local_method
from .figure import figure
from .reporting import LOCAL_FIT_FIELDS, local_channels, local_fit
from .series import DEFAULT_COUNT_POOL, DEFAULT_DESPIKE_THRESHOLD, require
from .timeline import timeline
from .units import convert, iter_converted, title
from .workbook import xlsx


_ROLES = {"sample": "Образец", "reference": "Стандарт", "blank": "Холостая проба"}
_KINDS = {"spot": "Точка", "profile": "Профиль"}
SEPARABLE = frozenset({"raw", "net", "ratio", "ppm", "timeline"})


def _sample_ids(a, kind=None):
    """Keep marked references and the active calibrant out of sample summaries."""
    return [i for i, item in enumerate(a.items)
            if item.get("included", True) and i not in a.references and item.get("role", "sample") == "sample"
            and (kind is None or item["kind"] == kind)]


def _require_profile(a, index):
    require(not a.items[index].get("unmarked"), "Укажите интервалы фона и сигнала.")
    require(a.items[index].get("role") != "blank",
            "Для холостой пробы доступны исходный сигнал и БПФ. Профиль с вычетом фона не рассчитывается.")


def _fit_headers(a):
    if any("linear" in local_channels(s).values() for s in a.items if s.get("local_background")):
        return [f"{name}, {unit.replace('/s', '/с')}" for name, unit in LOCAL_FIT_FIELDS]
    return []


def results_table(a):
    fit = _fit_headers(a)
    extra = ["Локальный фон канала", *fit] if any(s.get("local_background") for s in a.items) else []
    yield ["Анализ", "Файл", "Роль", "Канал", "Фон, CPS", "Среднее, CPS", "Чистый, CPS", "Среднее Aᵢ / Iᵢ",
           "SD, CPS", "RSD, %", "Отношение к ВС", "Концентрация, ppm", "Источник ppm",
           "Тип измерения", "Выбран для калибровки", "Канал отношения", "Пар для ppm",
           "Фон до, CPS", "Чистый до, CPS", "Множитель дрейфа", "Предупреждение",
           "2SE, CPS", "N сигнала", "Заменено в обоих окнах", "N отношений", *extra]
    for i, item in enumerate(a.items):
        if not item.get("included", True):
            continue
        trace = a.trace(i)
        role = "reference" if i in a.references else item.get("role", "sample")
        prefix = [item["name"], trace["source"], standards_workflow.role_text(item, _ROLES[role])]
        suffix = [_KINDS[item["kind"]], "Да" if i in a.references else "Нет"]
        if role == "blank":
            for c, n, mean, sd, se, rsd in blanks.inspect(a, i)[1]:
                yield [*prefix, c, None, mean, None, None, sd, rsd, None, None, "", *suffix,
                       None, None, None, None, None, "", se, n, None, None, *([None] * len(extra))]
            continue
        for c, row in a.results(i).items():
            source = "Задано" if i in a.references or c in cal.selected_internals(a, i) else "Расчёт"
            n = sum(p["ppm"] is not None for p in row["pairs"]) if "pairs" in row else int(
                row["ppm"] is not None and source == "Расчёт")
            method = local_method(item, c)
            detail = [method] if extra else []
            detail.extend(local_fit(row) if method == "linear" else [None] * len(fit))
            yield [*prefix, c, row["bg"], row["mean"],
                   row["net"], row["mean_ratio"], row["sd"], row["rsd"], row["ratio"], row["ppm"],
                   source if row["ppm"] is not None else "", *suffix, cal.primary(a, i), n,
                   row.get("bg_local", row["bg"]), row.get("net_before", row["net"]), row.get("gain", 1.),
                   row.get("status", ""), row["two_se"], row.get("n", item["signal"][1] - item["signal"][0] + 1),
                   row["replaced"], row["mean_ratio_n"], *detail]


def pairs_table(a):
    from .longerich import estimates
    from .uncertainty import Budget

    yield ["№", "Измерение", "Файл", "Канал", "№ эталона", "Эталон", "Материал", "ВС", "ВС в образце, ppm",
           "ВС в эталоне, ppm", "Канал в эталоне, ppm", "Отношение в образце", "Множитель",
           "Оценка, ppm", "Медиана, ppm", "Статус", "S по Longerich (1996), CPS/ppm",
           "R пробы, CPS", "R ВС пробы, CPS", "R эталона, CPS", "R ВС эталона, CPS",
           "u пары, ppm", "2u пары, ppm", "u пары, %", "Условия для u",
           "u ВС пробы, ppm", "u канала в эталоне, ppm", "u ВС эталона, ppm",
           "Отношение в эталоне", "N пробы", "N эталона", "Нормализация"]
    for i in _sample_ids(a):
        budget = Budget(a, i)
        for c, row in a.results(i).items():
            for pair in estimates(a, i, c, budget):
                j, ic, u = pair["j"], pair["ic"], pair["budget"] or {}
                r, n, r_ref, n_ref, c_n, c_ref, c_n_ref = pair["terms"]
                ratio = pair["ratio"]
                yield [i+1, a.items[i]["name"], a.trace(i)["source"], c, j+1, a.items[j]["name"],
                       a.materials[j], ic, c_n, c_n_ref, c_ref, ratio, pair["factor"], pair["ppm"],
                       row["ppm"], pair["status"], pair["S"], r, n, r_ref, n_ref, u.get("u"),
                       u.get("two_u"), u.get("percent"), u.get("status"), budget.u.get((i, ic)),
                       budget.u.get((j, c)), budget.u.get((j, ic)), pair["ref_ratio"],
                       pair["ratio_count"], pair["ref_ratio_count"], a.reduction]


def standard_sources_table(a):
    """Report each composition once, with the original certificate values alongside it."""
    from .standards import matched_key, reference_id, value_info
    yield ["Материал", "№ эталонов", "Канал", "Ключ в карточке", "Применено, ppm", "Исходное, ppm",
           "Неопределённость источника", "Название карточки", "Матрица", "Источник", "Файл источника",
           "Ссылка", "Родитель", "Метка", "ID родителя", "Статус значения", "Источник значения",
           "Редакция", "Тип неопределённости", "Единицы источника", "k", "ID карточки"]
    groups = {}
    for i, material in a.materials.items():
        groups.setdefault(material, []).append(i)
    for material, record in a.cal.get("library", {}).items():
        ids = groups[material]
        numbers = ", ".join(str(i + 1) for i in ids)
        applied = a.references[ids[0]]
        values = record["values"]
        channels = dict.fromkeys(applied)
        for i in ids:
            for c in a.trace(i)["channels"]:
                if matched_key(values, c):
                    channels[c] = None
        card_id = reference_id(record)
        for c in channels or [""]:
            key = matched_key(values, c)
            original = values.get(key)
            ppm = applied.get(c)
            uncertainty = record["uncertainty"].get(key) if key and ppm == original else None
            info = value_info(record, key)
            if ppm is not None and ppm != original:
                info = dict(status="User-defined", source="Ручная правка",
                            revision="", uncertainty_type="", unit="", k=None)
            yield [material, numbers, c, key, ppm, original, uncertainty, record["name"], record["matrix"],
                   record["source"], record["origin"], record["url"], record.get("based_on"),
                   "USER" if record.get("category") == "user" else "", record.get("base_id"),
                   info["status"], info["source"], info["revision"], info["uncertainty_type"],
                   info["unit"], info["k"], card_id]


def drift_table(a):
    settings = a.settings.get("drift", {})
    fit = _fit_headers(a)
    counting = settings.get("background") == "poisson"
    extra = ["Число окон задано", "Окон учтено", "Импульсы фона", "Накопление, с",
             "Верхняя граница 95 % при нуле, CPS", "Окон с выбросами исключено"] if counting else []
    yield ["№", "Измерение", "Тип", "Роль", "Канал", "Шкала времени", "Время фона, с", "Время сигнала, с",
           "Фон измеренный, CPS", "Фон применённый, CPS", "Чистый до, CPS", "Чистый после, CPS",
           "Наклон фона до, CPS/с", "Наклон остатка фона, CPS/с", "Наклон сигнала до, CPS/с",
           "Наклон сигнала после, CPS/с", "R² фона до", "R² сигнала до", "Контроль", "Множитель",
           "Предупреждение", "Модель фона", "Материал контроля", "Выравнивание точек",
           "Модель в центре фона, CPS", "Материал эталона", "ВС", "Отношение к ВС до", "Отношение к ВС после",
           "Чувствительность до, CPS/ppm", "Чувствительность после, CPS/ppm", "RSD до, %", "RSD после, %", *extra, *fit]
    summary = a.trend_summary()
    for c, rows in summary["rows"].items():
        for r in rows:
            blank = r["role"] == "blank"
            method = None if blank else local_method(a.items[r["index"]], c)
            local = a.local_stats(r["index"])[c] if method == "linear" else None
            detail = []
            if counting:
                d = {} if blank or method else a.stats(r["index"])[c].get("count_background", {})
                detail = [None if blank or method or r["bg"] is None else settings.get("pool", DEFAULT_COUNT_POOL) or "Вся серия",
                          *(d.get(key) for key in ("windows", "counts", "exposure", "upper95", "excluded"))]
            yield [r["index"]+1, r["name"], _KINDS[r["kind"]], _ROLES[r["role"]], c,
                   "Прибор" if summary["clock"] else "Условная", r["bg_time"], None if blank else r["time"],
                   local["bg_observed"]["mean"] if local else r["bg_local"],
                   r["bg"], r["net_before"], r["net"], r["bg_slope"],
                   None if blank else r["bg_after"], r["signal_slope"], r["signal_after"],
                   r["bg_r2"], r["signal_r2"], "Да" if r["control"] else "Нет",
                   None if blank else r["gain"], r["status"],
                   "" if blank else "off" if r["bg"] is None else
                   "local:" + method if method else settings.get("background", "local"),
                   "" if blank else settings.get(r["kind"], ""), "Да" if not blank and r["kind"] == "spot"
                   and settings.get("level_spots") else "Нет", r.get("bg_model"), r["material"], r["internal"],
                   r["ratio_before"], r["ratio"], r["sensitivity_before"], r["sensitivity"],
                   r["rsd_before"], r["rsd"], *detail, *(local_fit(local) if local else [None] * len(fit))]


def wide_table(a, field, unit="ppm"):
    ids = _sample_ids(a)
    keys = list(dict.fromkeys(c for i in ids for c in a.trace(i)["channels"]))
    yield ["Анализ", "Файл", *keys]
    for i in ids:
        rows = a.results(i)
        values = (rows.get(c, {}).get(field) for c in keys)
        if field == "ppm" and unit != "ppm":
            values = (convert(v, unit) for v in values)
        yield [a.items[i]["name"], a.trace(i)["source"], *values]


def profiles_table(a, selected=None, periods=0):
    if selected is not None:
        _require_profile(a, selected)
    ids = [selected] if selected is not None else _sample_ids(a, "profile")
    keys = list(dict.fromkeys(c for i in ids for c in a.trace(i)["channels"]))
    ratio_keys = {cal.primary(a, i) for i in ids}
    fields = {"net": "CPS (чист.)", "ratio": f"/ {(next(iter(ratio_keys)) if len(ratio_keys)==1 else '') or 'ВС'}",
              "ppm": "ppm"}
    yield ["Анализ", "Время, с", "От начала, с", "Путь, мкм", "Периодов в окне",
           *(f"{c} {unit}" for unit in fields.values() for c in keys), "Канал отношения"]
    for i in ids:
        p = a.profile(i, periods)
        for j, t in enumerate(p["time"]):
            yield [a.items[i]["name"], t, p["elapsed"][j],
                   p["distance"][j] if p["distance"] else None, periods,
                   *(p[field][c][j] if c in p[field] else None for field in fields for c in keys), cal.primary(a, i)]


def method_table(a, unit="ppm"):
    from .reporting import local_choices
    extra = ["Локальный фон по каналам"] if any(s.get("local_background") for s in a.items) else []
    yield ["Анализ", "Файл", "Фон от, с", "Фон до, с", "Сигнал от, с", "Сигнал до, с",
           "Отсчётов сигнала", "Границы предложены автоматически", "Лазер, Гц", "Скорость, мкм/с",
           "ВС", "ВС, " + title(unit), "Эталон", "Синтетические данные", "Роль", "Тип измерения",
           "Выбран для калибровки", "Прибор", "Дата и время измерения",
           "Фон", "Фильтр Хампеля", "Периодов в окне", "В сводке", "Материал", "Все ВС в " + title(unit),
           "Порог Хампеля, × 1,4826 MAD", "Нормализация", *extra]
    for i, s in enumerate(a.items):
        trace = a.trace(i)
        meta = trace.get("metadata", {})
        t = trace["time"]
        role = "reference" if i in a.references else s.get("role", "sample")
        pending = s.get("unmarked")
        active = role != "blank" and not pending
        if pending:
            # Retain whichever boundaries have been explicitly drawn. A partial
            # selection has no integration count, method or calibration result.
            windows = []
            for key in ("bg", "signal"):
                windows.extend([t[j] for j in s[key]] if s[key] else [None, None])
            windows.extend([None, None])
            calibration = [None, None, None]
        elif role == "blank":
            lo, hi = blanks.bounds(s, trace)
            windows = [None, None, t[lo], t[hi], hi-lo+1, None]
            calibration = [None, None, None]
        else:
            windows = [*(t[j] for j in s["bg"] + s["signal"]),
                       s["signal"][1] - s["signal"][0] + 1, s["auto"]]
            ic = cal.primary(a, i)
            ids = [i] if i in a.references else cal.assigned(a, i) if role == "sample" else []
            calibration = [ic, convert(cal.internal_value(a, i, ic), unit) if ic else None,
                           ", ".join(f"№{j+1} {a.items[j]['name']}" for j in ids)]
        yield [s["name"], trace["source"], *windows, s["laser"],
               s["speed"] if s["kind"] == "profile" else None, *calibration, a.raw["demo"],
               standards_workflow.role_text(s, _ROLES[role]), _KINDS[s["kind"]], "Да" if i in a.references else "Нет",
               meta.get("instrument"), meta.get("acquired"),
               s.get("background", "mean") if active else None,
               None if pending else False if role == "blank" else s.get("despike", False),
               None if pending else 0 if role == "blank" else s.get("periods", 0),
               "Да" if s.get("included", True) else "Нет", a.materials.get(i, ""),
               "" if not active else ", ".join(f"{c} {convert(cal.internal_value(a, i, c), unit) or '—'}"
                                                     for c in cal.selected_internals(a, i)),
               s.get("despike_threshold", DEFAULT_DESPIKE_THRESHOLD) if active and s.get("despike") else None,
               a.reduction if active else None, *([local_choices(s)] if extra else [])]


def masks_table(a):
    yield ["№", "Измерение", "Каналы", "Начало, с", "Конец, с", "Отсчётов в участке", "Примечание"]
    for i, item in enumerate(a.items):
        times = a.trace(i)["time"]
        for mask in item.get("blank_masks" if item.get("role") == "blank" else "masks", []):
            start, end = mask["start"], mask["end"]
            yield [i + 1, item["name"], ", ".join(mask["channels"]), times[start], times[end],
                   end - start + 1, mask.get("note", "")]


def element_references_table(a):
    yield ["№", "Измерение", "Канал", "№ внешних эталонов", "Имена внешних эталонов"]
    for i, item in enumerate(a.items):
        for channel, indices in item.get("element_references", {}).items():
            yield [i + 1, item["name"], channel, ", ".join(str(j + 1) for j in indices),
                   ", ".join(a.items[j]["name"] for j in indices) if indices else "Без калибровки"]


def _saved_filter(item):
    return any("despike" in active_stages(item, c) for c in item.get("extensions", {}))


def _show_replacements(item):
    return (item.get("included", True) and item.get("role") != "blank"
            and (item.get("despike") or _saved_filter(item)))


def replacements(a):
    label = "После фильтра, CPS" if any(_saved_filter(s) for s in a.items) else "Медиана, CPS"
    yield ["Анализ", "Файл", "Канал", "Индекс от нуля", "Время, с", "Исходный, CPS", label]
    for i, s in enumerate(a.items):
        if _show_replacements(s):
            tr = a.trace(i)
            for c, row in a.results(i).items():
                saved = active_stages(s, c).get("despike")
                values = tr["channels"][c]
                for j in row["replaced_indices"]:
                    yield [s["name"], tr["source"], c, j, tr["time"][j], values[j],
                           saved["values"][j] if saved else sorted(values[j-3:j+4])[3]]


def fft_table(a, i, c):
    fft = a.fft(i, c)
    require(not fft["error"], fft["error"])
    yield ["Частота, Гц", f"{c}, амплитуда CPS", "Анализ", "Лазер, Гц", "Ожидаемая частота, Гц",
           "Частота записи, Гц", "N", "fs/N, Гц", "Окно", "Тренд"]
    for f, y in zip(fft["freq"], fft["amplitude"]):
        yield [f, y, a.items[i]["name"], a.items[i]["laser"], fft["alias"],
               fft["fs"], fft["n"], fft["resolution"], "Ханна", "Удалён линейный"]


def status_table(a, result_label, unit):
    """Distinguish the saved protocol from subsequent edits to individual settings."""
    from .reporting import local_rows
    yield ["Параметр", "Значение"]
    yield ["Статус результатов", result_label]
    yield ["Серия", a.settings["name"]]
    yield ["Синтетические данные", "Да" if a.raw["demo"] else "Нет"]
    yield ["Единицы концентрации в таблицах", title(unit)]
    yield ["Включено измерений", sum(item.get("included", True) for item in a.items)]
    yield ["Модель фона серии", a.settings.get("drift", {}).get("background", "local")]
    yield from local_rows(a, range(len(a.items)))
    yield ["Эталоны калибровки", ", ".join(str(i + 1) for i in a.references)]
    yield ["Внутренние стандарты", ", ".join(a.internals)]
    saved = a.settings.get("protocol")
    if saved:
        doc = saved["template"]
        from .protocol import fingerprint
        yield ["Последний применённый протокол", doc["name"]]
        yield ["Редакция протокола", doc.get("revision", "1")]
        yield ["SHA-256 протокола", fingerprint(doc)]
        yield ["Область применения", "Вся серия" if saved["scope"] == "series" else "Выделенные измерения"]
        yield ["Обработано по протоколу", saved["count"]]
        for key, name in (("despike", "Фильтрация"), ("background", "Фон в окне")):
            stage = doc[key]
            yield [name, stage["mode"]]
            if "threshold" in stage:
                yield ["Порог Хампеля, × 1,4826 MAD", stage["threshold"]]
            if "plugin" in stage:
                pin = stage["plugin"]
                yield [name + " · плагин", pin["id"] + " " + pin["version"]]
                yield [name + " · SHA-256", pin["sha256"]]
        yield ["Модель фона протокола", doc["model"]]
        if doc["model"] == "poisson":
            yield ["Окон для редкого счёта", doc["pool"] or "Вся серия"]
        for kind, material in doc["sensitivity"].items():
            yield ["Чувствительность · " + _KINDS[kind], material or "Отключена"]
        yield ["Примечание", "keep сохраняет прежний выбор. После применения протокола возможны ручные правки."]


def _converted(rows, unit):
    if unit == "ppm":
        yield from rows
        return
    data = iter_converted(rows, unit)
    header = next(data, None)
    if header is not None:
        yield [s[:-3] + title(unit) if s in ("Источник ppm", "Пар для ppm") else s for s in header]
        yield from data


def _plugin_tables(a):
    """Export saved values at full resolution, even if the package is gone."""
    entries = []
    for i, item in enumerate(a.items):
        if not item.get("included", True) or item.get("role") == "blank":
            continue
        for channel in item.get("extensions", {}):
            stages = active_stages(item, channel)
            if "model" in stages.get("background", {}) or any("provenance" in s for s in stages.values()):
                entries.append((i, channel, stages))

    def rows():
        for i, channel, stages in entries:
            trace = a.trace(i)
            filt = stages.get("despike", {}).get("values")
            bg = stages.get("background", {})
            model = bg.get("model")
            for j, t in enumerate(trace["time"]):
                yield [i+1, a.items[i]["name"], channel, j, t, trace["channels"][channel][j],
                       filt[j] if filt is not None else None, model[j] if model is not None else bg.get("value")]

    header = ["№", "Измерение", "Канал", "Индекс от нуля", "Время, с", "Исходный, CPS",
              "Фильтр плагина, CPS", "Фон плагина, CPS"]
    # XLSX reserves one of the 1,048,576 rows for column headings.
    limit = 1048575
    data = rows()
    total = sum(len(a.trace(i)["time"]) for i, _, _ in entries)
    for offset in range(0, total, limit):
        suffix = f" {offset // limit + 1}" if total > limit else ""
        yield "Результаты плагинов" + suffix, chain([header], islice(data, limit))


def workbook(a, i, c, periods, *, result_label=None, unit="ppm"):
    # A slash is not valid in an Excel worksheet name.
    concentration_sheet = "Концентрации " + title(unit).replace("/", " на ")
    tables = {"Статус результатов": status_table(a, result_label, unit)} if result_label else {}
    if result_label:
        from .reporting import tables as publication_tables
        tables.update(publication_tables(a, result_label, unit))
        from .qa_overview import table as qa_table
        tables["Сводка QA"] = qa_table(a)
    elif any(item.get("extensions") for item in a.items):
        from .reporting import journal
        tables["Журнал обработки"] = journal(a)
    if a.settings.get("required_analytes") or result_label:
        from .review import coverage_table
        tables["Полнота расчёта"] = coverage_table(a)
    if a.settings.get("limits") or result_label:
        from .limits import table as limits_table
        tables["Пределы методики"] = limits_table(a)
    tables.update(_plugin_tables(a))
    tables.update({"Сигнал CPS": wide_table(a, "net"),
                   concentration_sheet: wide_table(a, "ppm", unit),
                   "Все результаты": results_table(a), "Параметры": method_table(a, unit)})
    if any(s.get("role") == "blank" and s.get("included", True) for s in a.items):
        tables["Холостые пробы"] = blanks.table(a)
    if _sample_ids(a, "profile"):
        tables["Профили"] = profiles_table(a)
    if any(_show_replacements(s) for s in a.items):
        tables["Замены"] = replacements(a)
    if any(s.get("masks") or s.get("blank_masks") for s in a.items):
        tables["Исключённые участки"] = masks_table(a)
    if any(s.get("element_references") for s in a.items):
        tables["Привязки по каналам"] = element_references_table(a)
    if periods and a.items[i].get("role") != "blank" and not a.items[i].get("unmarked"):
        tables["Выбранный с усреднением"] = profiles_table(a, i, periods)
    if not a.fft(i, c)["error"]:
        tables["БПФ выбранного канала"] = fft_table(a, i, c)
    tables["Дрейф"] = drift_table(a)
    if a.references and a.internals:
        tables["Калибровка"] = pairs_table(a)
    if a.cal.get("library"):
        tables["Источники эталонов"] = standard_sources_table(a)
    return xlsx({name: _converted(rows, unit) for name, rows in tables.items()})


def csv_bytes(rows, *, result_label=None, unit="ppm"):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, delimiter=";")
    for index, row in enumerate(_converted(rows, unit)):
        if result_label:
            row = [*row, result_label if index else "Статус результатов"]
        def safe(x):
            if isinstance(x, str) and re.match(r"^\s*[=+@-]", x):
                return "'" + x
            return str(x).replace(".", ",") if isinstance(x, float) else x
        writer.writerow([safe(v) for v in row])
    return stream.getvalue().encode("utf-8-sig")


def drawing(a, i, c, periods, spec):
    en = spec["lang"] == "en"
    label = lambda en_text, ru_text: en_text if en else ru_text
    channels = spec["channels"]
    trace = a.trace(i)
    modes = spec["panels"]
    separate = spec.get("separate", False)
    require(type(separate) is bool)
    if separate:
        require(len(modes) == 1 and modes[0] in SEPARABLE,
                "Для режима «По каналам» выберите одну панель сигнала, профиля или всей серии.")
        require(1 <= len(channels) <= 3, "Для режима «По каналам» выберите от 1 до 3 каналов.")
    available = trace["channels"]
    if set(modes).intersection({"timeline", "trend"}) and not set(modes).intersection({"raw", "net", "ratio", "ppm"}):
        available = {k for j in range(len(a.items)) for k in a.trace(j)["channels"]}
    require(0 < len(channels) <= 12 and len(set(channels)) == len(channels)
            and all(k in available for k in channels),
            "Для рисунка выберите от 1 до 12 каналов.")
    panels = []
    time_label = label("Time (s)", "Время (с)")
    intensity = label("Net intensity (cps)", "Чистый сигнал (имп/с)")
    unit = spec.get("unit", "ppm")
    suffix = label({"wt": "wt. %", "gt": "g/t"}.get(unit, unit), title(unit))
    concentration = label(f"Concentration ({suffix})", f"Концентрация ({suffix})")
    for mode in modes:
        panel = dict(log=bool(spec["log"]), colors=spec["colors"])
        if mode == "trend":
            from .trend_figure import trend_panels
            panels.extend(trend_panels(a, channels, spec))
            continue
        if mode == "raw":
            panel.update(x=trace["time"], series={k: trace["channels"][k] for k in channels},
                         xlabel=time_label, ylabel=label("Intensity (cps)", "Сигнал (имп/с)"))
        elif mode == "timeline":
            view = timeline(a, channels)
            axis = (label("Series time (s, artificial 1 s gaps)", "Условное время серии (с)")
                    if view["xlabel"].startswith("Условное")
                    else label("Time since first reading (s)", "Время от первого отсчёта серии (с)"))
            panel.update(x=view["x"], series=view["series"], xlabel=axis, segments=view["segments"],
                         ylabel=label("Intensity (cps)", "Сигнал (имп/с)"))
        elif mode == "fft":
            fft = a.fft(i, c)
            require(not fft["error"], fft["error"])
            markers = []
            if fft["alias"] is not None:
                folded = a.items[i]["laser"] >= fft["nyquist"]
                name = label("Alias", "Алиас") if folded else label("Laser", "Лазер")
                markers = [(fft["alias"], f'{name} {fft["alias"]:.4g} {label("Hz", "Гц")}')]
            panel.update(x=fft["freq"], series={c: fft["amplitude"]}, markers=markers,
                         xlabel=label("Frequency (Hz)", "Частота (Гц)"),
                         ylabel=label("Amplitude (cps)", "Амплитуда (имп/с)"))
        elif mode in ("spots", "spots_ppm"):
            ids = _sample_ids(a, "spot")
            require(ids, "В этой серии пока нет точек.")
            rows = [a.results(j) for j in ids]

            def column(field):
                return {k: [r.get(k, {}).get(field) for r in rows] for k in channels}

            panel.update(x=list(range(len(ids))), categories=[a.items[j]["name"] for j in ids],
                         series=column("net" if mode == "spots" else "ppm"),
                         xlabel=label("Spot", "Точка"), ylabel=intensity if mode == "spots" else concentration)
            if mode == "spots":
                panel["errors"] = column("sd")
        else:
            require(mode in ("ratio", "ppm", "net"))
            _require_profile(a, i)
            p = a.profile(i, periods)
            use_path = p["distance"] and spec["distance"]
            y_label = {"net": intensity, "ppm": concentration,
                       "ratio": label("Ratio to ", "Отношение к ") + cal.primary(a, i)}[mode]
            panel.update(x=p["distance"] if use_path else p["elapsed"],
                         series={k: p[mode][k] for k in channels},
                         xlabel=label("Distance (µm)", "Расстояние (мкм)") if use_path else
                         label("Elapsed time (s)", "От начала (с)"), ylabel=y_label)
        if mode in ("spots_ppm", "ppm") and unit != "ppm":
            panel["series"] = {key: [convert(v, unit) for v in seq] for key, seq in panel["series"].items()}
        require(any(v is not None for vs in panel["series"].values() for v in vs),
                "Нет данных для панели. Проверьте калибровку и каналы.")
        if separate:
            for key, values in panel["series"].items():
                require(any(v is not None and (not panel["log"] or v > 0) for v in values),
                        f"Для {key} нет значений на выбранной шкале. Уберите канал или измените настройки.")
                lane = dict(panel, series={key: values})
                if panels:
                    # The time scale is shared by every lane. One label strip
                    # keeps the printed panel height independent of name length.
                    lane.pop("segments", None)
                panels.append(lane)
        else:
            panels.append(panel)
    require(1 <= len(panels) <= 3)
    return figure(panels, int(spec["width"]), spec["title"])
