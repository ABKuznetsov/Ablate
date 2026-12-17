"""Read existing Ablate metadata and review snapshots. No reductions, writes or Qt."""
from functools import lru_cache

from . import calibration as cal, review as checks
from .notation import isotope
from .series import positive


_STEPS = ("import", "roles", "intervals", "external", "internal", "method", "concentrations",
          "qa", "results", "signals", "stability", "profiles", "inclusions", "export")


def _step(state, text, en, indices=()):
    return dict(state=state, text=text, en=en, indices=list(indices))


def _names(keys):
    return ", ".join(isotope(k) for k in keys[:3]) + ("…" if len(keys) > 3 else "")


def _issues(issues, total, default):
    """Show the first relevant diagnosis. The links include other affected samples too."""
    if not issues:
        return default
    ordered = sorted(issues, key=lambda i: ("missing", "warn", "todo").index(issues[i][0]))
    first = ordered[0]
    state, ru, en = issues[first]
    prefix = f"{len(ordered)}/{total}  ·  №{first+1}  ·  "
    return _step(state, prefix + ru, prefix + en, ordered)


def _reference_check(a):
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
                return "missing", "Привязка отключена", "Reference assignment disabled"
            if a.references and a.cal.get("reference_mode") == "kind":
                return "missing", "Нет эталона того же типа", "No reference of the same type"
            return "missing", "Назначьте внешний эталон", "Assign an external standard"
        kind = item["kind"]
        links = item.get("element_references", {})
        base = support(refs, internal, kind)
        for c in targets:
            group = tuple(links[c]) if c in links else refs
            supported = support(group, internal, kind) if c in links else base
            if c in supported:
                continue
            if correction and all(a.items[j]["kind"] != kind for j in group):
                return "missing", "Для поправки дрейфа нужен эталон того же типа", "Drift correction needs a matching type"
            if not any(c in a.trace(j)["channels"] for j in group):
                return "missing", "В эталоне нет канала " + isotope(c), "Reference lacks channel " + isotope(c)
            if not any(c in available[j] for j in group):
                return "missing", "В эталоне не задано содержание " + isotope(c), "No reference value for " + isotope(c)
            return ("missing", "Проверьте канал и содержание ВС в эталоне для " + isotope(c),
                    "Check the IS channel and reference value for " + isotope(c))
        if auto:
            return "warn", "Автопривязка действует · список не закреплён", "Auto-assigned · list not pinned"
        return None

    return check


def _incomplete(detail, values):
    missing = detail["missing"]
    suffix = " · " + _names(missing)
    state = "warn" if detail["state"] == "partial" else "missing"
    count = f"{len(detail['required'])-len(missing)}/{len(detail['required'])}"
    for c in missing:
        if reason := detail.get("reasons", {}).get(c):
            if reason == "Сигнал ≤ фона":
                return state, f"Готово {count} · {isotope(c)} ≤ фона", f"{count} calculated · {isotope(c)} ≤ background"
        row = values.get(c, {})
        if not row.get("gain_ok", True):
            return state, "Недоступна поправка дрейфа · " + isotope(c), "Drift correction unavailable · " + isotope(c)
        if row.get("net") is not None and row["net"] <= 0:
            return state, "Чистый сигнал ≤ 0 · " + isotope(c), "Net signal ≤ 0 · " + isotope(c)
    return state, "Проверьте сигналы и пары эталонов" + suffix, "Check signals and calibration pairs" + suffix


def _quantitative(a, review, samples, index, rows):
    """Check configuration separately from availability of actual concentration estimates."""
    external, internal, method, results, flags = {}, {}, {}, {}, set()
    related = set()
    check = _reference_check(a)
    required = a.settings.get("required_analytes", [])
    limits = a.settings.get("limits", {})
    batch = getattr(a, "_rows", None)
    for i in samples:
        channels = a.trace(i)["channels"]
        selected = tuple(cal.selected_internals(a, i))
        valid = tuple(c for c in selected if c in channels and positive(cal.internal_value(a, i, c)))
        if not selected:
            internal[i] = "missing", "Не выбран ВС", "No internal standard selected"
        elif len(valid) < len(selected):
            absent = [c for c in selected if c not in channels]
            state = "warn" if valid else "missing"
            if absent:
                internal[i] = state, "ВС не измерен · " + _names(absent), "IS not measured · " + _names(absent)
            else:
                names = _names([c for c in selected if c not in valid])
                internal[i] = state, "Не задано содержание ВС · " + names, "Missing sample IS value · " + names
        targets = [c for c in required or channels if c in channels and c not in selected]
        absent = [c for c in required if c not in channels]
        conflict = [c for c in required if c in selected]
        if absent:
            method[i] = "missing", "Нет обязательного канала · " + _names(absent), "Required channel absent · " + _names(absent)
        elif conflict:
            method[i] = "missing", "Аналит выбран как ВС · " + _names(conflict), "Analyte is an IS · " + _names(conflict)
        elif not targets:
            method[i] = "missing", "Нет каналов аналитов", "No analyte channels"
        refs = tuple(cal.assigned(a, i))
        related.update(refs)
        issue = check(i, refs, valid or selected, targets)
        if issue:
            external[i] = issue
        if review and i in review.stale:
            results[i] = "warn", "Нужен пересчёт серии", "Recalculate the series"
            continue
        if review and i in review.failed:
            results[i] = "missing", "Ошибка расчёта", "Calculation failed"
            continue
        values = rows if i == index and rows is not None else batch[i] if batch is not None else None
        detail = review.details.get(i) if review else None
        if values:
            if i == index or not detail:
                detail = checks.coverage(a, i, values)
            if any(row.get("status") or not row.get("gain_ok", True) for row in values.values()):
                flags.add(i)
            for c, rule in limits.items():
                ppm = values.get(c, {}).get("ppm")
                if c in targets and ppm is not None and any(ppm < rule.get(k, 0) for k in ("lod", "loq", "reporting")):
                    flags.add(i)
        if detail and (detail["warnings"] or detail.get("background_notes")):
            flags.add(i)
        blocker = next((issues[i] for issues in (method, external, internal)
                        if i in issues and issues[i][0] == "missing"), None)
        if blocker:
            results[i] = ("warn" if detail and detail["state"] == "partial" else "missing", *blocker[1:])
        elif detail and detail["missing"]:
            results[i] = _incomplete(detail, values or {})
        elif not detail and not (review and i in review.calculated):
            results[i] = "todo", "Рассчитайте серию", "Calculate the series"
        elif detail and detail["state"] == "qc_warning":
            results[i] = "warn", "Есть замечания к расчёту", "Calculation warnings"
    total = len(samples)
    return {
        "external": _issues(external, total, _step("ok", f"Привязаны · {total}", f"Assigned · {total}")),
        "internal": _issues(internal, total, _step("ok", f"Содержание задано · {total}", f"IS values set · {total}")),
        "method": _issues(method, total, None),
        "concentrations": _issues(results, total, _step("ok", f"Рассчитано · {total}", f"Calculated · {total}")),
    }, related, flags


def inspect(a, review, kind, *, index=None, rows=None):
    """Return bilingual, actionable diagnostics for a single revision, indexed by zero-based measurement."""
    if kind not in ("spot", "profile", "all"):
        raise ValueError("Unknown workflow kind")
    out = {k: _step("todo", "Сначала импортируйте данные", "Import data first") for k in _STEPS}
    if not a.items:
        out["import"] = _step("missing", "Нет измерений", "No measurements")
        return out
    n = len(a.items)
    out["import"] = _step("ok", f"Измерений · {n}", f"Measurements · {n}")
    active = [i for i, s in enumerate(a.items) if s.get("included", True) and s.get("role") != "blank"
              and (kind == "all" or s["kind"] == kind)]
    samples = [i for i in active if checks.sample(a, i)]
    if not active or not samples and kind != "all":
        ru, en = {"spot": ("Нет включённых проб-точек", "No active sample spots"),
                  "profile": ("Нет включённых профилей проб", "No active sample profiles"),
                  "all": ("Нет активных измерений, кроме холостых", "No active non-blank measurements")}[kind]
        for k in _STEPS[1:]:
            out[k] = _step("missing" if k in ("roles", "profiles", "signals") else "todo", ru, en)
        return out
    if getattr(review, "analysis", None) is not a:
        review = None
    out["roles"] = _step("ok", f"Проб · {len(samples)}. Эталонов · {len(active)-len(samples)}",
                         f"Samples · {len(samples)}. Standards · {len(active)-len(samples)}")
    out["signals"] = _step("ok", f"Доступно сигналов · {len(active)}", f"Signals available · {len(active)}")
    related, flags = set(), set()
    if samples:
        quant, related, flags = _quantitative(a, review, samples, index, rows)
        out.update(quant)
    else:
        for key in ("internal", "external", "concentrations"):
            out[key] = _step("missing", "Нет активных проб", "No active samples")
    scope = sorted(set(active) | related) if kind == "spot" else active
    pending = [i for i in scope if a.items[i]["auto"]]
    out["intervals"] = (_step("warn", f"Не проверено · {len(pending)}/{len(scope)}",
                               f"Unchecked · {len(pending)}/{len(scope)}", pending) if pending else
                        _step("ok", f"Подтверждено · {len(scope)}", f"Confirmed · {len(scope)}"))
    if kind != "spot" or not out["method"]:
        if a.settings.get("protocol"):
            out["method"] = _step("ok", "В проекте есть протокол обработки", "Processing protocol recorded")
        else:
            out["method"] = _step("todo", "Текущие настройки · протокол не сохранён", "Current settings · no saved protocol")
    profiles = [i for i in samples if a.items[i]["kind"] == "profile"]
    unknown = [i for i in profiles if not positive(a.items[i].get("speed"))]
    if not profiles:
        out["profiles"] = _step("missing", "Нет активных профилей проб", "No active sample profiles")
    elif unknown:
        out["profiles"] = _step("warn", f"Без скорости · {len(unknown)}. Ось времени в с",
                                 f"Speed missing · {len(unknown)}. Time axis in s", unknown)
    else:
        out["profiles"] = _step("ok", f"Шкала в мкм · {len(profiles)}", f"Distance in µm · {len(profiles)}")
    filtered = [i for i in active if a.items[i].get("despike") or a.items[i].get("masks")
                or any("despike" in p["stages"] and all(p[k] == a.items[i][k] for k in ("bg", "signal"))
                       for p in a.items[i].get("extensions", {}).values())]
    out["inclusions"] = (_step("warn", "Есть фильтры или маски. Сравните с исходным сигналом",
                                "Filters or masks active. Compare raw signals", filtered) if filtered else
                         _step("todo", "Проверьте пики на исходном сигнале", "Inspect peaks on the raw signal"))
    issues = set(pending)
    if kind == "spot":
        issues.update(flags)
        for key in ("internal", "external", "method", "concentrations"):
            issues.update(out[key]["indices"])
    if index in scope and rows and any(v.get("status") or not v.get("gain_ok", True) for v in rows.values()):
        issues.add(index)
    conditional = bool(review and review.conditional_time)
    out["stability"] = (_step("warn", "Время серии условное", "Series time is approximate", scope)
                        if conditional else _step("todo", "Сравните фон и сигнал", "Compare background and signal"))
    if conditional:
        issues.update(scope)
    if issues:
        out["qa"] = _step("warn", f"Проверьте измерения · {len(issues)}", f"Review measurements · {len(issues)}",
                          sorted(issues))
        out["results"] = _step("warn", "Проверьте предварительные результаты", "Review preliminary results", sorted(issues))
        out["export"] = _step("warn", "Экспорт возможен с замечаниями", "Review issues before export", sorted(issues))
    else:
        out["qa"] = _step("todo", "Проверьте контрольные карты", "Review the control charts")
        out["results"] = _step("todo", "Проверьте результаты", "Review results")
        out["export"] = _step("todo", "Выберите формат экспорта", "Choose an export format")
    return out
