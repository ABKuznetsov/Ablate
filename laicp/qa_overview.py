"""Session control charts from existing reductions. No inferred acceptance criteria."""
from collections import defaultdict
from statistics import fmean, stdev

from . import calibration
from .drift import material
from .quality import quality_report


METRICS = {
    "observed": "Измеренный фон, CPS",
    "applied": "Фон под сигналом, CPS",
    "net": "Чистый сигнал, CPS",
    "internal": "Чистый сигнал ВС, CPS",
    "sensitivity": "Чувствительность до коррекции, CPS/ppm",
    "recovery": "Извлечение (Recovery), %",
}
ROLES = {"blank": "Холостые пробы", "reference": "Эталоны", "sample": "Образцы", "qc": "Контроль"}
KINDS = {"spot": "Точки", "profile": "Профили"}


def _summarize(points):
    # A second integration of the same acquisition must not double its weight.
    traces = defaultdict(list)
    for p in points:
        if p["value"] is not None:
            traces[p["trace"]].append(p["value"])
    values = [fmean(v) for v in traces.values()]
    mean = fmean(values) if values else None
    sd = stdev(values) if len(values) > 1 else None
    return dict(n=len(values), mean=mean, sd=sd,
                rsd=100*sd/mean if sd is not None and mean > 0 else None)


def overview(a, indices=None, record=None):
    """Produce portable per-group data, with optional explicitly selected holdouts."""
    groups = defaultdict(list)
    clock = a.drift.clock

    def add(i, channel, role, name, metric, value, status="", internal=""):
        item = a.items[i]
        key = metric, channel, role, item["kind"], name, internal
        if clock:
            x = a.drift.centres[i][0] if metric == "observed" else a.drift._centre(i, channel)
        else:
            x = item["trace"] + 1
        groups[key].append(dict(index=i, trace=item["trace"], name=item["name"], x=x,
                                value=value, status=status))

    for i, item in enumerate(a.items):
        if not item.get("included", True):
            continue
        role = "reference" if i in a.references else item.get("role", "sample")
        if role == "blank":
            for c, values in a.trace(i)["channels"].items():
                from .blanks import cut
                add(i, c, role, "", "observed", fmean(values[cut(item, a.trace(i))]))
            continue
        name = material(a, i)
        internals = calibration.selected_internals(a, i)
        for c, r in a.stats(i).items():
            status = r.get("status", "")
            add(i, c, role, name, "observed", r["bg_observed"]["mean"])
            if r["bg"] is not None:
                add(i, c, role, name, "applied", r["bg"], status)
            add(i, c, role, name, "net", r["net"], status)
            if c in internals:
                add(i, c, role, name, "internal", r["net"], status)
            ppm = a.references.get(i, {}).get(c)
            if ppm and ppm > 0:
                # The fitted gain would flatten the same standards used to derive it.
                cps = r["net"] / r.get("gain", 1.)
                add(i, c, role, name, "sensitivity", cps / ppm, status)

    warnings = []
    if indices or record is not None:
        qc = quality_report(a, indices, record)
        warnings = qc["warnings"]
        for r in qc["rows"]:
            i = r["index"]
            if r["is_internal"] or not a.items[i].get("included", True):
                continue
            recovery = 100*r["measured"]/r["known"] if r["bias"] is not None else None
            add(i, r["channel"], "qc", qc["record"]["name"], "recovery", recovery,
                r["status"], r["internal"])

    series = []
    for (metric, channel, role, kind, name, internal), points in groups.items():
        points.sort(key=lambda p: (p["x"], p["index"]))
        series.append(dict(metric=metric, channel=channel, role=role, kind=kind, material=name,
                           internal=internal, points=points, **_summarize(points)))
    return dict(clock=clock, groups=series, warnings=warnings)


def table(a):
    """Descriptive summaries of the saved series, independent of transient UI choices."""
    rows = [["Показатель", "Канал", "Роль", "Тип", "Материал", "Число интервалов",
             "Число записей", "Среднее", "SD", "RSD, %", "Примечание"]]
    for g in overview(a)["groups"]:
        notes = []
        if g["role"] == "sample":
            notes.append("Разброс разных образцов не характеризует повторяемость.")
        if len(g["points"]) > g["n"]:
            notes.append("Для статистики интервалы одной записи усреднены.")
        notes.extend(dict.fromkeys(p["status"] for p in g["points"] if p["status"]))
        rows.append([METRICS[g["metric"]], g["channel"], ROLES[g["role"]], KINDS[g["kind"]],
                     g["material"], len(g["points"]), g["n"], g["mean"], g["sd"], g["rsd"],
                     " ".join(notes)])
    return rows
