"""Read-only views of one or two Scientific Core settings snapshots."""
from collections import defaultdict
import json
from math import isfinite
from statistics import fmean

from . import calibration as cal, limits, longerich, masks, reduction, units, blanks, standards_workflow
from .analysis import Analysis, active_stages, local_method
from .notation import isotope
from .reporting import LOCAL_FIT_FIELDS, local_fit
from .series import require, validate
from .standards import matched_key, value_info
from .uncertainty import Budget

LABELS = {"ok": "Без замечаний", "warning": "Предупреждение", "error": "Ошибка",
          "assigned": "Заданное значение", "skip": "Не оценивается"}
ROLES = {"reference": "Стандарт", "blank": "Холостая проба", "sample": "Образец"}
BACKGROUNDS = {"local": "В своём окне", "linear": "Линейный тренд", "series": "Между окнами одного типа",
               "robust": "Устойчивый по всей серии", "poisson": "Редкий счёт · Пуассон"}


def checkpoint(session, name):
    """A named immutable setting is a normal, undoable edit in the ACF journal."""
    name = name.strip()
    require(bool(name) and len(name) <= 120 and name.isprintable(), "Введите название до 120 символов.")
    history = session.history
    mark = dict(revision=int(history.revision) + 1, name=name)
    session.edit(dict(history.settings, inspection_checkpoint=mark))
    return history.selected_settings


def keys(a):
    channels = dict.fromkeys(c for t in a.raw["traces"] for c in t["channels"])
    channels.update(dict.fromkeys(a.settings.get("required_analytes", [])))
    return list(channels)


def _role(a, i):
    return "reference" if i in a.references else a.items[i].get("role", "sample")


def _diagnosis(a, i, c, data):
    item, role = a.items[i], _role(a, i)
    required = c in a.settings.get("required_analytes", [])
    if item.get("unmarked"):
        return "skip", "Сначала задайте фон и сигнал.", "signal"
    if not item.get("included", True):
        return "skip", "Исключено из анализа", "signal"
    if role == "blank":
        return "skip", ROLES[role], "signal"
    if c not in a.trace(i)["channels"]:
        return ("error" if required and role == "sample" else "skip"), "Нет канала", "signal"
    if not data.get("gain_ok", True):
        return "error", data.get("status") or "Недоступна поправка чувствительности.", "signal"
    notes = []
    internal = cal.selected_internals(a, i)
    if role == "reference":
        if i not in a.references:
            return "skip", "Эталон вне калибровки", "signal"
        if not a.references[i].get(c):
            return "warning", "Не задано содержание в эталоне", "source"
        if data["net"] <= 0:
            return "error", "Чистый сигнал эталона ≤ 0", "signal"
    elif c in internal:
        if required:
            return "error", "Канал выбран как ВС", "calibration"
        if not cal.internal_value(a, i, c):
            return "error", "Не задано содержание ВС", "calibration"
        if data["net"] <= 0:
            return "error", "Чистый сигнал ВС в образце ≤ 0.", "signal"
    elif data["ppm"] is None:
        if not internal:
            return "error", "Не задан ВС или его содержание", "calibration"
        if not cal.assigned(a, i, c):
            return "error", "Нет внешнего эталона", "calibration"
        from .review import below_background
        if below_background(a, c, data):
            if item["auto"] or data.get("status"):
                return "warning", data.get("status") or "Интервалы не проверены", "signal"
            return "skip", "Сигнал ≤ фона", "signal"
        pairs = list(cal.coefficients(a, i, c))
        if not any(k is not None for _, _, k, _ in pairs):
            reason = " · ".join(dict.fromkeys(why for _, _, _, why in pairs if why))
            source = any(not a.references[j].get(c) or not a.references[j].get(ic) for j, ic, _, _ in pairs)
            return "error", reason or "Без калибровки", "source" if source else "calibration"
        return "error", "Нет положительной оценки концентрации", "signal"
    else:
        rule = a.settings.get("limits", {}).get(c, {})
        if rule:
            status = limits._classification(data["ppm"], rule)
            if status != "Рассчитано":
                notes.append(status)
            if data["ppm"] < rule.get("reporting", 0):
                notes.append("Ниже порога")
        if ("pairs" in data and sum(p["ppm"] is not None for p in data["pairs"])
                < len(internal) * len(cal.assigned(a, i, c))):
            notes.append("Часть пар стандартов недоступна")
    if item["auto"]:
        notes.append("Интервалы не проверены")
    if data.get("status"):
        notes.append(data["status"])
    if notes:
        return "warning", " · ".join(notes), "signal"
    if role == "reference" or c in internal:
        return "assigned", LABELS["assigned"], "source" if role == "reference" else "calibration"
    return "ok", LABELS["ok"], "signal"


def _signal(raw):
    """Compact min/max envelopes for thumbnails only. No scientific input is decimated."""
    if not raw:
        return []
    size = max(1, (len(raw) + 79)//80)
    return [[min(raw[j:j+size]), max(raw[j:j+size])] for j in range(0, len(raw), size)]


def _reference(a, j):
    return f"№{j+1} " + (a.materials[j] or a.items[j]["name"])


def _calibration(a, i, c):
    if i in a.references:
        return _reference(a, i)
    if _role(a, i) != "sample":
        return ""
    return ", ".join(_reference(a, j) for j in cal.assigned(a, i, c))


def overview(a, channel=None, unit="ppm"):
    """Return individual cell diagnoses or one measurement per row for one isotope."""
    channels = [channel] if channel else keys(a)
    out = []
    for i, item in enumerate(a.items):
        role = _role(a, i)
        results = a.results(i) if role != "blank" and not item.get("unmarked") else {}
        cells = [_diagnosis(a, i, c, results.get(c, {})) for c in channels]
        row = dict(index=i, name=item["name"], cells=cells)
        if channel:
            data = results.get(channel, {})
            trace = a.trace(i)["channels"].get(channel)
            known = a.references.get(i, {}).get(channel)
            sensitivity = None
            if known and data.get("net") is not None:
                sensitivity = data["net"]/data.get("gain", 1.)/known
                if not isfinite(sensitivity):
                    sensitivity = None
            internal = cal.selected_internals(a, i) if role == "sample" and not item.get("unmarked") else []
            row.update(signal=_signal(trace), values=[
                units.convert(data.get("ppm"), unit), data.get("bg"), data.get("net"), sensitivity,
                _calibration(a, i, channel) if not item.get("unmarked") else "",
                ", ".join(map(isotope, internal)), cells[0][1], ROLES[role],
                data.get("mean"), data.get("gain", 1.) if data else None])
        out.append(row)
    return dict(channels=channels, rows=out)


def _plugin(rows, stage, info):
    rows.append([stage, info["id"] + " · " + info["version"], ""])
    details = info.get("provenance", info)
    for field in ("algorithm_version", "parameters", "diagnostics", "input_sha256", "runtime_sha256", "sha256"):
        value = details.get(field, info.get(field))
        if value is not None:
            rows.append([field, json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value, ""])


def _fit_rows(row, label=""):
    for (field, unit), value in zip(LOCAL_FIT_FIELDS, local_fit(row), strict=True):
        yield [field, value, f"{unit} · {label}" if label else unit]


def calculation(a, index, channel, unit="ppm"):
    """Use exactly the same calibration pairs, masking and normalization as the result."""
    i, c = index, channel
    item, trace = a.items[i], a.trace(i)
    role = _role(a, i)
    data = a.results(i).get(c, {}) if role != "blank" and not item.get("unmarked") else {}
    code, reason, target = _diagnosis(a, i, c, data)
    title = units.title(unit)
    rows = [["Файл", trace["source"], ""], ["Роль", standards_workflow.role_text(item, ROLES[role]), ""], ["Проверка", reason, ""]]
    report = dict(rows=rows, code=code, reason=reason, target=target, result=None)
    if not data:
        if not item.get("unmarked") and c in trace["channels"]:
            if role == "blank":
                pair, observations = blanks.inspect(a, i)
                _, n, mean, sd, se, rsd = next(r for r in observations if r[0] == c)
                rows.extend([["Фон", " – ".join(str(trace["time"][j]) for j in pair), "с"],
                             ["N", n, ""], ["Среднее", mean, "CPS"], ["SD", sd, "CPS"],
                             ["2SE", se, "CPS"], ["RSD", rsd, "%"]])
            else:
                rows.append(["Среднее", fmean(trace["channels"][c]), "CPS"])
        return report
    drift = a.settings.get("drift", {})
    sensitivity = "Без коррекции"
    if drift.get(item["kind"]):
        sensitivity = ("Медиана откликов / линейная интерполяция" if data.get("gain_ok", True)
                       else "Поправка недоступна")
    local = {"mean": "Среднее", "median": "Медиана", "linear": BACKGROUNDS["linear"], "off": "Без вычитания фона"}
    override = local_method(item, c)
    native = trace["channels"][c]
    for key, text in (("bg", "Фон"), ("signal", "Сигнал")):
        lo, hi = item[key]
        rows.append([text, f"{trace['time'][lo]:.8g} – {trace['time'][hi]:.8g}", "с"])
    before = fmean(native[j] for j in masks.valid_indices(item, c))
    rows.extend([["Исходное среднее без исключённых отсчётов", before, "CPS"],
                 ["Число отсчётов", data["n"], ""], ["Заменено", data["replaced"], ""],
                 ["Среднее после фильтрации", data["mean"], "CPS"],
                 ["Модель фона серии", BACKGROUNDS[drift.get("background", "local")], ""],
                 ["Локальный фон канала" if override else "Локальный фон",
                  local[override or item.get("background", "mean")], ""],
                 *(_fit_rows(data) if override == "linear" else ()),
                 ["Применённый фон", data["bg"], "CPS"],
                 ["Эталон дрейфа", drift.get(item["kind"], ""), ""],
                 ["Модель дрейфа чувствительности", sensitivity, ""],
                 ["Множитель чувствительности", data.get("gain", 1.), ""],
                 ["Чистый сигнал", data["net"], "CPS"],
                 ["Среднее Aᵢ / Iᵢ", data.get("mean_ratio"), ""],
                 ["N отношений", data.get("mean_ratio_n"), ""]])
    if item["kind"] == "spot" and drift.get("level_spots"):
        rows.append(["Наклон до выравнивания", data["level_slope"], "CPS/s"])
    for key, entry in active_stages(item, c).items():
        _plugin(rows, "Плагин · " + key, entry)
    mark = item.get("interval_method")
    if mark and all(mark[key] == item[key] for key in ("signal", "bg")):
        _plugin(rows, "Плагин · интервалы", mark)
    assigned = i in a.references or (role == "sample" and c in cal.selected_internals(a, i))
    if i in a.references:
        rows.append(["Внешний эталон", _reference(a, i), ""])
        doc = a.cal.get("library", {}).get(a.materials[i])
        if doc and (key := matched_key(doc["values"], c)):
            info = value_info(doc, key)
            rows.append(["Источник значения", info["source"], info["status"]])
    if role == "sample" and not assigned:
        rows.extend([["Метод", "Longerich et al. (1996)", longerich.DOI],
                     ["Нормализация", reduction.MODES[a.reduction], ""]])
        pairs = list(longerich.estimates(a, i, c, Budget(a, i)))
        for p in pairs:
            j, ic = p["j"], p["ic"]
            for k, ch in ((i, ic), (j, c), (j, ic)):
                if method := local_method(a.items[k], ch):
                    label = f"№{k+1} · {isotope(ch)}"
                    rows.append(["Локальный фон канала", local[method], label])
                    if method == "linear":
                        rows.extend(_fit_rows(a.local_stats(k)[ch], label))
            rows.extend([["Внешний эталон", _reference(a, j), ""],
                         ["Внутренний стандарт", isotope(ic), ""],
                         ["Сигнал аналита в паре", p["terms"][0], "CPS"],
                         ["Сигнал ВС в паре", p["terms"][1], "CPS"],
                         ["Сигнал аналита в эталоне", p["terms"][2], "CPS"],
                         ["Сигнал ВС в эталоне", p["terms"][3], "CPS"],
                         ["Содержание ВС в пробе", units.convert(p["terms"][4], unit), title],
                         ["Содержание аналита в эталоне", units.convert(p["terms"][5], unit), title],
                         ["Содержание ВС в эталоне", units.convert(p["terms"][6], unit), title],
                         ["Q пробы", p["ratio"], ""], ["Q эталона", p["ref_ratio"], ""],
                         ["Коэффициент K", units.convert(p["factor"], unit), title],
                         ["Q пробы × K", units.convert(p["ppm"], unit), title],
                         ["Статус пары", p["status"], ""]])
            if p["budget"] is not None:
                budget = p["budget"]
                rows.extend([["Стандартная неопределённость пары", units.convert(budget["u"], unit), title],
                             ["Ограничения оценки", budget["status"], ""]])
            doc = a.cal.get("library", {}).get(a.materials[j])
            if doc and (key := matched_key(doc["values"], c)):
                info = value_info(doc, key)
                rows.append(["Источник значения", info["source"], info["status"]])
    report["result"] = units.convert(data.get("ppm"), unit)
    if assigned or role == "sample":
        rows.append(["Заданное значение" if assigned else "Итог · медиана пригодных пар", report["result"], title])
    return report


def _window_ids(a, duplicate):
    for i, item in enumerate(a.items):
        trace = item["trace"]
        key = (trace, *item["signal"]) if trace in duplicate else (trace,)
        yield key, i


def comparison(left, right, unit="ppm", channel=None):
    """A unique trace can move or be renamed. Do not guess links between repeated windows."""
    from collections import Counter
    duplicate = {k for a in (left, right) for k, n in Counter(s["trace"] for s in a.items).items() if n > 1}
    groups = []
    for a in (left, right):
        d = defaultdict(list)
        for key, i in _window_ids(a, duplicate):
            d[key].append(i)
        groups.append(d)
    lmap, rmap = groups
    rows = []
    for key in dict.fromkeys([*lmap, *rmap]):
        left_ids, right_ids = lmap[key], rmap[key]
        matched = len(left_ids) == len(right_ids) == 1
        sides = [(left_ids[0], right_ids[0])] if matched else (
            [(i, None) for i in left_ids] + [(None, j) for j in right_ids])
        for i, j in sides:
            traces = left.raw["traces"][key[0]]["channels"]
            def values(a, k):
                if k is None or _role(a, k) != "sample" or not a.items[k].get("included", True):
                    return {}
                return {c: v["ppm"] for c, v in a.results(k).items() if c not in cal.selected_internals(a, k)}
            before, after = values(left, i), values(right, j)
            if not before and not after:
                continue
            name = right.items[j]["name"] if j is not None else left.items[i]["name"]
            for c in traces:
                if channel and c != channel or c not in before and c not in after:
                    continue
                x, y = before.get(c), after.get(c)
                delta, percent = None, None
                if x is not None and y is not None:
                    delta = units.convert(y-x, unit)
                    if x and isfinite(change := 100*((y-x)/x)):
                        percent = change
                note = "" if delta is not None else "Нет двух оценок" if matched else "Нет однозначной пары окон"
                rows.append([key[0]+1, name, isotope(c), units.convert(x, unit), units.convert(y, unit),
                             delta, percent, note])
    return dict(rows=rows)


def _calculate(raw, params):
    def analysis(settings):
        validate(raw, settings)
        return Analysis(raw, settings)
    current = analysis(params["settings"])
    mode, arg = params["mode"], params["options"]
    if mode == "history":
        report = comparison(analysis(params["previous"]), current, **arg)
    elif mode == "calculation":
        report = calculation(current, **arg)
    elif mode == "explanation":
        from .method_info import explain
        report = explain(current, **arg)
    else:
        report = overview(current, **arg)
    return json.dumps(report, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def run(history, mode, current, previous=None, **options):
    from .execution import execute
    params = dict(mode=mode, settings=history.settings_at(current), options=options)
    if previous is not None:
        params["previous"] = history.settings_at(previous)
    source = history.acquisition

    def compute(payload, options):
        if isinstance(source, bytes):
            return _calculate(json.loads(payload), options)
        with source.reader():
            return _calculate(source.raw, options)

    payload = source if isinstance(source, bytes) else bytes.fromhex(source.digest)
    data, audit = execute("laicp.inspection." + mode, payload, params, compute)
    return json.loads(data), audit
