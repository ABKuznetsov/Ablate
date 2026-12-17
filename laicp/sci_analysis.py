"""Build minimum-scope scientific requests and stage reviewable results without Qt."""
from copy import deepcopy
from dataclasses import dataclass
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED

from . import calibration, masks, sci_contracts as contracts, sci_package as pkg, sci_runtime
from .series import require, validate


def _records(a, scope, keys):
    indices = [i for i, s in enumerate(a.items) if s.get("included", True) and s.get("role") != "blank"
               and (scope != "standards" or i in a.references)]
    order = {index: j for j, index in enumerate(indices)}
    records = []
    for i in indices:
        item = a.items[i]
        # A held-out reference keeps its role but is not a calibration node.
        role = "reference" if i in a.references else item.get("role", "sample")
        row = dict(role=role, kind=item["kind"], trace=item["trace"],
                   time_s=a.drift.centres[i][1] if a.drift.clock else None)
        internal = calibration.selected_internals(a, i)
        stats = a.results(i) if scope in ("uncertainty", "results") else a.stats(i)
        for field in contracts.FIELDS[scope]:
            if field == "known":
                row[field] = {c: calibration.internal_value(a, i, c)
                              if i in a.references or (role == "sample" and c in internal) else None for c in keys}
            else:
                key = "n" if field == "count" else field
                row[field] = {c: stats.get(c, {}).get(key) for c in keys}
                if field == "ppm" and role == "sample":
                    # The assigned internal concentration is an input, not an analyte result.
                    for c in internal:
                        if c in row[field]:
                            row[field][c] = None
                if scope == "standards":
                    for c in keys:
                        if row[field][c] is not None:
                            row[field][c] /= stats[c].get("gain", 1.)
        if scope == "calibration":
            row.update(references={c: [order[j] for j in calibration.assigned(a, i, c) if j in order]
                                   if role == "sample" else [] for c in keys},
                       internals=[c for c in internal if c in keys])
        records.append(row)
    return dict(records=records, channels=keys), indices


def prepare(a, index, method, keys):
    """No sample or file names, project IDs, paths, hidden columns or calibration library."""
    require(type(method) is str and method in contracts.CONTRACTS and type(index) is int and
            0 <= index < len(a.items), "Выберите метод и измерение.")
    scope = contracts.CONTRACTS[method][1]
    item, trace = a.items[index], a.trace(index)
    available = ({c for t in a.raw["traces"] for c in t["channels"]} if scope in contracts.BATCH
                 else set(trace["channels"]))
    require(type(keys) is list and 1 <= len(keys) <= 256 and all(type(k) is str and k in available for k in keys)
            and len(set(keys)) == len(keys), "Выберите каналы для расчёта.")
    ids = [index]
    if scope == "masses":
        data = {"channels": keys}
    elif scope in contracts.BATCH:
        data, ids = _records(a, scope, keys)
    else:
        require(item.get("role") != "blank", "Для анализа выберите образец или эталон.")
        require(not item.get("unmarked"), "Сначала задайте фон и сигнал.")
        if scope == "channels":
            data = dict(time_s=trace["time"], signal=item["signal"], background=item["bg"],
                        channels={k: masks.with_gaps(item, k, trace["channels"][k]) for k in keys})
        elif scope == "signals":
            lo, hi = item["signal"]
            data = dict(time_s=trace["time"][lo:hi+1], channels={k: a.signal(index, k) for k in keys})
        else:
            require(item["kind"] == "profile" and item["speed"], "Задайте скорость сканирования профиля.")
            profile = a.profile(index, 0)
            require(any(v is not None for c in keys for v in profile["ppm"].get(c, ())),
                    "Для профиля нужны расчётные концентрации.")
            data = dict(distance_um=profile["distance"], channels={k: profile["ppm"][k] for k in keys})
    contracts.validate_input(method, data)
    return dict(data=data, indices=ids)


def _rows(method, data, ids, result, unit):
    _, scope, shape = contracts.CONTRACTS[method]
    if shape == "findings":
        yield ["Канал", "Тип помехи", "Возможный ион", "Канал-монитор", "Среди выбранных"]
        for risk in result:
            monitor = risk["monitor"]
            yield [risk["channel"], contracts.KINDS[risk["kind"]], risk["species"], monitor or "—",
                   ("Да" if monitor in data["channels"] else "Нет") if monitor else "—"]
    elif shape == "intervals":
        yield ["Интервал", "Начало, с", "Конец, с", "Отсчётов"]
        for key, title in (("background", "Фон"), ("signal", "Сигнал")):
            start, end = result[key]
            yield [title, data["time_s"][start], data["time_s"][end], end-start+1]
    elif shape == "scalars":
        yield ["Канал", unit]
        for c in sorted(result):
            yield [c, result[c]]
    else:
        batch = scope in contracts.BATCH
        header = "№" if batch else "Расстояние, мкм" if scope == "profile" else "Время, с"
        axis = [i+1 for i in ids] if batch else data[contracts.AXIS[scope]]
        if shape == "scores":
            yield [header, unit]
            for x, v in zip(axis, result, strict=True):
                yield [x, v]
        else:
            keys = sorted(result)
            yield [header, *(f"{k}, {unit}" for k in keys)]
            for j, x in enumerate(axis):
                yield [x, *(result[k][j] for k in keys)]


@dataclass
class Proposal:
    original: object
    index: int
    name: str
    method: str
    meta: dict
    result: object
    rows: list
    checkpoint: bytes


def preview(manager, a, index, name, method, channels, *, menu=False):
    """One local invocation for the complete, explicitly requested set of channels."""
    require(method in contracts.CONTRACTS and name in manager.host.scientific, "Неизвестный научный метод.")
    obj = manager.host.scientific[name]
    require(obj.manifest["method"] == method and not obj.url, "Проверьте контракт научного метода.")
    extra = ("ui.menu",) if menu else ()
    sci_runtime.authorize(manager, name, *extra)
    raw, _ = a.fork(a.settings).batch("plugin_input", index, None, 0, method=method, channels=list(channels))
    prepared = pkg.decode(raw)
    data = prepared["data"]
    params = manager.host.store.parameters(obj)
    sci_runtime.authorize(manager, name, *extra)
    result, meta, checkpoint = sci_runtime.execute(manager, name, method, data, params)
    sci_runtime.authorize(manager, name, *extra)
    meta.update(id=name, version=obj.version, sha256=obj.sha256, method=method,
                channels=list(channels), indices=prepared["indices"], units=obj.manifest["passport"]["units"])
    rows = list(_rows(method, data, prepared["indices"], result, meta["units"]))
    manager.center.record(name, f"Выполнено · {method} · {len(rows)-1}")
    return Proposal(a, index, name, method, meta, result, rows, checkpoint)


def authorize(manager, proposal, a, *rights):
    require(a is proposal.original, "Проект изменился. Обновите предпросмотр.")
    sci_runtime.authorize(manager, proposal.name, *rights)
    obj = manager.host.scientific[proposal.name]
    require(obj.sha256 == proposal.meta["sha256"]
            and manager.host.store.parameters(obj) == proposal.meta["parameters"],
            "Плагин или его параметры изменились. Повторите расчёт.")


def apply_intervals(manager, proposal, session):
    require(proposal.method == "intervals", "Этот метод предназначен для просмотра.")
    authorize(manager, proposal, session.analysis, "ui.menu", "project.apply")
    a = session.analysis
    settings = deepcopy(a.settings)
    item = settings["items"][proposal.index]
    bounds = proposal.result
    from .series import set_intervals
    set_intervals(item, bounds["background"], bounds["signal"], auto=True)
    item["interval_method"] = {key: proposal.meta[key] for key in
                               ("id", "version", "sha256", "input_sha256", "algorithm_version", "parameters")}
    item["interval_method"].update(bg=item["bg"].copy(), signal=item["signal"].copy())
    validate(a.raw, settings)
    session.edit(settings)


def archive(manager, proposal, a, label):
    """The operation checkpoint includes only the disclosed input, never a project copy."""
    from .export import csv_bytes
    authorize(manager, proposal, a, "export.csv")
    out = BytesIO()
    with ZipFile(out, "w", ZIP_DEFLATED) as z:
        z.writestr("values.csv", csv_bytes(proposal.rows))
        z.writestr("analysis.json", pkg.encode(dict(meta=proposal.meta, result=proposal.result,
                                                   label=label, demo=bool(a.raw.get("demo")))))
        z.writestr("checkpoint.json", proposal.checkpoint)
    return out.getvalue()
