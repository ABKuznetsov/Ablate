"""Evaluate the selected processing steps on a copy of one channel in one revision."""
from copy import deepcopy

from .analysis import active_stages, processed_window, raw_stats, window
from .series import validate


def defaults(manager):
    return {method: value for method in manager.schema["methods"]
            if (value := manager.center.selected(method))}


def authorize(manager, result, *extra):
    """Check again when returning from a worker, exporting and committing."""
    for method, stage in result["stages"].items():
        name = stage["id"]
        manager.require(name, *manager.schema["methods"][method]["requires"], *extra)
        if "provenance" in stage:
            from .sci_runtime import authorize as authorize_method
            authorize_method(manager, name, *extra)
        if manager.host.verify(name).sha256 != stage["sha256"]:
            raise ValueError("Изменился пакет плагина. Повторите расчёт.")


def reduce_channel(manager, trace, item, channel, methods, keep=(), *, consent=None):
    """Replace the requested stages in one draft. Only explicitly retained stages survive."""
    from .masks import check_filter, has_mask
    if item.get("unmarked"):
        raise ValueError("Сначала задайте фон и сигнал.")
    if item.get("role") == "blank" or channel not in trace["channels"]:
        raise ValueError("Выберите канал образца или эталона.")
    stages = {k: v for k, v in active_stages(item, channel).items() if k in keep}
    check_filter(item, channel, stages.keys() | methods.keys())
    if methods and manager is None:
        raise ValueError("Для запуска плагина нужен центр плагинов.")
    if methods and methods.keys() - manager.schema["methods"].keys():
        raise ValueError("Неизвестный этап расчёта.")
    for method, provider in methods.items():
        manager.require(provider, *manager.schema["methods"][method]["requires"])
    packages = getattr(getattr(manager, "host", None), "scientific", {})
    background = packages.get(methods.get("background"))
    if background and background.manifest["scope"] == "trace" and has_mask(item, channel):
        raise ValueError("Модель фона по всей записи не учитывает маску сигнала. "
                         "Выберите плагин, который использует только интервал фона.")
    for method, provider in methods.items():
        if provider in packages:
            from .sci_runtime import authorize as authorize_method
            authorize_method(manager, provider)
            if packages[provider].url and consent is None:
                raise ValueError("Для удалённого метода требуется разовое согласие в предпросмотре канала.")
    raw = trace["channels"][channel]
    item.get("extensions", {}).pop(channel, None)
    if not item.get("extensions"):
        item.pop("extensions", None)
    records = {}
    if "despike" in methods:
        name = methods["despike"]
        if name in packages:
            from .sci_runtime import stage
            result = stage(manager, name, "despike", dict(time_s=trace["time"], cps=raw), item["signal"], consent)
        else:
            result = manager.invoke(name, "despike", raw.copy())
        stages["despike"], records["despike"] = result
    if "background" in methods:
        name = methods["background"]
        full = name in packages and packages[name].manifest["scope"] == "trace"
        bounds = [0, len(raw)-1] if full else item["bg"]
        if "despike" in stages:
            sample = stages["despike"]["values"][window(bounds)]
        else:
            local = raw_stats({"channels": {channel: raw}, "time": trace["time"]}, item)[channel]
            if full:
                from .analysis import _processed
                sample = _processed(raw, bounds, local["replaced_indices"])
            else:
                sample = processed_window(raw, item, channel, "bg", local["replaced_indices"])
        if name in packages:
            from .sci_runtime import stage
            inputs = dict(time_s=trace["time"][window(bounds)], cps=sample,
                          background=item["bg"] if full else [0, len(sample)-1])
            result = stage(manager, name, "background", inputs, item["signal"], consent)
        else:
            result = manager.invoke(name, "background", sample)
        stages["background"], records["background"] = result
    if stages:
        item.setdefault("extensions", {})[channel] = dict(bg=item["bg"].copy(),
                                                        signal=item["signal"].copy(), stages=stages)
    return stages, records


def preview(manager, original, index, channel, methods, *, consent=None):
    """Start from the raw signal, never from a previous plugin's stored output."""
    settings = deepcopy(original.settings)
    item = settings["items"][index]
    trace = original.trace(index)
    stages, records = reduce_channel(manager, trace, item, channel, methods, consent=consent)
    raw = trace["channels"][channel]
    validate(original.raw, settings)
    current = original.fork(original.settings)
    proposed = original.fork(settings)
    before = current.full_signal(index)["background_net"][channel]
    signal = proposed.full_signal(index)
    after = signal["background_net"][channel]
    filtered = signal["filtered"][channel]
    rows = [(t, x, a, b, y-b if y is not None and b is not None else None)
            for t, x, a, b, y in zip(trace["time"], raw, before, after, filtered, strict=True)]
    result = dict(stages=stages, checkpoints=records, rows=rows, original=original,
                  index=index, channel=channel, signal=item["signal"], proposal=proposed,
                  stats=[a.results(index)[channel] for a in (current, proposed)])
    authorize(manager, result)
    return result


def apply(manager, session, result):
    if session.analysis is not result["original"]:
        raise ValueError("Проект изменился. Повторите расчёт на текущей версии.")
    authorize(manager, result, "project.apply")
    proposal = result["proposal"]
    if session.analysis.settings != proposal.settings:
        session.edit(proposal.settings)
        session.adopt_revision(proposal)
