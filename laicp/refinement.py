"""Read-only proposals on the native time grid. A single explicit edit adopts a subset."""
from dataclasses import dataclass
from math import isfinite, ulp
import operator
from statistics import median

from .analysis import Analysis, active_stages
from .masks import has_mask, valid_indices, validate_masks
from .series import require
from .stability import _events, _rolling, _spikes


OPERATORS = {">": operator.gt, "≥": operator.ge, "<": operator.lt, "≤": operator.le}


@dataclass(frozen=True)
class Preview:
    original: object
    rows: list


def _plan(a, indices, propose):
    rows = []
    items = a.items.copy()
    for i in dict.fromkeys(indices):
        require(type(i) is int and 0 <= i < len(items), "Проверьте выбор измерений.")
        item = a.items[i]
        try:
            require(item.get("included", True), "Исключено из анализа")
            require(item.get("role") != "blank", "Холостая проба")
            change, ranges, note = propose(i)
            items[i] = dict(item, **change)
            validate_masks(items[i], a.trace(i)["channels"])
            rows.append(dict(index=i, change=change, ranges=ranges, note=note))
        except ValueError as exc:
            items[i] = item
            rows.append(dict(index=i, change=None, ranges=[], note=str(exc)))
    require(rows, "Выберите измерения.")
    analysis = Analysis(a.raw, dict(a.settings, items=items))
    for row in rows:
        i = row["index"]
        if row["change"] and items[i].get("periods"):
            try:
                analysis.profile(i, items[i]["periods"])
            except ValueError as exc:
                row.update(change=None, note=str(exc))
    return Preview(a, rows)


def apply(session, preview, selected):
    require(session.analysis is preview.original, "Серия изменилась. Заново откройте предпросмотр.")
    changes = {r["index"]: r["change"] for r in preview.rows if r["change"]}
    selected = set(selected)
    require(selected and selected <= changes.keys(), "Отметьте допустимые предложения.")
    settings = session.history.settings
    for i in selected:
        settings["items"][i].update(changes[i])
    session.edit(settings)


def _runs(flags, offset=0, breaks=None):
    start = None
    for j, keep in enumerate(flags):
        if start is not None and (not keep or (breaks and breaks[j] != breaks[j-1])):
            yield start + offset, j - 1 + offset
            start = None
        if keep and start is None:
            start = j
    if start is not None:
        yield start + offset, j + offset


def _windows(times, lo, hi, duration):
    """Shortest interval at each start with at least seven samples and the required span."""
    end = lo
    for start in range(lo, hi - 5):
        end = max(end, start + 6)
        limit = times[start] + duration
        while end <= hi and times[end] + 2 * ulp(limit) < limit:
            end += 1
        if end > hi:
            return
        yield start, end


def refine(a, indices, channel, duration, mode="stable", *, denominator="", threshold=0, op="≥"):
    require(mode in ("stable", "threshold", "ratio", "events"), "Выберите критерий.")
    require(type(duration) in (float, int) and isfinite(duration) and duration > 0,
            "Укажите положительную длительность в секундах.")
    if mode == "ratio":
        require(denominator and denominator != channel, "Выберите два разных канала для отношения.")
    if mode == "threshold":
        require(op in OPERATORS and type(threshold) in (float, int) and isfinite(threshold),
                "Проверьте порог в CPS.")
    analysis = Analysis(a.raw, a.settings)

    def propose(i):
        item, trace = a.items[i], a.trace(i)
        channels = trace["channels"]
        require(channel in channels and (mode != "ratio" or denominator in channels),
                "В измерении нет выбранного канала.")
        require(not any(has_mask(item, c) for c in channels), "В сигнале уже есть исключения.")
        require(not any(active_stages(item, c) for c in channels), "Уже применён плагин. Проверьте окно вручную.")
        lo, hi = item["signal"]
        segment = slice(lo, hi + 1)
        times = trace["time"][segment]
        steps = [b - a for a, b in zip(times, times[1:])]
        limit = 3 * median(steps)
        breaks = [0]
        for step in steps:
            breaks.append(breaks[-1] + int(step > limit))
        values = channels[channel][segment]
        note = ""
        if mode == "threshold":
            valid = [OPERATORS[op](v, threshold) for v in values]
        else:
            stats = analysis.local_stats(i)
            values = [v - (stats[channel]["bg"] or 0.) for v in values]
            valid = [True] * len(times)
            if mode == "ratio":
                for j, v in enumerate(channels[denominator][segment]):
                    divisor = v - (stats[denominator]["bg"] or 0.)
                    if divisor <= 0 or not isfinite(values[j] / divisor):
                        valid[j] = False
                    else:
                        values[j] /= divisor
            if mode == "events":
                hits = {}
                for c, series in channels.items():
                    net = [v - (stats[c]["bg"] or 0.) for v in series[segment]]
                    for j in _spikes(net, breaks, stats[c]["bg_sd"]):
                        hits.setdefault(j, []).append(c)
                events = list(_events(hits, times, 0, None, {channel}))
                require(events, "Совпадающих коротких всплесков не найдено.")
                for event in events:
                    start, end = event["signal"]
                    valid[start:end+1] = [False] * (end-start+1)
                note = "Совпадающие всплески, с · " + ", ".join(f"{e['start']:.6g}" for e in events)
        best, rank = None, None
        for left, right in _runs(valid, breaks=breaks):
            span = times[right] - times[left]
            if right == left or span + 2 * ulp(times[right]) < duration:
                continue
            if mode in ("threshold", "events"):
                if rank is None or span > rank:
                    best, rank = (left, right), span
            else:
                windows = list(_windows(times, left, right, duration))
                for bounds, metrics in zip(windows, _rolling(times, values, windows)):
                    if metrics is not None and (rank is None or metrics[-1] < rank):
                        best, rank = bounds, metrics[-1]
                        note = f"RSD {metrics[1]:.3g} % · Δ {metrics[3]:.3g} %"
        require(best is not None, "Нет подходящего участка заданной длительности.")
        signal = [lo + j for j in best]
        require(signal != item["signal"], "Текущее окно уже подходит.")
        return {"signal": signal}, [signal], note

    return _plan(a, indices, propose)


def filter_masks(a, indices, conditions, *, logic="and", channels=None):
    """Combine threshold predicates on raw CPS. An empty target list denotes all channels."""
    require(logic in ("and", "or") and len(conditions) >= 2, "Задайте не менее двух условий.")
    tests = []
    for key, op, value in conditions:
        require(op in OPERATORS and type(value) in (float, int) and isfinite(value), "Проверьте порог в CPS.")
        tests.append((key, OPERATORS[op], value))
    join = all if logic == "and" else any
    note = (" И " if logic == "and" else " ИЛИ ").join(f"{c} {op} {v} CPS" for c, op, v in conditions)
    targets = list(dict.fromkeys(channels or []))

    def propose(i):
        item = a.items[i]
        data = a.trace(i)["channels"]
        require(all(c in data for c, _, _ in tests), "В измерении нет выбранного канала.")
        chosen = [c for c in targets if c in data]
        require(not targets or chosen, "В измерении нет каналов для исключения.")
        lo, hi = item["signal"]
        eligible = None
        if item.get("masks"):
            eligible = {j for c in (chosen or data) for j in valid_indices(item, c)}
        flags = ((eligible is None or j in eligible) and join(op(data[c][j], v) for c, op, v in tests)
                 for j in range(lo, hi + 1))
        ranges = list(_runs(flags, lo))
        require(ranges, "Новых совпадений нет.")
        masks = item.get("masks", []) + [
            dict(start=start, end=end, channels=chosen, note=note) for start, end in ranges]
        return {"masks": masks}, ranges, ", ".join(chosen) or "Все каналы"

    return _plan(a, indices, propose)
