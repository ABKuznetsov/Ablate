"""Series review and analytical dependencies. All state belongs to a workspace."""
from math import isfinite

from . import calibration as cal

LABELS = dict(unmarked="Без разметки", unchecked="Интервалы не проверены", confirmed="Интервалы подтверждены",
              attention="Требует внимания", error="Ошибка расчёта",
              partial="Рассчитано частично", not_calculated="Не рассчитано",
              qc_warning="Рассчитано с замечаниями",
              calculated="Концентрации рассчитаны", excluded="Исключено из анализа",
              stale="Нужен пересчёт", blank="Холостая проба")


def sample(a, i):
    return i not in a.references and a.items[i].get("role", "sample") == "sample"


def inclusion_actions(a, indices):
    """Offer reversible batch changes for marked records outside the calibration set."""
    for enabled in (False, True):
        targets = [i for i in indices if i not in a.references and not a.items[i].get("unmarked")
                   and a.items[i].get("included", True) != enabled]
        if targets:
            yield enabled, targets


def missing_reason(a, i, c, row):
    """Explain one empty concentration cell without vetoing other channels."""
    if a.items[i].get("role") == "blank":
        return "Холостая проба"
    if i in a.references:
        return "Не задано"
    if not a.references:
        return "Без калибровки"
    if not row.get("gain_ok", True):
        return "Недоступна поправка чувствительности."
    if c in cal.selected_internals(a, i):
        return "Не задано содержание ВС"
    if not cal.selected_internals(a, i):
        return "Внутренний стандарт не выбран"
    # If some cards lack the element, prioritise a reason from a usable
    # coefficient. A negative mean alone need not describe a masked pair.
    issues = set(row.get("pair_issues", {}).values())
    if "Чистый сигнал аналита в образце ≤ 0." in issues:
        return "Сигнал ≤ фона" if row.get("bg") is not None else "Чистый сигнал ≤ 0"
    if "Чистый сигнал ВС в образце ≤ 0." in issues:
        return "Сигнал ВС ≤ 0"
    if issues == {"Укажите концентрации аналита и ВС в эталоне."}:
        return "Проверьте состав эталона"
    if len(issues) == 1:
        return next(iter(issues))
    if not cal.assigned(a, i, c):
        return "Нет внешнего эталона"
    return "Не рассчитано"


def below_background(a, c, row):
    """Only a measured, optional analyte with a usable calibration can be set aside."""
    if (a.settings.get("required_analytes") or c in a.settings.get("limits", {})
            or row.get("ppm") is not None or not row.get("gain_ok", True)):
        return False
    net, bg = row.get("net"), row.get("bg")
    if net is None or bg is None or not isfinite(net) or not isfinite(bg) or net > 0:
        return False
    # Pair-specific masks can change the sign. Require independent confirmation
    # from a valid analyte/IS pair and keep unrelated calculation failures visible.
    issues = set(row.get("pair_issues", {}).values())
    return ("Чистый сигнал аналита в образце ≤ 0." in issues
            and issues <= {"Чистый сигнал аналита в образце ≤ 0.",
                           "Укажите концентрации аналита и ВС в эталоне."})


def coverage(a, i, rows, *, channels=None):
    """Assess calculated analytes only. Assigned values never satisfy a required result."""
    measured = a.trace(i)["channels"]
    internal = set(cal.selected_internals(a, i))
    targets = a.settings.get("required_analytes") or [c for c in measured if c not in internal]
    if channels is not None:
        targets = [c for c in channels if c not in internal]
    is_sample = sample(a, i)
    skipped = [c for c in targets if is_sample and c in measured and c not in internal
               and below_background(a, c, rows.get(c, {}))]
    reasons = dict.fromkeys(skipped, "Сигнал ≤ фона")
    required = [c for c in targets if c not in reasons]
    missing, notes, advisories = [], [], []
    for c in required:
        row = rows.get(c, {})
        value = row.get("ppm")
        if c not in measured:
            missing.append(c)
            notes.append(f"{c} · Нет канала")
        elif c in internal:
            missing.append(c)
            notes.append(f"{c} · Канал выбран как ВС")
        elif not is_sample or type(value) not in (int, float) or not isfinite(value):
            missing.append(c)
            if row:
                reasons[c] = missing_reason(a, i, c, row)
    for c in targets:
        row = rows.get(c, {})
        if row.get("status"):
            # Replacing a background anchor is a channel-level advisory. It
            # never invalidates a numeric result or hides a separate failure.
            target = advisories if row.get("background_warning") == row["status"] else notes
            target.append(c + " · " + row["status"])
    if len(missing) == len(required):
        state = "not_calculated"
    elif missing:
        state = "partial"
    else:
        state = "qc_warning" if notes else "calculated"
    return dict(required=required, missing=missing, skipped=skipped, state=state, warnings=notes, reasons=reasons,
                background_notes=advisories)


def coverage_text(detail):
    n = len(detail["required"])
    missing = detail["missing"]
    label = LABELS[detail["state"]]
    skipped = len(detail.get("skipped", ()))
    if not n:
        return "Нет аналитических сигналов выше фона" if skipped else "Нет каналов аналитов"
    note = f" · Пропущено по фону · {skipped}" if skipped else ""
    return f"{label} · {n-len(missing)}/{n}" + note + (" · Без расчёта · " + ", ".join(missing) if missing else "")


COVERAGE_HEADERS = ["Полнота расчёта", "Требуемые аналиты", "Без расчёта", "Замечания к расчёту"]


def coverage_cells(detail):
    if not detail:
        return [""] * len(COVERAGE_HEADERS)
    grouped = {}
    for c, reason in detail.get("reasons", {}).items():
        grouped.setdefault(reason, []).append(c)
    notes = [", ".join(keys) + " · " + reason for reason, keys in grouped.items()]
    return [LABELS[detail["state"]], ", ".join(detail["required"]), ", ".join(detail["missing"]),
            " · ".join([*notes, *detail["warnings"], *detail.get("background_notes", [])])]


def coverage_table(a, *, channels=None):
    rows = [["№", "Измерение", *COVERAGE_HEADERS]]
    for i, item in enumerate(a.items):
        if sample(a, i) and item.get("included", True):
            detail = coverage(a, i, a.results(i), channels=channels)
            rows.append([i+1, item["name"], *coverage_cells(detail)])
    return rows


def automatic_label(a):
    if a.cal.get("comparison_only"):
        return "Авто · образцы сравнения"
    return "Авто · по типу" if a.cal.get("reference_mode") == "kind" else "Авто · все эталоны"


def automatic(a, *, unmatched=False):
    """Only real assignments may be confirmed. Leave unmatched samples eligible for future standards."""
    if not a.references:
        return []
    return [i for i, s in enumerate(a.items) if sample(a, i) and s.get("included", True)
            and "reference_ids" not in s and bool(cal.assigned(a, i)) != unmatched]


def changed_samples(old, new):
    """Propagate a standard edit only to consumers, unless a shared model depends on it."""
    all_samples = {i for i in range(len(new.items)) if sample(new, i)}
    if len(new.items) != len(old.items) or any(new.settings.get(k) != old.settings.get(k)
                                               for k in ("drift", "limits", "reduction", "required_analytes")):
        return all_samples
    drift = new.settings.get("drift", {})
    shared = drift.get("background", "local") != "local"
    affected = set()
    changed = {i for i in old.references.keys() | new.references.keys()
               if old.references.get(i) != new.references.get(i) or old.materials.get(i) != new.materials.get(i)}
    for i, (before, after) in enumerate(zip(old.items, new.items)):
        if before == after:
            continue
        keys = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
        if shared and keys.intersection({"trace", "bg", "background", "role", "despike",
                                         "despike_threshold", "extensions", "included"}):
            return all_samples
        if keys - {"name", "auto", "periods", "speed", "laser", "included",
                   "internal_ppm", "internal_values", "internal_ids", "reference_ids", "element_references"}:
            changed.add(i)
    for i in all_samples:
        before, after = old.items[i], new.items[i]
        if (i in changed or changed.intersection(cal.assigned(old, i) + cal.assigned(new, i))
                or cal.assigned(old, i) != cal.assigned(new, i)
                or cal.selected_internals(old, i) != cal.selected_internals(new, i)
                or any(before.get(k) != after.get(k) for k in ("internal_ppm", "internal_values", "element_references"))
                or any(old.internal != new.internal and k in (old.internal, new.internal)
                       for k in cal.selected_internals(new, i))):
            affected.add(i)
    for kind in ("spot", "profile"):
        if drift.get(kind) and any(j in changed and s["kind"] == kind and
                                   (j in old.references or j in new.references)
                                   for j, s in enumerate(new.items)):
            affected.update(i for i in all_samples if new.items[i]["kind"] == kind)
    return affected


class Review:
    def __init__(self):
        self.analysis = None
        self.stale = set()
        self.calculated = set()
        self.accepted_auto = set()
        self.details = {}
        self.failed = set()
        self.conditional_time = False

    def update(self, a, index, rows):
        if self.analysis is None or self.analysis.raw is not a.raw:
            self.__init__()
        elif self.analysis is not a:
            changed = changed_samples(self.analysis, a)
            if len(self.analysis.items) != len(a.items):
                self.__init__()
            active = {i for i, item in enumerate(a.items) if sample(a, i) and item.get("included", True)}
            self.stale.intersection_update(active)
            self.calculated.intersection_update(active)
            self.failed.intersection_update(active)
            self.details = {i: row for i, row in self.details.items() if i in active}
            self.stale.update(changed & (self.calculated | self.details.keys()))
            self.calculated.difference_update(changed)
            self.failed.difference_update(changed)
            for i in changed:
                self.details.pop(i, None)
        fresh = self.analysis is not a
        self.analysis = a
        if fresh:
            from .timeline import _offsets
            config = a.settings.get("drift", {})
            timed = config.get("background") in ("series", "robust", "poisson") or config.get("profile") or config.get("spot")
            self.conditional_time = bool(timed and _offsets(a.raw["traces"]) is None)
        if not a.references and not a.internals and not a.settings.get("required_analytes"):
            self.stale.clear()
            self.calculated.clear()
            self.failed.clear()
            self.details.clear()
            return
        batch = getattr(a, "_rows", None)
        for i, record in (enumerate(batch) if batch is not None and fresh else [(index, rows)]):
            if not sample(a, i) or not a.items[i].get("included", True):
                continue
            detail = self.details[i] = coverage(a, i, record)
            if i == index:
                self.stale.discard(i)
            self.failed.discard(i)
            if detail["state"] == "calculated":
                self.calculated.add(i)
            else:
                self.calculated.discard(i)

    def complete(self, calculated, details=None):
        self.details = {int(i): row for i, row in (details or {}).items()}
        self.calculated = set(calculated)
        self.stale.clear()
        if self.analysis is not None:
            self.failed = {i for i, s in enumerate(self.analysis.items)
                           if sample(self.analysis, i) and i not in self.calculated and i not in self.details
                           and s.get("included", True) and self.configured(i)}

    def configured(self, i):
        a = self.analysis
        keys = cal.selected_internals(a, i)
        return bool(keys and cal.assigned(a, i) and all(cal.internal_value(a, i, c) for c in keys))

    def status(self, i):
        a = self.analysis
        s = a.items[i]
        if s.get("unmarked"):
            return "unmarked"
        if not s.get("included", True):
            return "excluded"
        if s.get("role") == "blank":
            return "blank"
        if s.get("auto"):
            return "unchecked"
        if sample(a, i) and (a.references or a.internals or a.settings.get("required_analytes")):
            if i in self.stale:
                return "stale"
            if i in self.failed:
                return "error"
            detail = self.details.get(i)
            if detail and detail["state"] != "calculated":
                return detail["state"]
            if not self.configured(i) or ("reference_ids" not in s and i not in self.accepted_auto):
                return "attention"
            if i in self.calculated:
                return "calculated"
        return "confirmed"

    def states(self):
        return [self.status(i) for i in range(len(self.analysis.items))] if self.analysis else []
