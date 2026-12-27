"""Tree groups, reference drafts and activation when a trace becomes usable."""
from . import calibration
from .series import require, set_intervals

DESTINATIONS = {
    "spot": ("Точки", "Spots"),
    "profile": ("Профили", "Profiles"),
    "reference": ("Внешние стандарты", "External standards"),
    "comparison": ("Образцы сравнения", "Comparison samples"),
    "blank": ("Холостые пробы", "Blanks"),
}


def group(a, i):
    row = a.items[i]
    if i in a.references or row.get("role") == "reference":
        return "comparison" if row.get("comparison") else "reference"
    return "blank" if row.get("role") == "blank" else row["kind"]


def role_text(item, default):
    return "Образец сравнения" if item.get("comparison") else default


def eligible(item):
    return (item.get("unmarked") or item.get("included", True)) and item.get("role") != "blank"


def samples(items, refs):
    return [i for i, item in enumerate(items)
            if i not in refs and item.get("role", "sample") == "sample" and not item.get("unmarked")]


def amounts(item, primary):
    values = dict(item.get("internal_values", {}))
    if primary and item["internal_ppm"] is not None:
        values[primary] = item["internal_ppm"]
    return values


def assignment(a, names, indices, record):
    """Validate the entire group before either editor asks to replace its composition."""
    from .standard_library import match
    from .standards import validate_record
    doc = validate_record(record)
    name = doc["name"].casefold()
    repeats = [i for i, title in names.items() if title.casefold() == name]
    group = list(dict.fromkeys([*indices, *repeats]))
    require(indices and all(eligible(a.items[i]) for i in group), "Выберите измерения без холостых проб.")
    channels = {i: a.trace(i)["channels"] for i in group}
    keys = dict.fromkeys(c for row in channels.values() for c in row)
    ppm = match(doc, keys)
    missing = [a.items[i]["name"] for i, row in channels.items() if not row.keys() & ppm.keys()]
    require(not missing, "Нет совпадающих каналов у " + ", ".join(missing) + ". Состав сохранён без изменений.")
    return doc, group, ppm, keys


def build_calibration(refs, names, internals, library, comparison_only=False, mode=None):
    cal = dict(standard=None, ppm={}, internal=internals[0] if internals else "")
    materials = {}
    for i, ppm in refs.items():
        ref = dict(ppm=ppm)
        name = names.get(i)
        if name:
            require(materials.setdefault(name.casefold(), ppm) == ppm,
                    f"У материала «{name}» разные составы. Сверьте значения или укажите разные названия материалов.")
            ref["material"] = name
        if cal["standard"] is None:
            cal.update(standard=i, **ref)
        else:
            cal.setdefault("references", []).append(dict(index=i, **ref))
    if comparison_only:
        cal["comparison_only"] = True
    if mode is not None:
        cal["reference_mode"] = mode
    if len(internals) > 1:
        cal["internals"] = internals[1:]
    if library:
        cal["library"] = library
        calibration.prune_library(cal)
    return cal


def apply_editor(settings, previous, comparisons, values_for):
    """Update a detached draft, retaining concentrations by isotope across IS changes."""
    cal = settings["cal"]
    refs = calibration.references(cal)
    internals = set(calibration.internals(cal))
    finalize(settings, previous, comparisons)
    affected = set()
    lost_elements = False
    for i, item in enumerate(settings["items"]):
        values = {}
        if i not in refs and item.get("role", "sample") == "sample":
            values = {k: v for k, v in values_for(i).items() if k in internals}
        item["internal_ppm"] = values.pop(cal["internal"], None)
        item.pop("internal_values", None)
        if values:
            item["internal_values"] = values
        for field, keep in (("reference_ids", refs), ("internal_ids", internals)):
            if field in item and any(k not in keep for k in item[field]):
                item[field] = [k for k in item[field] if k in keep]
                affected.add(i)
        if calibration.prune_elements(item):
            affected.add(i)
            lost_elements = True
    return affected, lost_elements


def draft(a):
    """Populate only the editor. Opening or cancelling it never changes the calculation."""
    refs = dict(calibration.references(a.cal))
    names = calibration.materials(a.cal)
    library = dict(a.cal.get("library", {}))
    for j, row in enumerate(a.items):
        if (row.get("role") != "reference" or j in refs or
                not (row.get("unmarked") or row.get("included", True))):
            continue
        pending = row.get("pending_standard", {})
        refs[j] = pending.get("ppm", {})
        names[j] = pending.get("material", "")
        if pending.get("record"):
            library.setdefault(names[j], pending["record"])
    return refs, names, library, {j for j in refs if a.items[j].get("comparison")}


def _remove(cal, drop):
    if not drop:
        return
    names = calibration.materials(cal)
    kept = [dict(index=j, ppm=values, **({"material": names[j]} if names[j] else {}))
            for j, values in calibration.references(cal).items() if j not in drop]
    first = kept.pop(0) if kept else dict(index=None, ppm={})
    cal.pop("material", None)
    cal.pop("references", None)
    cal.update(standard=first.pop("index"), **first)
    if kept:
        cal["references"] = kept
    calibration.prune_library(cal)


def finalize(settings, previous, comparisons):
    """Apply one editor transaction. Unmarked acquisitions must never enter a fit."""
    rows, cal = settings["items"], settings["cal"]
    refs, names = calibration.references(cal), calibration.materials(cal)
    pending = set()
    for i in set(previous).union(refs):
        row = rows[i]
        row.pop("pending_standard", None)
        row.pop("comparison", None)
        if i not in refs:
            if row.get("role") == "reference":
                row["role"] = "sample"
            continue
        if i in comparisons:
            row["comparison"] = True
        if row.get("unmarked"):
            row["role"] = "reference"
            entry = dict(material=names[i], ppm=refs[i])
            if names[i] in cal.get("library", {}):
                entry["record"] = cal["library"][names[i]]
            if names[i] or refs[i]:
                row["pending_standard"] = entry
            pending.add(i)
    _remove(cal, pending)


def activate(settings):
    """Promote a saved composition after manual or automatic marking in the same revision."""
    if not isinstance(settings, dict) or not isinstance(settings.get("items"), list):
        return
    cal = settings.get("cal")
    for i, row in enumerate(settings["items"]):
        if not isinstance(row, dict) or not isinstance(row.get("pending_standard"), dict):
            continue
        if not (row.get("pending_standard") and row.get("included", True) and not row.get("unmarked")):
            continue
        data = row.pop("pending_standard")
        require("material" in data and "ppm" in data and isinstance(cal, dict), "Проверьте состав эталона.")
        if row.get("role") != "reference":
            continue
        name = data["material"]
        ref = dict(ppm=data["ppm"])
        if name:
            ref["material"] = name
        if cal["standard"] is None:
            cal.update(standard=i, **ref)
        else:
            cal.setdefault("references", []).append(dict(index=i, **ref))
        if "record" in data:
            cal.setdefault("library", {})[name] = data["record"]


def move(session, indices, destination):
    """Reclassify intervals without moving raw data or renumbering manual links."""
    require(destination in DESTINATIONS, "Неизвестная группа.")
    ids = list(dict.fromkeys(indices))
    for i in ids:
        session.check_index(i)
    a = session.analysis
    settings = session.history.settings
    rows = settings["items"]
    standard = destination in ("reference", "comparison")
    drop = set() if standard else set(ids).intersection(a.references)
    for i in ids:
        row = rows[i]
        if group(a, i) == destination:
            continue
        if row.get("role") == "blank":
            row.pop("blank_range", None)
            row.pop("blank_masks", None)
            row.pop("blank_anchor", None)
            if row.pop("whole_trace", False):
                row.update(unmarked=True, included=False, auto=True, bg=[], signal=[])
        if not standard:
            row.pop("pending_standard", None)
        if destination == "comparison":
            row["comparison"] = True
        else:
            row.pop("comparison", None)
        if destination == "blank":
            if row.get("unmarked"):
                set_intervals(row, [0, 1], [2, 3], auto=True)
                row["whole_trace"] = True
            row.update(role="blank", periods=0, blank_anchor=True)
            if row.get("masks"):
                row["blank_masks"] = row.pop("masks")
        elif standard:
            row["role"] = "reference"
        else:
            row.update(role="sample", kind=destination)
    _remove(settings["cal"], drop)
    if drop:
        for row in rows:
            if "reference_ids" in row:
                row["reference_ids"] = [j for j in row["reference_ids"] if j not in drop]
                calibration.prune_elements(row)
    if settings != a.settings:
        session.edit(settings)
