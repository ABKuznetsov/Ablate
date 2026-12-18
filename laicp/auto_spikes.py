"""Review transient positive excursions on native signal readings before masking."""
import os
from pathlib import Path
from statistics import median
from tempfile import NamedTemporaryFile

from . import masks
from .notation import isotope

CHOICES = {
    "ask": ("Спрашивать каждый раз", "Ask each time"),
    "all": ("Исключить во всех каналах", "Exclude in all channels"),
    "channel": ("Только в затронутых каналах", "Affected channels only"),
    "keep": ("Оставить без исключений", "Keep readings"),
}


def _path():
    from launcher.fast_start import sci_root
    local = os.environ.get("ABLATE_LOCAL_DATA_DIR")
    return (Path(local) if local else sci_root() / "apps" / "ablate") / "auto-spikes.txt"


def preference():
    try:
        mode = _path().read_text(encoding="utf-8").strip()
        if mode in CHOICES:
            return mode
    except (OSError, UnicodeError):
        pass
    return "ask"


def remember(mode):
    if mode not in CHOICES:
        raise ValueError("Unknown spike policy")
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(mode.encode("ascii"))
    os.replace(out.name, path)


def _events(values, lo, hi, dwell):
    # A single count must not turn a sparse channel into a list of exclusions.
    if isinstance(dwell, (int, float)) and dwell > 0:
        quantum = 1.0 / dwell
    else:
        # With no dwell metadata even a lone nonzero reading may be one count.
        quantum = min((v for v in values if v > 0), default=0.) if 0 in values else 0.
    j = lo + 4
    while j <= hi - 4:
        if values[j] <= values[j-1]:
            j += 1
            continue
        for end in (j, j+1):
            if end > hi - 4:
                break
            peak = min(values[j:end+1])
            flank = max(values[j-1], values[end+1], 0.)
            if peak <= 1.5 * flank or peak <= 10 * quantum:
                continue
            sides = values[j-4:j] + values[end+1:end+5]
            base = median(sides)
            mad = median(abs(v-base) for v in sides)
            limit = max(6 * 1.4826 * mad, 1.25 * abs(base), 10 * quantum,
                        6 * (max(base, 0.) * quantum) ** .5)
            if peak > base + limit and flank <= base + limit * .6:
                yield j, end
                j = end
                break
        j += 1


def proposal(trace, intervals):
    """Called inside the same Core task that found the integration windows."""
    hits = {}
    if intervals:
        lo, hi = intervals[1]
        dwell = trace.get("metadata", {}).get("dwell_s", {})
        for c, values in trace["channels"].items():
            for begin, end in _events(values, lo, hi, dwell.get(c) if isinstance(dwell, dict) else None):
                for j in range(begin, end+1):
                    hits.setdefault(j, []).append(c)
    return dict(intervals=intervals, hits=sorted(hits.items()))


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


def decide(settings, raw, found, ask):
    """One decision per command, even when the selection spans the whole series."""
    if not found:
        return True
    mode = preference()
    items = settings["items"]
    if mode == "ask":
        rows = [describe(i, items[i], raw["traces"][items[i]["trace"]], e)
                for i, events in found.items() for e in events]
        mode, persist = ask(rows)
        if mode not in ("all", "channel", "keep"):
            return False
        if persist:
            remember(mode)
    if mode == "keep":
        return True
    for i, events in found.items():
        item = items[i]
        exclusions = list(item.get("masks", []))
        for event in events:
            keys = event["channels"]
            note = "Auto · " + ", ".join(map(isotope, keys))
            exclusions.append(dict(event, channels=[] if mode == "all" else keys, note=note))
        item["masks"] = exclusions
    return True
