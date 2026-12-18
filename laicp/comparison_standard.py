"""Characterise selected repeats once, retaining the adopted composition as a user record."""
from copy import deepcopy
import json
from statistics import median

from . import calibration
from .notation import isotope
from .series import require
from .standards import validate_record


def preview(analysis, settings, indices):
    """Run on an isolated draft. No changes to the project or the library."""
    ids = list(dict.fromkeys(indices))
    require(ids, "Выделите образец сравнения.")
    data, _ = analysis.fork(settings).batch("comparison_standard", ids[0], None, 0, selected=ids)
    return json.loads(data)


def calculate(a, ids):
    """Reuse the normal reduction path with only independent primary references."""
    from .analysis import Analysis
    from .standards_workflow import _remove

    require(ids and len(ids) == len(set(ids)) and all(type(i) is int and 0 <= i < len(a.items)
            and a.items[i].get("comparison") for i in ids), "Выделите образец сравнения.")
    require(all(i in a.references and not a.items[i].get("unmarked") and a.items[i].get("included", True)
                for i in ids), "Сначала задайте фон и сигнал у образцов сравнения.")
    kinds = {a.items[i]["kind"] for i in ids}
    names = {a.materials[i].strip().casefold() for i in ids}
    require(len(kinds) == 1 and len(names) == 1, "Выделите повторы одного материала и одного типа измерения.")
    traces = {a.items[i]["trace"] for i in ids}
    primary = [j for j in a.references if not a.items[j].get("comparison")
               and a.items[j]["kind"] in kinds and a.items[j].get("included", True)
               and a.items[j]["trace"] not in traces and not a.items[j].get("unmarked")
               and not (a.materials[j] and a.materials[j].strip().casefold() in names)]
    require(primary, "Нужен независимый внешний стандарт того же типа.")
    require(a.internals, "Выберите канал на вкладке «Внутренние стандарты».")
    given = {}
    for i in ids:
        for c, value in a.references[i].items():
            require(given.setdefault(c, value) == value, "У повторов разные заданные концентрации.")
    require(all(any(c in given and c in a.trace(i)["channels"] for c in a.internals) for i in ids),
            "Введите известное содержание ВС в таблице состава образца сравнения.")
    options = deepcopy(a.settings)
    _remove(options["cal"], set(a.references).difference(primary))
    options["cal"].pop("comparison_only", None)
    for i in ids:
        item = options["items"][i]
        for field in ("internal_ids", "element_references", "comparison"):
            item.pop(field, None)
        item.update(role="sample", reference_ids=primary, internal_ppm=given.get(a.internal),
                    internal_values={c: given[c] for c in a.internals[1:] if c in given})
    stage = Analysis(a.raw, options)
    results = {i: stage.results(i) for i in ids}
    channels = dict.fromkeys(c for i in ids for c in a.trace(i)["channels"])
    values = dict(given)
    rows = []
    for c in channels:
        samples, used = [], set()
        if c not in given and c not in a.internals:
            for i, result in results.items():
                row = result.get(c, {})
                v = row.get("ppm")
                if v is None or not 0 < v <= 1e6:
                    continue
                samples.append(v)
                if "pairs" in row:
                    used.update(p["reference"] for p in row["pairs"] if p["ppm"] is not None)
                else:
                    used.update(primary)
            if samples:
                values[c] = median(samples)
        rows.append(dict(channel=c, given=c in given, ppm=values.get(c), count=len(samples), refs=sorted(used)))
    require(any(r["count"] for r in rows),
            "Нет новых концентраций. Проверьте состав эталона, ВС и чистые сигналы.")
    base = a.materials[ids[0]] or a.items[ids[0]]["name"]
    # A distinct name prevents the project from merging this composition with the source.
    name = f"{base[:132]} · ОС №{ids[0]+1}"
    ref_ids = sorted({j for r in rows for j in r["refs"]})
    def titles(indices):
        return ", ".join(f"№{j+1} {a.materials[j] or a.items[j]['name']}" for j in indices)
    source = "Ablate · Longerich (1996) · " + titles(ref_ids)
    notes = ["ОС · " + titles(ids), "ВС · " + ", ".join(
        f"{isotope(c)} {given[c]} ppm" for c in a.internals if c in given), stage.reduction]
    for r in rows:
        if r["count"]:
            notes.append(f"{isotope(r['channel'])} · n={r['count']} · " +
                         ", ".join(f"№{j+1}" for j in r["refs"]))
    return dict(name=name, rows=rows, values=values, source=source[:4096], notes="\n".join(notes)[:32767])


def adopt(report, name, existing, save=False):
    """Freeze a lab value under a distinct name. Never change a source certificate."""
    name = name.strip()
    require(bool(name) and name.casefold() not in {n.casefold() for n in existing},
            "Укажите новое название для рассчитанного состава.")
    doc = validate_record(dict(name=name, category="user", source=report["source"], notes=report["notes"],
                               values=report["values"]))
    if save:
        from .standard_library import StandardLibrary
        doc = StandardLibrary().add_imports([doc])[0].record
    return doc
