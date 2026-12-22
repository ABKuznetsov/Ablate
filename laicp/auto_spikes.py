"""Review transient positive excursions on native signal readings before masking."""
from dataclasses import asdict, dataclass
import json
import os
from math import expm1
from pathlib import Path
from statistics import median

from . import masks, blanks
from .auto_intervals import NO_MARGINS, validate_margins
from .notation import isotope

CHOICES = {
    "ask": ("Спрашивать каждый раз", "Ask each time"),
    "all": ("Исключить во всех каналах", "Exclude in all channels"),
    "channel": ("Только в затронутых каналах", "Affected channels only"),
    "keep": ("Оставить без исключений", "Keep readings"),
}

# (robust noise multiplier, minimum relative height). The two tests
# are complementary: stable high-count traces and sparse channels differ.
LEVELS = {"strict": ("Только явные", "Strong only", 8., .5),
          "normal": ("Обычная", "Normal", 6., .25),
          "sensitive": ("Повышенная", "High", 4.5, .15)}


@dataclass(frozen=True)
class AutoSettings:
    level: str
    policy: str
    search_spikes: bool = True
    margins: tuple = NO_MARGINS


def _path():
    from launcher.fast_start import sci_root
    local = os.environ.get("ABLATE_LOCAL_DATA_DIR")
    return (Path(local) if local else sci_root() / "apps" / "ablate") / "auto-spikes.txt"


def _legacy(path, choices, default):
    try:
        value = path.read_text(encoding="utf-8").strip()
        if value in choices:
            return value
    except (OSError, UnicodeError):
        pass
    return default


def settings():
    legacy = _path()
    try:
        state = json.loads(legacy.with_name("auto-options.json").read_bytes())
        level, policy = state["level"], state["policy"]
        if level in LEVELS and policy in CHOICES:
            search = state.get("search_spikes", True)
            try:
                margins = validate_margins(state.get("margins", NO_MARGINS))
            except ValueError:
                margins = NO_MARGINS
            return AutoSettings(level, policy, search if type(search) is bool else True, margins)
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return AutoSettings(_legacy(legacy.with_name("spike-level.txt"), LEVELS, "normal"),
                        _legacy(legacy, CHOICES, "ask"))


def options():
    state = settings()
    return state.level, state.policy


def configure(level, policy, *, search_spikes=None, margins=None):
    """Commit the auto settings together while retaining older profile defaults."""
    from .sci_store import _write
    if level not in LEVELS:
        raise ValueError("Unknown spike sensitivity")
    if policy not in CHOICES:
        raise ValueError("Unknown spike policy")
    if search_spikes is not None and type(search_spikes) is not bool:
        raise ValueError("Укажите, нужно ли искать выбросы.")
    current = settings()
    update = AutoSettings(level, policy, current.search_spikes if search_spikes is None else search_spikes,
                          current.margins if margins is None else validate_margins(margins))
    if current != update:
        _write(_path().with_name("auto-options.json"), json.dumps(asdict(update), allow_nan=False).encode("ascii"))


def preference():
    return options()[1]


def remember(mode):
    configure(sensitivity(), mode)


def sensitivity():
    return options()[0]


def set_sensitivity(mode):
    configure(mode, preference())


def _quantum(values, dwell):
    if isinstance(dwell, (int, float)) and dwell > 0:
        return 1. / dwell
    if 0 not in values:
        return 0.
    # No dwell metadata. A single isolated nonzero count is ambiguous.
    positives = [v for v in values if v > 0]
    if not positives:
        return 0.
    step = min(positives)
    if (len(positives) < 6 or max(positives) == step
            or (len(positives) < len(values)//2 and max(positives) > 3*step)
            or any(1.98*step <= v <= 2.02*step or 2.97*step <= v <= 3.03*step for v in positives)):
        return step
    return 0.


def _events(values, lo, hi, dwell, level="normal"):
    """Detect positive excursions bounded on both sides by ordinary readings.

    Seed at a prominent local maximum, then expand with a lower threshold.
    Reject the entire candidate if its shoulders never return to the local
    level or it spans more than four scans. Never clip a broad peak to fit.
    """
    _, _, z, relative = LEVELS[level]
    quantum = _quantum(values, dwell)
    last = lo - 1
    for j in range(lo+2, hi-1):
        peak = values[j]
        if (j <= last or peak <= values[j-1] or peak < values[j+1]
                or peak <= quantum*z*z/4):
            continue
        if peak <= (1+relative) * max(min(values[max(lo,j-5):j]), min(values[j+1:min(hi+1,j+6)])):
            continue
        # Ignore the possible shoulders of the peak in the broad estimate.
        # Near a boundary still require two real readings on each side.
        left = values[max(lo,j-14):max(lo+2,j-3)]
        right = values[min(hi-1,j+4):min(hi+1,j+15)]
        a, b = median(left), median(right)
        base = max(a, b, 0.)
        if peak <= base * (1+relative):
            continue
        scatter = 1.4826 * median([abs(v-a) for v in left] + [abs(v-b) for v in right])
        # Count variance after conversion to CPS, with a nonzero floor at zero.
        shot = (base*quantum)**.5
        height = max(relative*base, z*scatter, z*shot+z*z*quantum/4)
        # Allow greater absolute fluctuations as a multiplicatively noisy
        # channel rises, without treating a small local median as exact.
        if base > 0 and scatter > shot:
            height = max(height, base * expm1(min(1.25, .92*z*scatter/base)))
        if peak <= base + height:
            continue
        # Check the immediate neighbourhood too. A step, a broad inclusion
        # or a sloping plateau must not be reduced to the highest one or two scans.
        edge = base + max(.4*relative*base, 2.7*scatter, 2.7*shot+2*quantum)
        start = end = j
        while start > lo and values[start-1] > edge and j-start < 4:
            start -= 1
        while end < hi and values[end+1] > edge and end-start < 4:
            end += 1
        if end-start >= 4 or start-lo < 2 or hi-end < 2 or start <= last:
            continue
        sides = values[max(lo,start-4):start] + values[end+1:min(hi+1,end+5)]
        centre = median(sides)
        if peak <= centre + max(height*.75, z*1.4826*median(abs(v-centre) for v in sides)):
            continue
        if max(values[start:end+1]) != peak:
            continue
        last = end
        yield start, end


def _segments(trace, lo, hi):
    times = trace.get("time")
    if times and hi > lo:
        dt = median(times[j]-times[j-1] for j in range(lo+1, hi+1))
        for j in range(lo+1, hi+1):
            if times[j]-times[j-1] > 4*dt:
                yield lo, j-1
                lo = j
    yield lo, hi


def proposal(trace, intervals, level="normal"):
    """Called inside the same Core task that found the integration windows."""
    hits = {}
    if intervals:
        regions = list(_segments(trace, *intervals[1]))
        dwell = trace.get("metadata", {}).get("dwell_s", {})
        for c, values in trace["channels"].items():
            seconds = dwell.get(c) if isinstance(dwell, dict) else None
            for lo, hi in regions:
                if hi-lo < 4:
                    continue
                for begin, end in _events(values, lo, hi, seconds, level):
                    for j in range(begin, end+1):
                        hits.setdefault(j, []).append(c)
    return dict(intervals=intervals, hits=sorted(hits.items()))


def mask_key(item):
    return "blank_masks" if item.get("role") == "blank" else "masks"


def candidates(item, hits):
    """Preserve prior exclusions. Merge consecutive hits only for identical channel sets."""
    found = []
    for j, channels in hits:
        keys = [c for c in channels if not masks.masked(item, c, j)]
        if not keys:
            continue
        if found and found[-1]["end"] + 1 == j and found[-1]["channels"] == keys:
            found[-1]["end"] = j
        else:
            found.append(dict(start=j, end=j, channels=keys))
    return found


def describe(i, item, trace, event):
    lo, hi = event["start"], event["end"]
    times = trace["time"]
    span = f"{times[lo]:.4f}" + (f" – {times[hi]:.4f}" if lo != hi else "")
    peaks = ", ".join(f"{isotope(c)}  {max(trace['channels'][c][lo:hi+1]):.6g}" for c in event["channels"])
    return (f"№{i+1}  {item['name']}", span, peaks)


class ReviewRows(list):
    """One review per command. Check boxes affect this batch only."""

    def __init__(self, items, raw, found):
        super().__init__()
        self.unchecked = set()
        self.windows = []
        for i, events in found.items():
            item = items[i]
            trace = raw["traces"][item["trace"]]
            for event in events:
                self.append(describe(i, item, trace, event))
                first, last = event["start"], event["end"]
                pair = blanks.bounds(item, trace) if item.get("role") == "blank" else item["signal"]
                lo = max(pair[0], first-10)
                hi = min(pair[1], last+10)
                y = trace["channels"][event["channels"][0]][lo:hi+1]
                self.windows.append((y, first-lo, last-lo))

    def preview(self, row, width, height):
        """Raw CPS around the candidate, normalized for a small preview."""
        y, start, end = self.windows[row]
        floor, span = min(y), max(y)-min(y)
        dx = (width-20)/max(len(y)-1, 1)
        points = [(10+j*dx, height-9-(v-floor)*(height-18)/(span or 1.))
                  for j, v in enumerate(y)]
        return points, start, end


def decide(settings, raw, found, ask, *, review=False):
    """One decision per command, even when the selection spans the whole series."""
    if not found:
        return True
    mode = "ask" if review else preference()
    items = settings["items"]
    if mode == "ask":
        rows = ReviewRows(items, raw, found)
        mode, persist = ask(rows)
        if mode not in ("all", "channel", "keep"):
            return False
        if persist:
            remember(mode)
        if rows.unchecked:
            keep = iter(n not in rows.unchecked for n in range(len(rows)))
            found = {i: [e for e in events if next(keep)] for i, events in found.items()}
    if mode == "keep":
        return True
    for i, events in found.items():
        item = items[i]
        key = mask_key(item)
        exclusions = list(item.get(key, []))
        for event in events:
            keys = event["channels"]
            note = "Auto · " + ", ".join(map(isotope, keys))
            exclusions.append(dict(event, channels=[] if mode == "all" else keys, note=note))
        if events:
            item[key] = exclusions
    return True
