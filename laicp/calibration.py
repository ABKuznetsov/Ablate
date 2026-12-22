"""Calibration inputs and independent estimates for explicit sample/reference pairs."""
from statistics import median

from . import longerich, reduction


def references(cal):
    result = {}
    if cal["standard"] is not None:
        result[cal["standard"]] = cal["ppm"]
    result.update((r["index"], r["ppm"]) for r in cal.get("references", []))
    return result


def materials(cal):
    result = {}
    if cal["standard"] is not None:
        result[cal["standard"]] = cal.get("material", "")
    result.update((r["index"], r.get("material", "")) for r in cal.get("references", []))
    return result


def prune_library(cal):
    """Keep a material snapshot until its last reference acquisition is removed."""
    if "library" in cal:
        used = set(materials(cal).values())
        cal["library"] = {k: v for k, v in cal["library"].items() if k in used and k.strip()}
        if not cal["library"]:
            del cal["library"]


def internals(cal):
    return ([cal["internal"]] if cal["internal"] else []) + cal.get("internals", [])


def internal_value(a, i, channel):
    if i in a.references:
        return a.references[i].get(channel)
    item = a.items[i]
    if channel == a.internal:
        return item["internal_ppm"]
    return item.get("internal_values", {}).get(channel)


def assigned(a, i, channel=None):
    item = a.items[i]
    override = item.get("element_references", {}).get(channel)
    if override is not None:
        return list(override)
    if "reference_ids" in item:  # an empty manual list explicitly disables calibration
        return list(item["reference_ids"])
    return [j for j in a.references
            if (not a.cal.get("comparison_only") or a.items[j].get("comparison"))
            and (a.cal.get("reference_mode") != "kind" or a.items[j]["kind"] == item["kind"])]


def prune_elements(item):
    """Drop unavailable links in a draft. The caller must confirm any losses."""
    links = item.get("element_references", {})
    if not links:
        return False
    available = set(item.get("reference_ids", ()))
    kept = {c: ids for c, refs in links.items() if (ids := [j for j in refs if j in available])}
    if links == kept:
        return False
    if kept:
        item["element_references"] = kept
    else:
        item.pop("element_references", None)
    return True


def selected_internals(a, i):
    return list(a.internals if i in a.references else a.items[i].get("internal_ids", a.internals))


def primary(a, i):
    keys = selected_internals(a, i)
    return keys[0] if keys else ""


def remove_item(settings, index):
    """Preserve explicit links on deletion. An empty list never becomes 'all'."""
    items, cal = settings["items"], settings["cal"]
    items.pop(index)
    names = materials(cal)
    refs = [dict(index=j - (j > index), ppm=ppm, material=names[j])
            for j, ppm in references(cal).items() if j != index]
    first = refs[0] if refs else dict(index=None, ppm={}, material="")
    cal.update(standard=first["index"], ppm=first["ppm"])
    if first["material"] or "material" in cal:
        cal["material"] = first["material"]
    if "references" in cal:
        cal["references"] = refs[1:]
    prune_library(cal)
    for s in items:
        if "reference_ids" in s:
            if s.get("element_references"):
                s["element_references"] = {c: [j - (j > index) for j in ids if j != index]
                                           for c, ids in s["element_references"].items()}
            s["reference_ids"] = [j - (j > index) for j in s["reference_ids"] if j != index]
            prune_elements(s)


def valid_channel(stats, c):
    return c in stats and stats[c].get("gain_ok", True)


def coefficients(a, i, c):
    """Emit every assigned pair, including the reason if its coefficient is unavailable."""
    from . import downhole
    item = a.items[i]
    internal = selected_internals(a, i)
    if i in a.references or item.get("role", "sample") != "sample" or c in internal:
        return
    sample = a.stats(i)
    for j in assigned(a, i, c):
        known, ref = a.references[j], a.stats(j)
        for ic in internal:
            concentration = internal_value(a, i, ic)
            value = None
            if (item["kind"] != a.items[j]["kind"] and
                    any(a.settings.get("drift", {}).get(k) for k in ("spot", "profile"))):
                reason = "При коррекции чувствительности нужны измерения одного типа."
            elif c not in ref or ic not in ref or ic not in sample:
                reason = "Отсутствует канал аналита или ВС."
            elif not all(valid_channel(rows, key) for rows in (sample, ref) for key in (c, ic)):
                reason = "Недоступна поправка чувствительности."
            elif not concentration:
                reason = "Укажите концентрацию ВС в образце."
            elif not known.get(c) or not known.get(ic):
                reason = "Укажите концентрации аналита и ВС в эталоне."
            elif downhole.applies(a, i):
                model, reason = downhole.select(a, i, j, c, ic)
                if model:
                    (ratio, _), _ = downhole.reduce(a, j, c, ic, model)
                    if ratio is None or ratio <= 0:
                        reason = "Downhole: в эталоне нет положительного скорректированного отношения."
                    else:
                        value = longerich.factor(concentration, known[c], known[ic], ratio)
                        reason = "" if value is not None else "Коэффициент вне численного диапазона."
            elif a.reduction != reduction.DEFAULT:
                ratio, n = a.reduced_pair(j, c, ic)
                if n < 2:
                    reason = "В эталоне меньше двух общих отсчётов с чистым сигналом ВС > 0."
                elif ratio is None or ratio <= 0:
                    reason = "Отношение к ВС в эталоне должно быть конечным и положительным."
                else:
                    value = longerich.factor(concentration, known[c], known[ic], ratio)
                    reason = "" if value is not None else "Коэффициент вне численного диапазона."
            else:
                x, y = a.paired_rates(j, c, ic)
                if x is None:
                    reason = "В эталоне меньше двух общих отсчётов аналита и ВС."
                elif x <= 0 or y <= 0:
                    reason = "Чистый сигнал аналита или ВС в эталоне ≤ 0."
                else:
                    value = longerich.factor(concentration, known[c], known[ic], x, y)
                    reason = "" if value is not None else "Коэффициент вне численного диапазона."
            yield j, ic, value, reason


def factors(a, i, c):
    """Do not reject positive profile bins based on the integrated sample mean."""
    return [dict(reference=j, internal=ic, factor=value)
            for j, ic, value, _ in coefficients(a, i, c) if value is not None]


def pair_value(pair, analyte, internal):
    return longerich.concentration(analyte, internal, pair["factor"])


def estimate(pair, ratio):
    return longerich.from_ratio(ratio, pair["factor"])


def median_valid(values):
    estimates = [v for v in values if v is not None]
    return median(estimates) if estimates else None


def combine(pairs, values, analyte):
    return median_valid(pair_value(p, analyte, values[p["internal"]]) for p in pairs)
