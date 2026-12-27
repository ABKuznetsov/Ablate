"""One description of the series, review actions and measurement tree for all renderers."""
from dataclasses import dataclass

from . import calibration, groups, notation, review, units
from .language import tr
from .notation import isotope, shown


FILTERS = {"all": "Все состояния", "warnings": "По проверке серии", **review.LABELS,
           "marked": "С разметкой", "masked": "С масками"}
BADGES = dict(unmarked="○", unchecked="◷", confirmed="✓", attention="⚠", error="✕",
              partial="⚠", not_calculated="−", qc_warning="⚠", calculated="✓",
              excluded="×", stale="↻", blank="−")


def navigation():
    return dict(search="Найти измерение", filters=dict(FILTERS), groups=dict(groups.GROUPS),
                favorites="Только избранные измерения", badges=dict(BADGES))


@dataclass(frozen=True)
class Summary:
    states: tuple[str, ...]
    progress: str
    hint: str
    action: str
    caption: str
    count: int


def update(tracker, decisions, a, index, rows):
    tracker.update(a, index, rows)
    decisions.bind(a)
    tracker.accepted_auto = decisions.accepted_auto


def summary(tracker):
    a = tracker.analysis
    states = tuple(tracker.states())
    if not states:
        return Summary((), "", tr("Новый проект"), "", "", 0)
    count = len(states) - states.count("excluded") - states.count("blank")
    n = states.count("unchecked") + states.count("unmarked")
    progress = tr("Интервалы") + f"   {count - n} / {count}"
    items = [f"{tr(review.LABELS[key])}  {states.count(key)}" for key in
             ("unmarked", "unchecked", "stale", "attention", "error", "not_calculated", "partial",
              "qc_warning", "calculated", "excluded") if key in states]
    auto = review.automatic(a)
    if auto:
        items.insert(0, tr(review.automatic_label(a)) + f"  ({len(auto)})")
    elif not a.references:
        items.insert(0, tr("Без калибровки"))
    unmatched = review.automatic(a, unmatched=True)
    if unmatched:
        items.insert(0, tr("Нет эталона того же типа") + f"  ({len(unmatched)})")
    if tracker.conditional_time:
        items.insert(0, tr("Расчёт по условному времени"))
    hint = "    ·    ".join(items) or tr("Интервалы подтверждены")
    if "unmarked" in states:
        action, caption = "unmarked", "Разметить интервалы"
    elif n:
        action, caption = "unchecked", "Проверить интервалы"
    elif set(auto) - tracker.accepted_auto:
        action, caption = "bindings", "Проверить привязку…"
    elif "stale" in states:
        action, caption = "series_results", "Пересчитать ppm"
    elif "partial" in states or "qc_warning" in states:
        action, caption = "series_results", "Проверить результаты"
    elif any(s in states for s in ("attention", "error", "not_calculated")):
        action, caption = "calibration", "Проверить калибровку…"
    elif not a.references and count:
        action, caption = "calibration", "Настроить калибровку…"
    else:
        action, caption = "results", "Открыть результаты"
    return Summary(states, progress, hint, action, tr(caption), count)


def next_measurement(items, current, order, visible):
    """Continue in displayed order, prioritizing proposed intervals after confirmation."""
    candidates = [i for i in order if items[i].get("role") != "blank"
                  and (items[i].get("included", True) or items[i].get("unmarked"))]
    if current not in candidates:
        return next((i for i in candidates if i in visible), None)
    pos = candidates.index(current)
    after = [i for i in candidates[pos+1:] if i in visible]
    return next((i for i in after + candidates[:pos] if i in visible and items[i].get("auto")),
                after[0] if after else None)


def title(a, i, marks):
    item = a.items[i]
    prefix = "★ " if i in a.references else "" if item.get("included", True) or item.get("unmarked") else "○ "
    return ("♥ " if marks.get("favorite") else "") + prefix + item["name"]


def matches(query, favorites, marks, text):
    tags = [s.casefold() for s in marks.get("tags", ())]
    if favorites and not marks.get("favorite"):
        return False
    if query.startswith("#"):
        return query[1:] in tags
    return (query in text.casefold() or query in marks.get("sample", "").casefold()
            or any(query in s for s in tags))


def visible_rows(a, rows, marks, states, flagged, query, favorites, status, tip):
    """Keep the original group order and count matches before the state filter."""
    counts = dict.fromkeys(FILTERS, 0)
    visible = []
    query = query.strip().casefold()
    for _, _, members in rows:
        shown = []
        for i in members:
            item = a.items[i]
            if query or favorites:
                tags = marks.get(str(item["trace"]), {})
                text = f"{i+1} {tip(i)}" if query and not query.startswith("#") else ""
                if not matches(query, favorites, tags, text):
                    continue
            for key in filters(item, states[i], i in flagged):
                counts[key] = counts.get(key, 0) + 1
                if key == status:
                    shown.append(i)
        visible.append(shown)
    return visible, counts


def inspection_options(a):
    return dict(min_count=5, rsd_limit=30, calibration=bool(a.internals or a.references))


def inspection_indices(a, states, options=None):
    """Run only when the user requests the series inspection filter."""
    from .inspection import inspect_series
    return {i for i, _, _ in inspect_series(a, states, **(options or inspection_options(a)))}


def filters(item, state, flagged):
    yield "all"
    if state:
        yield state
    if flagged:
        yield "warnings"
    if not item.get("unmarked"):
        yield "marked"
    if item.get("masks"):
        yield "masked"


def binding_text(a, i, unit):
    if i in a.references or a.items[i].get("role") == "reference":
        role = "Образец сравнения" if a.items[i].get("comparison") else "Внешний эталон"
        material = a.materials.get(i) or a.items[i].get("pending_standard", {}).get("material")
        return role + "  ·  " + (material or a.items[i]["name"])
    if a.items[i].get("role", "sample") != "sample":
        return ""
    names = [f"№{j+1} {a.materials.get(j) or a.items[j]['name']}" for j in calibration.assigned(a, i)]
    standards = [f"{isotope(c)}  {shown(units.convert(calibration.internal_value(a, i, c), unit))} {units.title(unit)}"
                 for c in calibration.selected_internals(a, i)]
    auto = "reference_ids" not in a.items[i]
    if not names and auto and a.references and a.calibration.get("reference_mode") == "kind":
        names = ["Нет эталона для профиля" if a.items[i]["kind"] == "profile" else "Нет эталона для точки"]
    if not names and not standards:
        return "Без калибровки"
    prefix = review.automatic_label(a) + "  ·  " if names and auto else "Эталон  ·  "
    return prefix + (", ".join(names) or "не задан") + "\nВС  ·  " + (", ".join(standards) or "не задан")

def missing_channel(key):
    """Include the import key when the user needs to find a missing analyte."""
    formatted = notation.isotope(key)
    return f"{formatted} ({key})" if formatted != key else key


_STATUS_HINTS = {
    "unmarked": "Задайте фон и сигнал вручную или нажмите «Авто».",
    "unchecked": "Границы предложены автоматически. Проверьте фон и сигнал на графике.",
    "confirmed": "Всё в порядке с интервалами.",
    "calculated": "Все требуемые аналиты рассчитаны.",
    "excluded": "Измерение отключено и не входит в сводку.",
    "blank": "Это измерение служит для оценки фона.",
    "stale": "После изменений пересчитайте серию в результатах.",
    "error": "Откройте результаты и проверьте настройки калибровки.",
}


def _grouped_notes(notes):
    """Keep repetitive channel warnings readable in a single screen tooltip."""
    groups = {}
    for note in notes:
        channel, sep, reason = note.partition(" · ")
        if sep:
            groups.setdefault(reason, []).append(notation.isotope(channel))
        else:
            groups.setdefault(note, [])
    for reason, keys in list(groups.items())[:5]:
        names = ", ".join(keys[:7])
        if len(keys) > 7:
            names += f" … +{len(keys)-7}"
        yield tr(notation.channels(reason)) + (" · " + names if names else "")
    if len(groups) > 5:
        yield f"… +{len(groups)-5}"


def measurement_status(a, i, status, detail):
    """Explain a review badge from its current snapshot without running a reduction."""
    lines = [tr(review.LABELS[status])]
    if status in _STATUS_HINTS:
        lines.append(tr(_STATUS_HINTS[status]))
    if status == "attention":
        keys = calibration.selected_internals(a, i)
        if not calibration.assigned(a, i):
            lines.append(tr("Нет внешнего эталона"))
        elif "reference_ids" not in a.items[i]:
            lines.append(tr("Эталоны подобраны автоматически. Можно считать без закрепления."))
        if not keys:
            lines.append(tr("Внутренний стандарт не выбран"))
        for key in keys:
            if not calibration.internal_value(a, i, key):
                lines.append(notation.isotope(key) + " · " + tr("Не задано содержание ВС"))
    if detail and review.sample(a, i) and status not in ("stale", "excluded", "error"):
        summary = tr(review.coverage_text({**detail, "missing": list(map(missing_channel, detail["missing"]))}))
        if len(detail["missing"]) > 5:
            names = ", ".join(map(missing_channel, detail["missing"][:5]))
            n = len(detail["required"])
            summary = (tr(review.LABELS[detail["state"]]) + f" · {n-len(detail['missing'])}/{n}\n"
                       + tr("Без расчёта") + f" · {names} … +{len(detail['missing'])-5}")
        if status == detail["state"]:
            lines[0] = summary
        else:
            lines.append(summary)
        lines.extend(_grouped_notes(f"{c} · {r}" for c, r in detail.get("reasons", {}).items()))
        lines.extend(_grouped_notes(detail["warnings"]))
        if notes := detail.get("background_notes"):
            lines.append(tr("Проверьте фон в «Обработке»."))
            lines.extend(_grouped_notes(notes))
    return "\n".join(lines)


def describe(tracker, i, marks, unit):
    a = tracker.analysis
    text = measurement_status(a, i, tracker.status(i), tracker.details.get(i))
    if i in tracker.accepted_auto:
        text += "\n" + tr("Автоподбор эталонов подтверждён.")
    name = a.items[i]["name"] + "  ·  " + a.trace(i)["source"]
    labels = " · ".join(filter(None, (marks.get("sample"), *marks.get("tags", ()))))
    tip = "\n".join(filter(None, (name, text, tr(binding_text(a, i, unit)), labels)))
    return text, tip
