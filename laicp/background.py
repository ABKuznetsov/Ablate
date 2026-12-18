"""Robust background knots. Only explicitly selected background windows are inputs."""
from bisect import bisect_right
from itertools import combinations, pairwise
from math import log, sqrt
from statistics import median, fmean

from .analysis import background_off, processed_window
from .series import positive
from . import blanks


def _count_windows(a, centres, channel):
    """Reconstruct counts only for compatible pulse data. Each exposure is used once."""
    windows = {}
    seen = set()
    bounds = {}
    zeros = samples = 0
    for i, item in enumerate(a.items):
        blank = item.get("role") == "blank"
        if (item.get("unmarked") or not item.get("included", True)
                or (not item.get("blank_anchor") if blank else background_off(item, channel))):
            continue
        trace = a.trace(i)
        if channel not in trace["channels"]:
            continue
        lo, hi = blanks.bounds(item, trace) if blank else item["bg"]
        key = item["trace"], lo, hi
        if key in seen:
            continue
        seen.add(key)
        bounds.setdefault(item["trace"], []).append((lo, hi))
        centre = centres[i][0]
        if centre in windows:
            return {}, "совпадают центры разных окон"
        dwells = trace.get("metadata", {}).get("dwell_s")
        dwell = dwells.get(channel) if isinstance(dwells, dict) else None
        if not positive(dwell):
            return {}, "неизвестно время накопления канала"
        values = blanks.readings(item, trace, channel)[1] if blank else trace["channels"][channel][lo:hi+1]
        counts = 0
        for value in values:
            pulses = value*dwell
            k = round(pulses)
            if value < 0 or abs(pulses-k) > .01 + 1e-12 or (value > 0 and not k):
                return {}, "CPS × время накопления не согласуется с целым счётом"
            counts += k
            zeros += k == 0
        samples += len(values)
        windows[centre] = counts, len(values)*dwell
    if zeros*2 < samples:
        return {}, "менее 50 % нулевых отсчётов"
    for intervals in bounds.values():
        intervals.sort()
        if any(end >= start for (_, end), (start, _) in zip(intervals, intervals[1:])):
            return {}, "окна фона перекрываются"
    return windows, ""


def _count_outliers(rows):
    """Conservative upper-tail screen for isolated contamination, never low readings.

    Under a common Poisson rate and conditional on the total, a window's count
    is binomial with p equal to its share of the exposure. The Chernoff bound
    avoids factorials, large tail sums and an optional SciPy dependency.
    """
    reject = set()
    for j in range(1, len(rows)-1):
        local = rows[max(0, j-3):j+4]
        _, k, seconds = rows[j]
        if len(local) < 5 or not k or any(k/seconds <= n/e for _, n, e in (rows[j-1], rows[j+1])):
            continue
        total = sum(n for _, n, _ in local)
        p = seconds / sum(e for _, _, e in local)
        if not 0 < p < k/total:
            continue
        distance = k*log(k/total/p)
        if k < total:
            distance += (total-k)*log((total-k)/total/(1-p))
        if distance > log(1000*len(rows)):
            reject.add(j)
    return reject


def poisson_nodes(a, centres, channel, pool):
    """Exposure-weighted local rates on ordered background windows only."""
    windows, reason = _count_windows(a, centres, channel)
    if reason:
        nodes, flags = robust_nodes(a, centres, channel)
        for t, _ in centres:
            if t is None:
                continue
            flags[t] = " · ".join(filter(None, (f"Устойчивый фон серии — {reason}", flags.get(t))))
        return nodes, flags, {}
    rows = sorted((t, n, e) for t, (n, e) in windows.items())
    rejected = _count_outliers(rows)
    points, flags, details = [], {}, {}
    radius = pool//2 if pool else len(rows)
    # Prefix sums keep the whole-series option linear even for large projects.
    counts, live, used = [0], [0.], [0]
    for j, (_, n, e) in enumerate(rows):
        keep = j not in rejected
        counts.append(counts[-1] + (n if keep else 0))
        live.append(live[-1] + (e if keep else 0.))
        used.append(used[-1] + keep)
    for j, (t, _, _) in enumerate(rows):
        lo, hi = max(0, j-radius), min(len(rows), j+radius+1)
        k = counts[hi]-counts[lo]
        seconds = live[hi]-live[lo]
        number = used[hi]-used[lo]
        if seconds <= 0:
            seconds = sum(e for r, (_, _, e) in enumerate(rows[lo:hi], lo) if r not in rejected)
        rate = k/seconds
        points.append((t, rate))
        details[t] = dict(counts=k, exposure=seconds, windows=number, rate=rate,
                          upper95=None if k else -log(.05)/seconds, excluded=hi-lo-number)
        if hi-lo > number:
            flags[t] = f"Исключено всплесков фона — {hi-lo-number}"
    return points, flags, details


def _window_level(values, method):
    """Remove large excursions before averaging. A zero MAD is common in counting data."""
    mid = median(values)
    mad = median(abs(y-mid) for y in values)
    if mad:
        limit = 5 * 1.4826 * mad
    else:
        # A nonzero plateau provides a scale even for a single excursion.
        # At zero, one nonzero reading alone cannot identify the counting step.
        differences = [abs(y-mid) for y in values if y != mid]
        scale = abs(mid) or float("inf")
        if len(differences) > 1:
            scale = min(scale, min(differences))
        limit = 5 * scale
    clean = [y for y in values if abs(y-mid) <= limit]
    level = median(clean) if method == "median" else fmean(clean)
    # With many zeros, MAD can vanish even when a few positive readings are
    # reproducible. Retain the empirical CPS scale without inventing a dwell time.
    sparse = None
    if 2*clean.count(0) >= len(clean) and min(clean) >= 0:
        nonzero = [v for v in clean if v > 0]
        sparse = len(clean), len(nonzero), median(nonzero) if nonzero else None
    return level, len(values)-len(clean), 1.4826*mad/sqrt(len(clean)), sparse


def robust_nodes(a, centres, channel):
    """Identify isolated, displaced windows against a local Theil-Sen line."""
    windows = {}
    diagnostics = {}
    sparse = {}
    for i, item in enumerate(a.items):
        blank = item.get("role") == "blank"
        if (item.get("unmarked") or not item.get("included", True)
                or (not item.get("blank_anchor") if blank else background_off(item, channel))):
            continue
        t = centres[i][0]
        if t in windows or channel not in a.trace(i)["channels"]:
            continue
        raw = a.trace(i)["channels"][channel]
        values = (blanks.readings(item, a.trace(i), channel)[1] if blank else
                  processed_window(raw, item, channel, "bg", a.local_stats(i)[channel]["replaced_indices"]))
        level, n, uncertainty, sample = _window_level(values, "mean" if blank else item.get("background", "mean"))
        if sample:
            sparse[t] = (*sample, None if blank else a.local_stats(i)[channel]["bg_observed"]["step"])
        windows[t] = (level, uncertainty)
        if n:
            diagnostics[t] = f"Выбросов в окне фона — {n}"
    points = sorted((t, level) for t, (level, _) in windows.items())
    kept = []
    for j, (t, y) in enumerate(points):
        # Exclude the tested point itself. Require evidence on both sides.
        neighbors = points[max(0, j-3):j] + points[j+1:j+4]
        if 0 < j < len(points)-1 and len(neighbors) >= 4:
            slope = median((v-z)/(u-x) for (x,z),(u,v) in combinations(neighbors, 2))
            at_t = [z + slope*(t-x) for x,z in neighbors]
            estimate = median(at_t)
            noise = median(windows[x][1] for x,_ in neighbors)
            if t in sparse:
                size, occupied, typical, step = sparse[t]
                # Floor for the outlier screen only. A single ordinary reading
                # should not cause rejection against all-zero neighbours. Use
                # adjacent positive levels to keep a gross spike from defining
                # its own noise scale. No pulse total or LOD is inferred here.
                levels = [sparse[x][2] for x, _ in neighbors if x in sparse and sparse[x][2]]
                amplitude = step or (median(levels) if levels else typical)
                if amplitude:
                    noise = max(noise, amplitude*sqrt(max(1, occupied))/size)
            scale = max(1.4826*median(abs(v-estimate) for v in at_t), noise, 1e-10*max(1,abs(estimate)))
            prev, nxt = points[j-1][1], points[j+1][1]
            if ((y-prev)*(y-nxt) > 0 and abs(y-estimate) > 5*scale
                    and min(abs(y-prev), abs(y-nxt)) > 3*scale):
                diagnostics[t] = "Выброс фона · для этого канала использованы соседние окна"
                continue
        kept.append((t,y))
    return kept, diagnostics


def predict(points, t):
    """Interpolate, holding the first and last observed levels outside their range."""
    if t <= points[0][0]:
        return points[0][1]
    if t >= points[-1][0]:
        return points[-1][1]
    j = bisect_right(points, (t, float("inf")))
    x, y = points[j-1]
    u, v = points[j]
    return y + (v-y) * ((t-x)/(u-x))


def segments(knots, shift=0.):
    return {f"background-{j}": dict(time=[x+shift, u+shift], fit=[y, v], extrapolated=True)
            for j, ((x, y), (u, v)) in enumerate(pairwise(knots)) if x < u}
