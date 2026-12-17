"""Inclusive exclusions in native coordinates, clipped to each signal window."""


def _ranges(item, channel):
    if item.get("role") == "blank":
        return
    lo, hi = item["signal"]
    for m in item.get("masks", ()):
        if not m["channels"] or channel in m["channels"]:
            start, end = max(lo, m["start"]), min(hi, m["end"])
            if start <= end:
                yield start, end


def has_mask(item, channel):
    return next(_ranges(item, channel), None) is not None


def masked(item, channel, index):
    return any(lo <= index <= hi for lo, hi in _ranges(item, channel))


def valid_runs(item, channel):
    """Partition the retained signal so native filters never bridge a gap."""
    at, last = item["signal"]
    for lo, hi in sorted(_ranges(item, channel)):
        if at < lo:
            yield at, lo - 1
        at = max(at, hi + 1)
    if at <= last:
        yield at, last


def valid_indices(item, channel):
    return [i for lo, hi in valid_runs(item, channel) for i in range(lo, hi + 1)]


def with_gaps(item, channel, values, start=0):
    """Never modify a raw trace or a saved plugin result."""
    if not item.get("masks"):
        return values
    out = values.copy()
    for lo, hi in _ranges(item, channel):
        out[lo - start:hi - start + 1] = [None] * (hi - lo + 1)
    return out


def check_filter(item, channel, stages):
    """Whole-trace filters may propagate excluded readings into retained neighbours."""
    if "despike" in stages and has_mask(item, channel):
        raise ValueError(f"{channel} · Фильтр плагина не учитывает маску сигнала. "
                         "Отключите фильтр плагина или выберите встроенный фильтр Хампеля.")


def validate_masks(item, channels):
    masks = item.get("masks", [])
    if type(masks) is not list:
        raise ValueError("Ожидается список исключений сигнала.")
    if not masks:
        return
    if item.get("role") == "blank":
        raise ValueError("У холостой пробы нет сигнала для исключения.")
    n = len(next(iter(channels.values())))
    for m in masks:
        if (type(m) is not dict or m.keys() != {"start", "end", "channels", "note"}
                or type(m["start"]) is not int or type(m["end"]) is not int
                or not 0 <= m["start"] <= m["end"] < n or type(m["note"]) is not str):
            raise ValueError("Проверьте границы и описание исключения сигнала.")
        keys = m["channels"]
        if (type(keys) is not list or any(type(c) is not str or c not in channels for c in keys)
                or len(set(keys)) != len(keys)):
            raise ValueError("Проверьте список каналов маски сигнала.")
    for c in channels:
        if not has_mask(item, c):
            continue
        if sum(hi - lo + 1 for lo, hi in valid_runs(item, c)) < 2:
            raise ValueError(f"{c} · Оставьте минимум два отсчёта сигнала после исключений.")
        snapshot = item.get("extensions", {}).get(c)
        if snapshot and snapshot["bg"] == item["bg"] and snapshot["signal"] == item["signal"]:
            check_filter(item, c, snapshot["stages"])
