"""Project-independent method rules resolved against one series. No UI dependencies."""
import re

from . import calibration as cal
from .series import require

GROUPS = {"sample.spot": "Образцы · точки", "reference.spot": "Эталоны · точки",
          "sample.profile": "Образцы · профили", "reference.profile": "Эталоны · профили"}
OPTIONS = {"windows", "materials", "limits", "reduction", "required_analytes"}


def group(a, i):
    role = "reference" if i in a.references else a.items[i].get("role", "sample")
    return role + "." + a.items[i]["kind"]


def bounds(a, i, item):
    times = a.trace(i)["time"]
    return {zone: [times[j] for j in item[zone]] for zone in ("bg", "signal")}


def validate(doc):
    from .reduction import MODES
    from .limits import validate as validate_limits
    from .integration import validate_windows
    require(type(doc.get("reduction", "")) is str and doc.get("reduction", "ratio_means") in MODES,
            "Неизвестный способ нормализации.")
    if "limits" in doc:
        validate_limits(doc["limits"])
    required = doc.get("required_analytes", [])
    require(type(required) is list and all(type(c) is str and re.fullmatch(r"[A-Z][a-z]?[0-9]{0,3}", c)
                                          for c in required) and len(set(required)) == len(required),
            "Проверьте названия и повторы в списке требуемых аналитов.")
    windows = doc.get("windows", {})
    require(type(windows) is dict and windows.keys() <= GROUPS.keys(), "Проверьте группы интервалов.")
    for spec in windows.values():
        validate_windows(spec)
        require(all(type(v) is list for v in spec.values()), "Проверьте группы интервалов.")
    links = doc.get("materials", {})
    require(type(links) is dict and len(links) <= 512 and all(
        type(c) is str and re.fullmatch(r"[A-Z][a-z]?[0-9]{0,3}", c) and type(m) is str
        and 1 <= len(m) <= 160 and m.isprintable() and m.strip() == m and "<" not in m
        for c, m in links.items()), "Проверьте материалы для каналов.")


def _windows(a, items, chosen, rules):
    from .integration import plan
    for key, spec in rules.items():
        seen = set()
        for row in plan(a, spec, *key.split(".")):
            i = row["index"]
            if i not in chosen:
                continue
            item = items[i]
            prefix = f'№{i+1} · {item["name"]} · '
            require(not row["error"], prefix + row["error"])
            require(item["trace"] not in seen,
                    prefix + "Для нескольких участков одной записи задайте границы отдельно.")
            seen.add(item["trace"])
            if any(row[k] != item[k] for k in ("bg", "signal")):
                from .series import set_intervals
                set_intervals(item, row["bg"], row["signal"], auto=True)
                if item.get("masks"):
                    from .masks import validate_masks
                    try:
                        validate_masks(item, a.trace(i)["channels"])
                    except ValueError as exc:
                        raise ValueError(prefix + str(exc)) from exc


def _materials(a, items, chosen, rules):
    for i in chosen:
        item = items[i]
        if i in a.references or item.get("role", "sample") != "sample":
            continue
        for c, material in rules.items():
            if c not in a.trace(i)["channels"] or c in cal.selected_internals(a, i):
                continue
            assigned = cal.assigned(a, i)
            valid = [j for j in assigned if a.materials.get(j) == material
                     and c in a.references[j] and c in a.trace(j)["channels"]]
            require(valid, f'№{i+1} · {item["name"]} · {c} · ' +
                    "Нет назначенного эталона с этим каналом и составом" + " · " + material)
            item.setdefault("reference_ids", assigned)
            item.setdefault("element_references", {})[c] = valid


def configure(a, settings, doc, chosen, selection):
    for key, default in (("reduction", "ratio_means"), ("limits", {}), ("required_analytes", [])):
        if key in doc and doc[key] != a.settings.get(key, default):
            require(not selection, "Список аналитов общий для всей серии. Выберите все измерения."
                    if key == "required_analytes" else
                    "Нормализация и пределы общие для всей серии. Выберите все измерения.")
            if doc[key] == default:
                settings.pop(key, None)
            else:
                settings[key] = doc[key]
    _windows(a, settings["items"], set(chosen), doc.get("windows", {}))
    if doc.get("materials"):
        _materials(a, settings["items"], chosen, doc["materials"])


def comparison(a):
    """Compare final concentrations for identical data, assignments and masks."""
    from .analysis import Analysis
    from .reduction import MODES
    calculations = {key: a if key == a.reduction else Analysis(a.raw, dict(a.settings, reduction=key))
                    for key in MODES}
    yield ["№", "Измерение", "Канал", "Применено", *(v + ", ppm" for v in MODES.values()),
           "Размах, ppm", "Статус"]
    for i, item in enumerate(a.items):
        if i in a.references or item.get("role", "sample") != "sample" or not item.get("included", True):
            continue
        rows = [calc.results(i) for calc in calculations.values()]
        for c in a.trace(i)["channels"]:
            if c in cal.selected_internals(a, i):
                continue
            values = [r[c]["ppm"] for r in rows]
            complete = None not in values
            note = " · ".join(dict.fromkeys(r[c]["status"] for r in rows if r[c].get("status")))
            yield [i+1, item["name"], c, MODES[a.reduction], *values,
                   max(values)-min(values) if complete else None, note or ("" if complete else "Нет расчёта")]
