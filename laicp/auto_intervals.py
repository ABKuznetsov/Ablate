"""Explicit Auto on full-resolution LA-ICP-MS scans. No graphics dependencies."""
from bisect import bisect_left, bisect_right
from math import inf, log1p, nextafter
from statistics import median
from sys import float_info


NO_MARGINS = ((0.0, 0.0), (0.0, 0.0))


def validate_margins(margins):
    if (type(margins) not in (list, tuple) or len(margins) != 2
            or any(type(pair) not in (list, tuple) or len(pair) != 2
                   or any(type(value) not in (int, float) or not 0 <= value <= float_info.max for value in pair)
                   for pair in margins)):
        raise ValueError("Укажите четыре неотрицательных отступа в секундах.")
    return tuple(tuple(float(value) for value in pair) for pair in margins)


def apply_margins(time, windows, margins):
    """Trim inward on the acquisition grid, retaining at least two readings per window."""
    if windows is None or margins == NO_MARGINS:
        return windows
    result = []
    for (start, end), (leading, trailing) in zip(windows, margins, strict=True):
        left = nextafter(time[start] + leading, -inf)
        right = nextafter(time[end] - trailing, inf)
        first = bisect_left(time, left, start, end + 1)
        last = bisect_right(time, right, start, end + 1) - 1
        if first >= last:
            return None
        result.append([first, last])
    return result


def _channels(trace, k, width):
    """Estimate baseline, noise and a sustained excursion for each isotope."""
    dwell = trace.get("metadata", {}).get("dwell_s", {})
    for key, values in trace["channels"].items():
        early = values[:k]
        base = median(early)
        noise = max(1.4826 * median(abs(x-base) for x in early),
                    median(abs(x-y) for x, y in zip(early, early[1:])),
                    abs(base) * 1e-10)
        seconds = dwell.get(key) if isinstance(dwell, dict) else None
        if isinstance(seconds, (int, float)) and seconds > 0:
            noise = max(noise, (max(0., base)/seconds)**.5, .5/seconds)
        # A peak must persist. A single intense reading must not set the scale.
        high = max(min(values[j:j+width]) for j in range(2, len(values)-width+1))
        span = high - base
        if not seconds and 0 in values:
            # With no dwell metadata, a repeated small positive level among
            # zero counts provides a conservative estimate of the CPS step.
            step = min((v for v in values if v > 0), default=0.)
            multiples = any(1.98*step <= v <= 2.02*step or 2.97*step <= v <= 3.03*step
                            for v in values) if step else False
            if step and (step in early or multiples):
                noise = max(noise, step*.5)
        if span <= 6 * noise:
            continue
        yield values, base, noise, span


def _contrast(channel):
    _, _, noise, span = channel
    return span / max(noise, span * .0001)


def _evidence(channels, n, width):
    # Score the strongest reproducible changes, independent of CPS units.
    # A quiet, abundant matrix isotope and weak counting noise cannot outvote them.
    votes, heights = [], []
    strongest = _contrast(channels[0])
    for channel in channels:
        values, base, noise, span = channel
        if _contrast(channel) < strongest/50:
            break
        # Cap a short, intense inclusion for boundary detection only. The
        # original excursion is still needed for detecting changes in a spot.
        upper = sorted(values)[-max(width, n//10)] - base
        if upper > 6*noise and span > 3*upper:
            span = upper
        noise = max(noise, span*.0001)
        scores, levels = [0.] * n, [0.] * n
        weight = log1p(span/noise)
        for j, value in enumerate(values):
            change = value-base
            if change > 3*noise:
                scores[j] = min(1., log1p(change/noise) / weight)
                levels[j] = min(1., change / span)
        votes.append(scores)
        heights.append(levels)
    combine = max if len(votes) <= 2 else median
    scores = list(map(combine, zip(*votes)))
    levels = list(map(combine, zip(*heights)))
    # Deterministic two-centre fit on the log scale, initialized at blank / peak.
    split = .5
    for _ in range(12):
        low = [s for s in scores if s <= split]
        high = [s for s in scores if s > split]
        if not low or not high:
            break
        new = (sum(low)/len(low) + sum(high)/len(high)) / 2
        if abs(new-split) < .001:
            break
        split = new
    return scores, levels, max(.35, min(.65, split))


def _runs(times, scores, threshold, dt, width):
    # Fill short depressions only while the data remain above background.
    # Never join genuine returns to baseline or gaps in the acquisition clock.
    start = end = None
    size = 0
    for j in range(2, len(times)+1):
        if start is not None and (j == len(times) or times[j]-times[j-1] > 4*dt
                                  or times[j]-times[end] > max(2., 2*dt)
                                  or scores[j] == 0):
            if size >= width:
                yield start, end
            start = end = None
            size = 0
        if j < len(times) and scores[j] >= threshold:
            if start is None:
                start = j
            end = j
            size += 1


def _background(t, scores, rise, dt):
    # Reserve a guard before the rise. Find a clean contiguous 16 s window
    # without crossing earlier pulses, stray counts or missing scans.
    end = bisect_right(t, t[0] + .9*(t[rise]-t[0]), 0, rise)-1
    best, duration = None, -1
    for j in range(end, 0, -1):
        if scores[j] > .3 or scores[j-1] > .3 or t[j]-t[j-1] > 4*dt:
            end = j-1
            continue
        begin = max(j-1, bisect_left(t, t[end]-16, 0, end))
        if t[end]-t[begin] > duration:
            best, duration = [begin, end], t[end]-t[begin]
        if begin > j-1:
            break
    return best


def _edge(side):
    """Trim the ramp to ~80% of the nearby plateau, from either direction."""
    if len(side) < 3:
        return 0
    # Follow the transition until the slope flattens. A gradual decline
    # already well above baseline is retained.
    target = .8 * median(side[len(side)//2:])
    if side[0] > .25*target and max(side[:3]) < 1.5*side[0]:
        target = min(target, .8*median(side[:4]))
    for j in range(len(side)-1):
        if min(side[j], side[j+1]) >= target:
            return j
    return 0


def _first_change(channels, lo, hi, dt):
    # Heuristic for spots only. Require a sustained gain on one isotope AND
    # loss on the original matrix. Shared washout or one inclusion is insufficient.
    w = max(4, min(32, round(2./dt)))
    if hi-lo+1 < 3*w:
        return hi
    reference = []
    for y, base, noise, span in channels:
        before = median(y[lo:lo+w]) - base
        if span >= 16*noise:
            reference.append((y, base, noise, span, before))
    for j in range(lo+w, hi-2*w+2):
        gain = loss = False
        for y, base, noise, span, before in reference:
            after = median(y[j:j+w]) - base
            if before >= max(.4*span, 16*noise) and after < .9*before:
                loss |= median(y[j+w:j+2*w])-base < .8*before
            limit = max(.10*span, 8*noise, 6*before)
            if before <= max(.05*span, 3*noise) and after > limit:
                gain |= median(y[j+w:j+2*w])-base > limit
            if gain and loss:
                return j-1
    return hi


def detect(trace, *, limit_spot=False):
    """Return two inclusive index windows, or None if either is unreliable."""
    t = trace["time"]
    n = len(t)
    if n < 4:
        return None
    dt = median(b-a for a, b in zip(t, t[1:]))
    if dt <= 0:
        return None
    width = min(n-2, max(3, min(6, n//50+1)))
    k = max(2, min(n//10, max(5, n//20)))
    channels = sorted(_channels(trace, k, width), key=_contrast, reverse=True)
    if not channels:
        return None
    scores, levels, threshold = _evidence(channels[:5], n, width)
    runs = list(_runs(t, scores, threshold, dt, width))
    # Require a localized rise rather than gradual drift across the record.
    span = min(max(3, round(2./dt)), max(3, n//10))
    runs = [(a, b) for a, b in runs
            if max(levels[a:min(b+1, a+span)]) - levels[a-1] >= .18]
    if not runs:
        return None
    a, b = max(runs, key=lambda pair: t[pair[1]]-t[pair[0]])
    bg = _background(t, scores, a, dt)
    if not bg:
        return None
    count = min(max(4, round(5./dt)), (b-a+1)//3)
    lo = a + _edge(levels[a:a+count])
    hi = b - _edge(levels[b-count+1:b+1][::-1])
    if limit_spot:
        hi = _first_change(channels, lo, hi, dt)
    return (bg, [lo, hi]) if hi-lo+1 >= width else None
