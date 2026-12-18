"""Per-channel provenance for the measurement view, without re-running uncertainty budgets."""
from . import calibration as cal, review, units
from .language import tr
from .notation import isotope, shown


def pair_columns(a, i, rows, unit):
    """Use exactly the individual estimates that formed the summary value."""
    from .series_results import pair_keys, reference_name
    keys = pair_keys(a, i) if rows else []
    if len(keys) < 2:
        return [], {}
    headings = [f"{reference_name(a, j)} · {isotope(ic)}, {tr(units.title(unit))}" for j, ic in keys]
    data = {}
    for c, row in rows.items():
        by_pair = {(p["reference"], p["internal"]): p["ppm"] for p in row.get("pairs", ())}
        data[c] = [units.convert(by_pair.get(key), unit) for key in keys]
    return headings, data


def describe(a, i, c, unit, row):
    """Report only pair estimates contributing to the selected analyte's median."""
    def value(ppm):
        if ppm is None:
            return tr("не задано")
        return shown(units.convert(ppm, unit)) + " " + tr(units.title(unit))

    def external(j):
        material = a.materials.get(j) or tr("материал не указан")
        suffix = " · " + tr("Образец сравнения") if a.items[j].get("comparison") else ""
        return f"№{j+1} {a.items[j]['name']} · {material}{suffix}"

    def heading(n=0, total=0):
        count = f"{n} / {total}" if total else "0"
        return tr("Нормирование") + " · " + isotope(c) + "     " + tr("Использовано пар") + "  " + count

    item = a.items[i]
    if i in a.references:
        ppm = a.references[i].get(c)
        source = tr("Задано в эталоне") + "  " + value(ppm) if ppm is not None else tr("Не задано содержание в эталоне")
        prefix = "" if item.get("comparison") else tr("Внешний эталон") + "  "
        return heading(), prefix + external(i) + "\n" + source
    if item.get("role") == "blank":
        from .blanks import caption
        return tr("Холостая проба"), caption(a, i, tr)
    if item.get("role") == "reference":
        return heading(), tr("Эталон вне калибровки")

    internal = cal.selected_internals(a, i)
    refs = cal.assigned(a, i, c)
    if c in item.get("element_references", {}):
        mode = tr("Назначено для канала") + " " + isotope(c)
    elif "reference_ids" in item:
        mode = tr("Назначено для измерения")
    else:
        mode = tr(review.automatic_label(a))
    used, skipped = [], []
    estimates = {(p["reference"], p["internal"]): p["ppm"] for p in row.get("pairs", ())}
    if "pairs" not in row and row.get("factor") is not None and len(refs) == len(internal) == 1:
        estimates[refs[0], internal[0]] = row["ppm"]
    assigned = [] if c in internal else [(j, ic) for j in refs for ic in internal]
    for pos, (j, ic) in enumerate(assigned):
        result = estimates.get((j, ic))
        pair = f"{external(j)}   ×   {isotope(ic)}"
        if result is not None:
            used.append(f"{pair}   →   {value(result)}")
        else:
            reason = row.get("pair_issues", {}).get(str(pos), "Нет положительной оценки концентрации")
            skipped.append(f"{pair}   ·   {tr(reason)}")

    lines = []
    if c in internal:
        lines.append(tr("Выбран внутренний стандарт. Содержание задано для пробы.")
                     if cal.internal_value(a, i, c) is not None else tr("Не задано содержание ВС"))
    elif not used:
        lines.append(tr("Концентрация не рассчитана"))
    if internal:
        values = [isotope(k) + "  " + value(cal.internal_value(a, i, k)) for k in internal]
        lines.append(tr("ВС в образце") + "   " + "   ·   ".join(values))
    else:
        lines.append(tr("Внутренний стандарт не выбран"))
    if not refs:
        missing = ("Нет эталона того же типа" if "reference_ids" not in item and a.references
                   and a.cal.get("reference_mode") == "kind" else "Нет внешнего эталона")
        lines.append(mode + "   ·   " + tr(missing))
    elif not used and not skipped:
        lines.append(mode + "   ·   " + tr("Внешние эталоны не применялись"))
        lines.extend(external(j) for j in refs)
    else:
        lines.append(mode + ("   ·   Longerich et al., 1996" if used else ""))
        lines.extend(used)
        if skipped:
            lines.append(tr("Не использованы"))
            lines.extend(skipped)
    return heading(len(used), len(used) + len(skipped)), "\n".join(lines)
