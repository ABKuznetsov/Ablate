"""Read existing Ablate metadata and review snapshots. No reductions, writes or Qt."""
from functools import lru_cache

from . import calibration as cal, language, review as checks
from .guide_decisions import auto_issue
from .notation import isotope
from .series import positive


_STEPS = ("import", "roles", "intervals", "external", "internal", "method", "concentrations",
          "qa", "results", "signals", "stability", "profiles", "inclusions", "export")
_PRIORITY = {"missing": 0, "warn": 1, "todo": 2}


def _issue(i, c, code, target, state, ru, en):
    return dict(index=i, channel=c, code=code, target=target, state=state, text=ru, en=en)


def _unique(issues):
    """The same problem can occur in the coverage, the signal and the calibration step."""
    records = {}
    for entry in issues:
        key = entry["index"], entry["channel"], entry["code"]
        if key not in records or _PRIORITY[entry["state"]] < _PRIORITY[records[key]["state"]]:
            records[key] = entry
    return list(records.values())


def _step(state, text, en, indices=(), *, issues=()):
    return dict(state=state, text=text, en=en, indices=list(indices), issues=list(issues))


def _issues(issues, total, default):
    """Show the first relevant diagnosis. Link every affected sample exactly once."""
    if not issues:
        return default
    ordered = sorted(_unique(issues), key=lambda row: _PRIORITY[row["state"]])
    indices = list(dict.fromkeys(r["index"] for r in ordered if r["index"] is not None))
    first = ordered[0]
    prefix = f"{len(indices)}/{total}  ·  №{indices[0]+1}  ·  " if indices else ""
    if first["channel"]:
        prefix += isotope(first["channel"]) + " · "
    return _step(first["state"], prefix + first["text"], prefix + first["en"], indices, issues=ordered)


def _reference_check(a, accepted_auto):
    """Reuse identical sets of standards across samples. Inspect channel keys only."""
    available = {j: set(a.trace(j)["channels"]).intersection(c for c, v in values.items() if positive(v))
                 for j, values in a.references.items()}
    drift = a.settings.get("drift", {})
    correction = bool(drift.get("spot") or drift.get("profile"))

    @lru_cache(maxsize=128)
    def support(refs, internal, kind):
        channels = set()
        for j in refs:
            if correction and kind != a.items[j]["kind"]:
                continue
            keys = available[j]
            if not internal or not keys.isdisjoint(internal):
                channels.update(keys)
        return channels

    def check(i, refs, internal, targets):
        item = a.items[i]
        auto = "reference_ids" not in item
        if not refs:
            if not auto:
                reason = "unassigned", "Привязка отключена", "Reference assignment disabled"
            elif a.references and a.cal.get("reference_mode") == "kind":
                reason = "reference_kind", "Нет эталона того же типа", "No reference of the same type"
            else:
                reason = "no_reference", "Назначьте внешний эталон", "Assign an external standard"
            yield _issue(i, None, reason[0], "external", "missing", *reason[1:])
            return
        kind = item["kind"]
        links = item.get("element_references", {})
        base = support(refs, internal, kind)
        for c in targets:
            group = tuple(links[c]) if c in links else refs
            supported = support(group, internal, kind) if c in links else base
            if c in supported:
                continue
            if not group:
                reason = "unassigned", "Привязка отключена", "Reference assignment disabled"
            elif correction and all(a.items[j]["kind"] != kind for j in group):
                reason = ("reference_kind", "Для поправки дрейфа нужен эталон того же типа",
                          "Drift correction needs a matching type")
            elif not any(c in a.trace(j)["channels"] for j in group):
                reason = "reference_channel", "В эталоне нет канала", "Channel not measured in reference"
            elif not any(c in available[j] for j in group):
                reason = "reference_value", "В эталоне не задано содержание", "No reference concentration"
            else:
                reason = ("reference_is", "Проверьте канал и содержание ВС в эталоне",
                          "Check the IS channel and concentration in the reference")
            yield _issue(i, c, reason[0], "external", "missing", *reason[1:])
        if auto and i not in accepted_auto:
            yield auto_issue(i)

    return check


@lru_cache(maxsize=512)
def _english(text):
    """Read the built-in dictionary regardless of the active interface language."""
    words = language._strings()
    if text in words:
        return words[text]
    if " · " in text:
        # A background message may itself contain a middle dot; match whole phrases first.
        head, _, tail = text.rpartition(" · ")
        return _english(head) + " · " + _english(tail)
    if " — " in text:
        prefix, value = text.split(" — ", 1)
        if prefix + " —" in words:
            return words[prefix + " —"] + " " + (value if value.isnumeric() else _english(value))
    return "Check the channel and calibration details."


def _signals(i, values, detail):
    """Coalesce raw row warnings and the serialized review for the same channel."""
    notes = {}
    for c, row in values.items():
        status, background = row.get("status", ""), row.get("background_warning", "")
        if status or background or not row.get("gain_ok", True):
            notes[c] = status, background, not row.get("gain_ok", True)
        if row.get("local_limits") and min(row["local_limits"]) < 0:
            yield _issue(i, c, "negative_forecast", "background", "warn",
                         "Прогноз фона ниже нуля. Проверьте наклон.", "Predicted background below zero. Check the slope.")
    for key in ("background_notes", "warnings"):
        for note in detail.get(key, ()):
            c, sep, reason = note.partition(" · ")
            if not sep:
                c, reason = None, note
            if reason in ("Нет канала", "Канал выбран как ВС"):
                continue  # Method checks already identify the channel.
            notes.setdefault(c, (reason, reason if key == "background_notes" else "", False))
    for c, (status, background, failed) in notes.items():
        # Drift combines the background diagnosis and the sensitivity error in one label.
        gain = ""
        for error in ("Мало повторов", "Нет канала в эталоне", "Эталон ≤ 0 CPS", "Вне эталонов",
                      "Недоступна поправка чувствительности."):
            if status == error or status.endswith(" · " + error):
                gain = error
                status = status[:-len(error)].removesuffix(" · ")
                break
        if failed or gain:
            problem = gain or "Недоступна поправка чувствительности."
            yield _issue(i, c, "drift", "stability", "warn", problem, _english(problem))
        message = status or background
        if message:
            is_bg = background or "фон" in message.lower() or "опор" in message.lower()
            target = "background" if is_bg else "signal"
            code = "background" if is_bg else "signal_warning"
            yield _issue(i, c, code, target, "warn", message, _english(message))


def _missing(i, c, row, detail, state):
    reason = detail.get("reasons", {}).get(c)
    if not row.get("gain_ok", True):
        reason = "Недоступна поправка чувствительности."
    elif reason in (None, "Не рассчитано") and row.get("net") is not None and row["net"] <= 0:
        reason = "Сигнал ≤ фона" if row.get("bg") is not None else "Чистый сигнал ≤ 0"
    if not reason or reason == "Не рассчитано":
        return _issue(i, c, "unresolved", "signal", state, "Проверьте сигналы и пары эталонов",
                      "Check signals and calibration pairs")
    if reason == "Сигнал ≤ фона":
        code, target = "below_background", "signal"
    elif reason == "Сигнал ВС ≤ 0":
        code, target = "is_signal", "signal"
    elif reason == "Недоступна поправка чувствительности.":
        code, target = "drift", "stability"
    elif "эталон" in reason.lower() or reason == "Без калибровки":
        code, target = "reference_pair", "external"
    else:
        code, target = "signal", "signal"
    return _issue(i, c, code, target, state, reason, _english(reason))


def _snapshot(a, review, index, rows, scope):
    """Read current records only. Stale/failed calculations must not generate diagnoses."""
    values, details, observations = {}, {}, []
    batch = getattr(a, "_rows", None)
    for i in scope:
        if review and (i in review.stale or i in review.failed):
            continue
        data = rows if i == index and rows is not None else batch[i] if batch is not None and i < len(batch) else None
        detail = review.details.get(i) if review else None
        if data and checks.sample(a, i) and (i == index or not detail):
            detail = checks.coverage(a, i, data)
        values[i], details[i] = data or {}, detail or {}
        observations.extend(_signals(i, values[i], details[i]))
    return values, details, observations


def _quantitative(a, review, samples, values, details, observations, accepted_auto):
    """Report each configuration gap and each independently missing concentration."""
    external, internal, method, results, flags = [], [], [], [], []
    skipped_count = 0
    check = _reference_check(a, accepted_auto)
    required = a.settings.get("required_analytes", [])
    limits = a.settings.get("limits", {})
    by_index = {}
    for entry in observations:
        by_index.setdefault(entry["index"], []).append(entry)
    for i in samples:
        channels = a.trace(i)["channels"]
        selected = tuple(cal.selected_internals(a, i))
        valid = tuple(c for c in selected if c in channels and positive(cal.internal_value(a, i, c)))
        internals, methods = [], []
        if not selected:
            internals.append(_issue(i, None, "no_is", "internal", "missing", "Не выбран ВС",
                                    "No internal standard selected"))
        for c in selected:
            state = "warn" if valid else "missing"
            if c not in channels:
                internals.append(_issue(i, c, "is_channel", "internal", state, "ВС не измерен", "IS not measured"))
            elif c not in valid:
                internals.append(_issue(i, c, "is_value", "internal", state, "Не задано содержание ВС",
                                        "Missing sample IS concentration"))
        targets = [c for c in required or channels if c in channels and c not in selected]
        for c in required:
            if c not in channels:
                methods.append(_issue(i, c, "required_channel", "method", "missing", "Нет обязательного канала",
                                      "Required channel absent"))
            elif c in selected:
                methods.append(_issue(i, c, "required_is", "method", "missing", "Аналит выбран как ВС",
                                      "Analyte is an IS"))
        if not targets and not methods:
            methods.append(_issue(i, None, "no_analytes", "method", "missing", "Нет каналов аналитов",
                                  "No analyte channels"))
        refs = list(check(i, tuple(cal.assigned(a, i)), valid or selected, targets))
        internal.extend(internals)
        method.extend(methods)
        external.extend(refs)
        if review and i in review.stale:
            results.append(_issue(i, None, "stale", "concentrations", "warn", "Нужен пересчёт серии",
                                  "Recalculate the series"))
            continue
        if review and i in review.failed:
            results.append(_issue(i, None, "failed", "concentrations", "missing", "Ошибка расчёта",
                                  "Calculation failed"))
            continue
        data = values[i]
        detail = details[i]
        skipped_count += len(detail.get("skipped", ()))
        if detail.get("skipped") and not detail["required"]:
            results.append(_issue(i, None, "no_analyte_signal", "signal", "missing",
                                  "Нет аналитических сигналов выше фона. Проверьте интервалы или исключите пробу.",
                                  "No analyte signals above background. Check the intervals or exclude the sample."))
        partial = detail.get("state") == "partial"
        state = "warn" if partial else "missing"
        blockers = [v for v in methods + refs + internals if v["state"] == "missing"]
        results.extend(dict(v, state=state) if partial else v for v in blockers)
        blocked = {v["channel"] for v in methods + refs if v["state"] == "missing"}
        if not detail and not blockers and not (review and i in review.calculated):
            results.append(_issue(i, None, "calculate", "concentrations", "todo", "Рассчитайте серию",
                                  "Calculate the series"))
        gaps = detail.get("missing", ())
        if (gaps and len(gaps) == len(detail.get("required", ())) and len(valid) == 1 and not blockers
                and all(detail.get("reasons", {}).get(c) == "Сигнал ВС ≤ 0" for c in gaps)):
            results.append(_issue(i, valid[0], "is_signal", "signal", "missing",
                                  "Сигнал ВС ≤ 0. Проверьте интервалы или исключите пробу.",
                                  "Net IS signal ≤ 0. Check the intervals or exclude the sample."))
            gaps = ()
        for c in gaps:
            if c in blocked:
                continue
            problem = _missing(i, c, data.get(c, {}), detail, state)
            # One missing assignment or IS explains all dependent blank cells.
            if (None in blocked or not valid) and problem["code"] not in ("below_background", "drift"):
                continue
            if problem["code"] == "drift":
                # Keep the more specific diagnosis when available (e.g. not enough replicates).
                for entry in by_index.get(i, ()):
                    if entry["code"] == "drift" and entry["channel"] == c:
                        problem = dict(entry, state=state)
                        break
            results.append(problem)
        if detail.get("state") == "qc_warning":
            results.extend(by_index.get(i, ()))
        for c, rule in limits.items():
            ppm = data.get(c, {}).get("ppm")
            if c not in targets or ppm is None:
                continue
            for key, ru, en in (("lod", "Ниже LOD", "Below LOD"), ("loq", "Ниже LOQ", "Below LOQ"),
                                ("reporting", "Ниже порога выдачи", "Below reporting threshold")):
                if ppm < rule.get(key, 0):
                    flags.append(_issue(i, c, key, "signal", "warn", ru, en))
                    break
    total = len(samples)
    status = _issues(results, total, _step("ok", f"Рассчитано проб · {total}", f"Calculated · {total}"))
    if skipped_count and not results:
        status["text"] += f"\nЗначений на уровне фона или ниже · {skipped_count}"
        status["en"] += f"\nAt or below background · {skipped_count}"
    return {
        "external": _issues(external, total, _step("ok", f"Привязаны · {total}", f"Assigned · {total}")),
        "internal": _issues(internal, total, _step("ok", f"Содержание задано · {total}", f"IS values set · {total}")),
        "method": _issues(method, total, None),
        "concentrations": status,
    }, flags


def inspect(a, review, kind, *, index=None, rows=None, accepted_auto=()):
    """Return bilingual, actionable diagnostics for a single revision, indexed by zero-based measurement."""
    if kind not in ("spot", "profile", "all"):
        raise ValueError("Unknown workflow kind")
    out = {k: _step("todo", "Сначала импортируйте данные", "Import data first") for k in _STEPS}
    if not a.items:
        missing = _issue(None, None, "empty", "import", "missing", "Нет измерений", "No measurements")
        out["import"] = _step("missing", missing["text"], missing["en"], issues=[missing])
        return out
    n = len(a.items)
    out["import"] = _step("ok", f"Измерений · {n}", f"Measurements · {n}")
    active = [i for i, s in enumerate(a.items) if s.get("included", True) and s.get("role") != "blank"
              and (kind == "all" or s["kind"] == kind)]
    samples = [i for i in active if checks.sample(a, i)]
    raw_ids = [i for i, s in enumerate(a.items) if s.get("unmarked") and (kind == "all" or s["kind"] == kind)]
    raw_issues = [_issue(i, None, "unmarked", "intervals", "warn", "Сначала задайте фон и сигнал.",
                         "Set the background and signal intervals first.") for i in raw_ids]
    if raw_ids and (not active or not samples and kind != "all"):
        for key in _STEPS[1:]:
            out[key] = _step("todo", "Сначала задайте фон и сигнал.", "Set the background and signal intervals first.")
        out["roles"] = _step("ok", f"Измерений · {len(raw_ids)+len(active)}", f"Measurements · {len(raw_ids)+len(active)}")
        out["intervals"] = _step("warn", f"Без разметки · {len(raw_ids)}", f"Unmarked · {len(raw_ids)}",
                                  raw_ids, issues=raw_issues)
        return out
    if not active or not samples and kind != "all":
        ru, en = {"spot": ("Нет включённых проб-точек", "No active sample spots"),
                  "profile": ("Нет включённых профилей проб", "No active sample profiles"),
                  "all": ("Нет активных измерений, кроме холостых", "No active non-blank measurements")}[kind]
        problem = _issue(None, None, "no_samples", "roles", "missing", ru, en)
        for k in _STEPS[1:]:
            out[k] = _step("missing" if k in ("roles", "profiles", "signals") else "todo", ru, en, issues=[problem])
        return out
    if getattr(review, "analysis", None) is not a:
        review = None
    out["roles"] = _step("ok", f"Проб · {len(samples)}. Эталонов · {len(active)-len(samples)}",
                         f"Samples · {len(samples)}. Standards · {len(active)-len(samples)}")
    related = {j for i in samples for j in cal.assigned(a, i)} if kind == "spot" else set()
    scope = sorted(set(active) | related)
    values, details, observations = _snapshot(a, review, index, rows, scope)
    out["signals"] = _issues(observations, len(scope),
                             _step("ok", f"Доступно сигналов · {len(active)}", f"Signals available · {len(active)}"))
    issues = list(observations)
    if samples:
        quant, flags = _quantitative(a, review, samples, values, details, observations, set(accepted_auto))
        out.update(quant)
        if kind == "spot":
            for step in quant.values():
                if step:
                    issues.extend(step["issues"])
            issues.extend(flags)
    else:
        for key in ("internal", "external", "concentrations"):
            problem = _issue(None, None, "no_samples", "roles", "missing", "Нет активных проб", "No active samples")
            out[key] = _step("missing", problem["text"], problem["en"], issues=[problem])
    pending = [i for i in scope if a.items[i]["auto"]]
    intervals = raw_issues + [_issue(i, None, "intervals", "intervals", "warn", "Интервалы не проверены",
                        "Intervals not confirmed") for i in pending]
    issues.extend(intervals)
    out["intervals"] = (_step("warn", f"Не проверено · {len(pending)}/{len(scope)}",
                               f"Unchecked · {len(pending)}/{len(scope)}", pending, issues=intervals) if pending else
                        _step("ok", f"Подтверждено · {len(scope)}", f"Confirmed · {len(scope)}"))
    if raw_ids:
        out["intervals"] = _step("warn", f"Без разметки · {len(raw_ids)}", f"Unmarked · {len(raw_ids)}",
                                  raw_ids + pending, issues=intervals)
    if kind != "spot" or not out["method"]:
        if a.settings.get("protocol"):
            out["method"] = _step("ok", "В проекте есть протокол обработки", "Processing protocol recorded")
        else:
            out["method"] = _step("todo", "Текущие настройки · протокол не сохранён", "Current settings · no saved protocol")
    profiles = [i for i in samples if a.items[i]["kind"] == "profile"]
    unknown = [i for i in profiles if not positive(a.items[i].get("speed"))]
    if not profiles:
        problem = _issue(None, None, "no_profiles", "roles", "missing", "Нет активных профилей проб",
                         "No active sample profiles")
        out["profiles"] = _step("missing", problem["text"], problem["en"], issues=[problem])
    elif unknown:
        speed = [_issue(i, None, "speed", "profiles", "warn", "Скорость не задана. Ось времени в с",
                        "Speed missing. Time axis in s") for i in unknown]
        out["profiles"] = _step("warn", f"Без скорости · {len(unknown)}. Ось времени в с",
                                 f"Speed missing · {len(unknown)}. Time axis in s", unknown, issues=speed)
    else:
        out["profiles"] = _step("ok", f"Шкала в мкм · {len(profiles)}", f"Distance in µm · {len(profiles)}")
    filters = []
    for i in active:
        item = a.items[i]
        if item.get("despike"):
            filters.append(_issue(i, None, "despike", "inclusions", "warn", "Включён фильтр выбросов",
                                  "Spike filtering enabled"))
        for c, p in item.get("extensions", {}).items():
            if "despike" in p["stages"] and all(p[k] == item[k] for k in ("bg", "signal")):
                filters.append(_issue(i, c, "plugin_filter", "inclusions", "warn", "Применён фильтр плагина",
                                      "Plugin filter applied"))
        for mask in item.get("masks", ()):
            for c in mask["channels"] or [None]:
                filters.append(_issue(i, c, "mask", "inclusions", "warn", "Исключены участки сигнала",
                                      "Signal segments excluded"))
    filtered = list(dict.fromkeys(f["index"] for f in filters))
    out["inclusions"] = (_step("warn", "Есть фильтры или маски. Сравните с исходным сигналом",
                                "Filters or masks active. Compare raw signals", filtered, issues=_unique(filters))
                         if filtered else _step("todo", "Проверьте пики на исходном сигнале",
                                                "Inspect peaks on the raw signal"))
    stability = [v for v in observations if v["target"] in ("background", "stability")]
    conditional = bool(review and review.conditional_time)
    if conditional:
        timing = _issue(None, None, "time", "stability", "warn", "Время серии условное",
                        "Series time is approximate")
        issues.append(timing)
        out["stability"] = _step("warn", timing["text"], timing["en"], scope, issues=[timing, *stability])
    else:
        out["stability"] = _issues(stability, len(scope),
                                   _step("todo", "Сравните фон и сигнал", "Compare background and signal"))
    shared = _unique(issues)
    affected = sorted({v["index"] for v in shared if v["index"] is not None} | (set(scope) if conditional else set()))
    if shared:
        out["qa"] = _step("warn", f"Проверьте измерения · {len(affected)}", f"Review measurements · {len(affected)}",
                          affected, issues=shared)
        out["results"] = _step("warn", "Проверьте предварительные результаты", "Review preliminary results",
                               affected, issues=shared)
        out["export"] = _step("warn", "Экспорт возможен с замечаниями", "Review issues before export",
                              affected, issues=shared)
    else:
        out["qa"] = _step("todo", "Проверьте контрольные карты", "Review the control charts")
        out["results"] = _step("todo", "Проверьте результаты", "Review results")
        out["export"] = _step("todo", "Выберите формат экспорта", "Choose an export format")
    return out
