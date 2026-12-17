"""Read-only, fixed-duration window proposals and coincident raw-signal spikes.

Scoring channels have positive means and medians over the current signal after
subtraction of the local background. Each candidate must retain a positive mean on *all* of
them. Minimise the median of RSD + absolute fitted change as a percentage of the
mean. Break ties by the worst channel and then the earliest start. The signal is
never despiked, detrended, binned or calibrated for this diagnostic.
"""

from math import isfinite, sqrt, ulp
from statistics import fmean, median
from sys import float_info

from .integration import _nearest
from .series import require


_EMPTY = (0, 0., 0., 0., 0., 0.)


def _merge(left, right):
    """Pool centred time, CPS and cross moments without subtracting large squares."""
    n, t, y, tt, yy, ty = left
    m, u, z, uu, zz, uz = right
    if not m:
        return left
    if not n:
        return right
    dt, dy = u - t, z - y
    w = m / (n + m)
    return (n + m, t + w * dt, y + w * dy, tt + uu + n * w * dt * dt,
            yy + zz + n * w * dy * dy, ty + uz + n * w * dt * dy)


def _rolling(times, values, windows):
    # A block of precomputed suffixes on the left plus a growing prefix on
    # the right. Each sample is added at most twice. A huge departing spike
    # cannot leave a residual variance on an otherwise flat plateau.
    split = -1
    for lo, hi in windows:
        if lo > split:
            split = last = hi
            left = []
            total = right = _EMPTY
            for j in range(hi, lo - 1, -1):
                total = _merge(total, (1, times[j], values[j], 0., 0., 0.))
                left.append(total)
        while last < hi:
            last += 1
            right = _merge(right, (1, times[last], values[last], 0., 0., 0.))
        n, _, mean, tt, yy, ty = _merge(left[split - lo], right)
        if mean <= 0 or tt <= 0:
            yield None
            continue
        rsd = 100 * sqrt(yy / (n - 1)) / mean
        slope = ty / tt
        drift = 100 * slope * (times[hi] - times[lo]) / mean
        score = rsd + abs(drift)
        yield (mean, rsd, slope, drift, score) if isfinite(score) else None


def _windows(times, breaks, duration):
    for lo, start in enumerate(times):
        target = start + duration
        tolerance = min(4 * ulp(max(1, abs(target))), (times[-1] - times[-2]) / 4)
        if target - times[-1] > tolerance:
            break
        hi = _nearest(times, min(target, times[-1]))
        if hi - lo >= 6 and breaks[hi] == breaks[lo]:
            yield lo, hi


def _spikes(values, breaks, noise):
    """Positive excursions above local and whole-signal scatter, background and 25%."""
    changes = [abs(v - u) for i, (u, v) in enumerate(zip(values, values[1:]))
               if breaks[i] == breaks[i + 1]]
    floor = max(3 * noise, 5 * median(changes))
    for j in range(3, len(values) - 3):
        if values[j] <= 0 or breaks[j - 3] != breaks[j + 3]:
            continue
        sample = values[j - 3:j + 4]
        center = median(sample)
        if values[j] - center <= max(floor, .25 * abs(center)):
            continue
        mad = median(abs(y - center) for y in sample)
        if values[j] - center > 6 * 1.4826 * mad:
            yield j


def _events(hits, times, offset, signal, channels):
    """Require one scoring channel to suppress chance hits on sparse backgrounds."""
    hits = {j: cs for j, cs in hits.items() if not channels.isdisjoint(cs)}
    j = 0
    while j < len(times):
        if len(hits.get(j, ())) < 2:
            j += 1
            continue
        lo = j
        common = set(hits[j])
        while len(hits.get(j + 1, ())) >= 2:
            j += 1
            common.intersection_update(hits[j])
        if j - lo < 3 and len(common) >= 2 and not channels.isdisjoint(common):
            bounds = [offset + lo, offset + j]
            overlap = signal is not None and bounds[0] <= signal[1] and bounds[1] >= signal[0]
            yield dict(signal=bounds, start=times[lo], end=times[j], overlap=overlap,
                       channels=[c for c in hits[lo] if c in common])
        j += 1


def stability(a, index, channels, duration) -> dict:
    """Propose an inclusive index pair inside the current signal, never edit it."""
    require(type(index) is int and 0 <= index < len(a.items), "Выберите измерение.")
    require(isinstance(channels, list) and channels and
            all(isinstance(c, str) and c.strip() for c in channels), "Выберите каналы.")
    require(type(duration) in (float, int) and 0 < duration <= float_info.max,
            "Укажите положительную длительность в секундах.")
    item = a.items[index]
    q = dict(index=index, name=item["name"], kind=item["kind"], requested=duration,
             signal=None, start=None, end=None, duration=None, n=0, score=None,
             channels=[], skipped={}, metrics=[], events=[], gaps=0, candidates=0)
    if item.get("role") == "blank":
        return dict(q, summary="У холостого измерения нет окна сигнала.")
    from .masks import has_mask
    if any(has_mask(item, c) for c in channels if c in a.trace(index)["channels"]):
        return dict(q, summary="Поиск устойчивого участка требует непрерывного сигнала. "
                    "Выберите каналы или окно без исключённых отсчётов.")
    tr, stats = a.trace(index), a.local_stats(index)
    offset, end = item["signal"]
    times = tr["time"][offset:end + 1]
    elapsed = [t - times[0] for t in times]
    steps = [v - u for u, v in zip(times, times[1:])]
    limit = 3 * median(steps)
    breaks = [0]
    for step in steps:
        breaks.append(breaks[-1] + int(step > limit))
    q["gaps"] = breaks[-1]
    windows = list(_windows(times, breaks, duration))
    hits, streams = {}, []
    for c in dict.fromkeys(channels):
        if c not in tr["channels"]:
            q["skipped"][c] = "В измерении нет канала."
            continue
        bg = stats[c]["bg"] or 0.
        values = [v - bg for v in tr["channels"][c][offset:end + 1]]
        for j in _spikes(values, breaks, stats[c]["bg_sd"]):
            hits.setdefault(j, []).append(c)
        if fmean(values) <= 0 or median(values) <= 0:
            q["skipped"][c] = "Среднее или медиана сигнала после вычитания фона ≤ 0."
            continue
        q["channels"].append(c)
        streams.append(_rolling(elapsed, values, windows))

    best = None
    for (lo, hi), metrics in zip(windows, zip(*streams)):
        if None in metrics:
            continue
        q["candidates"] += 1
        scores = [m[-1] for m in metrics]
        rank = (median(scores), max(scores))
        if best is not None and rank >= best:
            continue
        best = rank
        q.update(signal=[offset + lo, offset + hi], start=times[lo], end=times[hi],
                 duration=times[hi] - times[lo], n=hi - lo + 1, score=rank[0],
                 metrics=[dict(channel=c, mean=m[0], rsd=m[1], slope=m[2], drift=m[3], score=m[4])
                          for c, m in zip(q["channels"], metrics)])

    q["events"] = list(_events(hits, times, offset, q["signal"], set(q["channels"])))
    if not streams:
        summary = "Нет каналов с положительным средним и медианой сигнала над фоном."
    elif not windows:
        summary = "Для этой длительности нет непрерывного окна из 7 или более отсчётов."
    elif best is None:
        summary = "Нет окна с положительным средним по всем каналам оценки."
    else:
        summary = (f"Длительность {q['duration']:.6g} с · {q['n']} отсч. · "
                   f"оценка {q['score']:.4g} % (меньше лучше).")
    if q["skipped"]:
        summary += " В оценку не вошли " + ", ".join(q["skipped"]) + "."
    if q["gaps"]:
        summary += f" Разрывов времени — {q['gaps']}."
    if q["events"]:
        summary += f" Кандидатов на включения — {len(q['events'])}."
        if any(event["overlap"] for event in q["events"]):
            summary += " В предложенном окне есть всплеск."
    if q["kind"] == "profile":
        summary += " В профиле изменения сигнала могут отражать пространственные различия состава."
    return dict(q, summary=summary)


def stability_table(report):
    """Rectangular, exportable rows for SDK clients."""
    yield ["Измерение", "Показатель", "Каналы", "Начало, с", "Конец, с", "Отсчёты",
           "Среднее, имп/с", "RSD, %", "Наклон, имп/с²", "Тренд, %", "Оценка, %", "Комментарий"]
    name = report["name"]
    yield [name, "Окно", ", ".join(report["channels"]), report["start"], report["end"],
           report["n"], None, None, None, None, report["score"], report["summary"]]
    for m in report["metrics"]:
        yield [name, "Канал", m["channel"], report["start"], report["end"], report["n"],
               m["mean"], m["rsd"], m["slope"], m["drift"], m["score"], "RSD + |тренд|"]
    for c, reason in report["skipped"].items():
        yield [name, "Пропуск", c, None, None, None, None, None, None, None, None, reason]
    for event in report["events"]:
        lo, hi = event["signal"]
        yield [name, "Всплеск", ", ".join(event["channels"]), event["start"], event["end"],
               hi - lo + 1, None, None, None, None, None,
               "В предложенном окне" if event["overlap"] else "Возможное включение"]
