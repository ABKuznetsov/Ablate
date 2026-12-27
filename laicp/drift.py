"""Time-dependent baseline and standard response for one immutable analysis."""
from bisect import bisect_right
from collections import defaultdict
from functools import lru_cache
import re
from statistics import fmean, median, stdev

from . import calibration as cal, blanks
from .analysis import active_stages, local_line, processed_window, saved_baseline, window
from .background import poisson_nodes, predict, robust_nodes
from .masks import has_mask, valid_indices
from .series import DEFAULT_COUNT_POOL
from .timeline import _offsets
from .trends import line


def enabled(config):
    return bool(config.get("background", "local") != "local" or config.get("level_spots") or config.get("downhole")
                or config.get("spot") or config.get("profile"))


def material(a, i):
    """Use explicit material names first. Only merge recognised replicate names."""
    s = a.items[i]
    if i not in a.references and s.get("role") != "reference":
        return ""
    named = a.materials.get(i, "").strip()
    if named:
        return named
    name = " ".join(s["name"].upper().split())
    match = re.fullmatch(r"(NIST\s*\d+[A-Z]?|MASS|UQAC)(?:\s+\d+)?(?:\s+(?:POINT|LINE))?", name)
    return match[1] if match else s["name"].strip()


def interpolate(points, t):
    """Piecewise linear interpolation. The caller must check the coverage first."""
    j = min(len(points)-1, max(1, bisect_right(points, (t, float("inf")))))
    x, y = points[j-1]
    u, v = points[j]
    return y + (v-y) * ((t-x)/(u-x))


def _ratio(a, i, stats, channel, internal, local=False):
    """Use the result-table denominator, omitting a channel's ratio to itself."""
    if channel != internal and cal.valid_channel(stats, channel) and cal.valid_channel(stats, internal):
        return a.reduced_ratio(i, channel, internal, local)
    return None


class Drift:
    def __init__(self, a):
        self.a = a
        self.row_cache = getattr(a, "drift_row_cache", None)
        self.config = a.settings.get("drift", {})
        # A recording without integration must not establish a drift anchor
        # or force a valid acquisition clock to fall back to file order.
        keys = sorted({s["trace"] for s in a.items if not s.get("unmarked")})
        traces = [a.raw["traces"][j] for j in keys]
        starts = _offsets(traces)
        self.clock = starts is not None
        if not self.clock:
            starts = []
            offset = 0.
            for tr in traces:
                starts.append(offset)
                offset += tr["time"][-1] - tr["time"][0] + 1
        origins = dict(zip(keys, starts))
        self.offset = [None if s.get("unmarked") else origins[s["trace"]] - a.trace(i)["time"][0]
                       for i, s in enumerate(a.items)]
        self.centres = []
        self.anchors = defaultdict(list)
        self.controls = defaultdict(dict)
        for i, s in enumerate(a.items):
            if s.get("unmarked"):
                self.centres.append((None, None))
                continue
            t = a.trace(i)["time"]
            if s.get("role") == "blank":
                self.centres.append((self.offset[i]+fmean(t[blanks.cut(s, a.trace(i))]),)*2)
                if s.get("included", True) and s.get("blank_anchor"):
                    self.anchors[s["kind"]].append(i)
                continue
            self.centres.append(tuple(self.offset[i]+fmean(t[window(s[key])]) for key in ("bg","signal")))
            if s.get("included", True):
                kind = s["kind"]
                self.anchors[kind].append(i)
                name = material(a, i)
                if name:
                    # Duplicate integrations of one file are not independent repeats.
                    self.controls[kind, name].setdefault(s["trace"], i)
        self.bg_nodes = lru_cache(maxsize=512)(self._bg_nodes)
        self.robust = lru_cache(maxsize=512)(lambda c: robust_nodes(a, self.centres, c))
        self.poisson = lru_cache(maxsize=512)(lambda c: poisson_nodes(
            a, self.centres, c, self.config.get("pool", DEFAULT_COUNT_POOL)))
        self.responses = lru_cache(maxsize=512)(self._responses)

    def groups(self):
        return {k: {name: len(m) for (kind, name), m in self.controls.items() if k == kind}
                for k in ("spot", "profile")}

    def _bg_nodes(self, kind, c):
        nodes = {}
        for i in self.anchors[kind]:
            if c in self.a.trace(i)["channels"]:
                item = self.a.items[i]
                if item.get("role") == "blank":
                    trace = self.a.trace(i)
                    nodes.setdefault(self.centres[i][0], fmean(blanks.readings(item, trace, c)[1]))
                    continue
                model = saved_baseline(item, c)
                # The anchor is at the background interval, not at the later signal.
                if model is not None:
                    value = fmean(model[window(item["bg"])])
                else:
                    local = self.a.local_stats(i)[c]
                    value = local["bg"]
                    if "local_background" in local:
                        # A one-record subtraction must not change neighbours' interpolation.
                        values = self.a.trace(i)["channels"][c]
                        method = median if item.get("background") == "median" else fmean
                        value = method(processed_window(values, item, c, "bg", local["replaced_indices"]))
                if value is not None:
                    nodes.setdefault(self.centres[i][0], value)
        return sorted(nodes.items())

    def _baseline(self, i, c, t, local, start_index=0):
        s = self.a.items[i]
        if local["bg"] is None:
            # Additive identity for the arithmetic only. No fitted level or curve exists.
            return [0.] * len(t), ""
        plugin = active_stages(s, c).get("background")
        if plugin is not None:
            if "model" in plugin:
                return plugin["model"][start_index:start_index + len(t)], ""
            return [local["bg"]]*len(t), ""
        if local.get("local_background") == "linear":
            return local_line(local, t), ""
        if "local_background" in local:
            return [local["bg"]]*len(t), ""
        mode = self.config.get("background", "local")
        if mode in ("robust", "poisson"):
            points, flags = self.poisson(c)[:2] if mode == "poisson" else self.robust(c)
            if not points:
                return [local["bg"]]*len(t), "Нет опор, оставлен локальный фон"
            note = flags.get(self.centres[i][0], "")
            if len(points) == 1:
                note = " · ".join(filter(None, (note, "Одна фоновая опора")))
            return [predict(points, self.offset[i]+x) for x in t], note
        if mode == "linear":
            b = s["bg"]
            trace = self.a.trace(i)
            fit = line(trace["time"][window(b)],
                       processed_window(trace["channels"][c], s, c, "bg", local["replaced_indices"]))
            return [fit["y0"] + fit["slope"]*(x-fit["t0"]) for x in t], ""
        if mode == "series":
            nodes = self.bg_nodes(s["kind"], c)
            start = self.offset[i]
            signal = self.a.trace(i)["time"]
            lo, hi = (start + signal[j] for j in s["signal"])
            if len(nodes) >= 2 and nodes[0][0] <= lo and hi <= nodes[-1][0]:
                # For background diagnostics only, hold the edge value outside the nodes.
                return [interpolate(nodes, max(nodes[0][0], min(nodes[-1][0], start+x))) for x in t], ""
            return [local["bg"]]*len(t), "Локальный фон вне опор"
        return [local["bg"]]*len(t), ""

    def full_baseline(self, i, c):
        """Use the integration model and its fallback on the complete acquisition time axis."""
        if self.a.items[i].get("unmarked"):
            return []
        return self._baseline(i, c, self.a.trace(i)["time"], self.a.local_stats(i)[c])[0]

    def _before_gain(self, i, c):
        s = self.a.items[i]
        tr = self.a.trace(i)
        local = self.a.local_stats(i)[c]
        t = tr["time"][window(s["signal"])]
        raw = processed_window(tr["channels"][c], s, c, "signal", local["replaced_indices"])
        base, warning = self._baseline(i, c, t, local, s["signal"][0])
        net = [y-b if y is not None else None for y, b in zip(raw, base, strict=True)]
        slope = 0.
        if self.config.get("level_spots") and s["kind"] == "spot":
            slope = line([x for x, y in zip(t, net) if y is not None],
                         [y for y in net if y is not None])["slope"]
            net = [y-slope*(x-t[0]) if y is not None else None for x, y in zip(t, net)]
        bg = local["bg"]
        if bg is not None and "local_background" not in local and "background" not in active_stages(s, c):
            bg = fmean(b for b, y in zip(base, net) if y is not None)
        return net, bg, slope, warning

    def _centre(self, i, c):
        item = self.a.items[i]
        if item.get("unmarked"):
            return None
        if not has_mask(item, c):
            return self.centres[i][1]
        time = self.a.trace(i)["time"]
        return self.offset[i] + fmean(time[j] for j in valid_indices(item, c))

    def _responses(self, kind, c):
        controls = self.controls.get((kind, self.config[kind]), {})
        if len(controls) < 2:
            return [], None, "Мало повторов"
        points = []
        for j in controls.values():
            if c not in self.a.trace(j)["channels"]:
                return [], None, "Нет канала в эталоне"
            response = fmean(y for y in self._before_gain(j, c)[0] if y is not None)
            if response <= 0:
                return [], None, "Эталон ≤ 0 CPS"
            points.append((self._centre(j, c), response))
        points.sort()
        return points, median(v for _, v in points), ""

    def _gain(self, i, c):
        kind = self.a.items[i]["kind"]
        if not self.config.get(kind):
            return 1., ""
        points, target, warning = self.responses(kind, c)
        if warning:
            return 1., warning
        t = self._centre(i, c)
        if not points[0][0] <= t <= points[-1][0]:
            return 1., "Вне эталонов"
        return target / interpolate(points, t), ""

    def signal(self, i, c):
        if self.a.items[i].get("unmarked"):
            return []
        values = self._before_gain(i, c)[0]
        gain = self._gain(i, c)[0]
        return [v*gain if v is not None else None for v in values]

    def reduce(self, i, c):
        if self.a.items[i].get("unmarked"):
            return {}
        local = self.a.local_stats(i)[c]
        values, bg, slope, warning = self._before_gain(i, c)
        gain, error = self._gain(i, c)
        adjusted = [y*gain for y in values if y is not None]
        net, sd = fmean(adjusted), stdev(adjusted)
        row = dict(local, bg_local=local["bg"], net_before=local["net"], bg=bg, net=net, sd=sd,
                   rsd=100*sd/net if net > 0 else None, gain=gain, gain_ok=not error,
                   level_slope=slope, status=" · ".join(filter(None, (local.get("status"), warning, error))))
        if any(text in warning for text in ("Выброс фона · для этого канала использованы соседние окна",
                                            "Выбросов в окне фона", "Исключено всплесков фона")):
            row["background_warning"] = warning
        mode = self.config.get("background")
        if bg is not None and mode in ("robust", "poisson", "series"):
            times = self.a.trace(i)["time"]
            if "local_background" in local:
                ends = [times[0], times[-1]]
                levels, _ = self._baseline(i, c, ends, local)
                row["background_curve"] = [[x, y] for x, y in zip(ends, levels, strict=True)]
                return row
            plugin = active_stages(self.a.items[i], c).get("background")
            if plugin is not None:
                if "model" in plugin:
                    model = plugin["model"]
                    row["background_curve"] = [[x, y] for x, y in zip(times, model, strict=True)]
                    centre = fmean(times[window(self.a.items[i]["bg"])])
                    j = min(len(times)-1, bisect_right(times, centre))
                    level = interpolate([(times[j-1], model[j-1]), (times[j], model[j])], centre)
                else:
                    row["background_curve"] = [[times[0], bg], [times[-1], bg]]
                    level = bg
                if mode != "series":
                    row["bg_model"] = level
                return row
            if mode == "poisson":
                points, _, details = self.poisson(c)
                if self.centres[i][0] in details:
                    row["count_background"] = details[self.centres[i][0]]
            elif mode == "robust":
                points = self.robust(c)[0]
            else:
                points = self.bg_nodes(self.a.items[i]["kind"], c)
            offset = self.offset[i]
            grid = [times[0], *(x-offset for x,_ in points if times[0] < x-offset < times[-1]), times[-1]]
            vals, _ = self._baseline(i, c, grid, local)
            row["background_curve"] = [[x,y] for x,y in zip(grid, vals)]
            if mode != "series":
                row["bg_model"] = predict(points, self.centres[i][0]) if points else local["bg"]
        return row

    def detail(self, i, c):
        s = self.a.items[i]
        if s.get("unmarked"):
            return dict(bg=None, signal=None)
        trace = self.a.trace(i)
        times, values = trace["time"], trace["channels"][c]

        def pair(t, before, after):
            x = line(t, before)
            y = x if before is after else line(t, after)
            return dict(time=t, before=before, after=after, fit_before=x["fit"], fit_after=y["fit"],
                        slope=x["slope"], slope_after=y["slope"], r2=x["r2"], r2_after=y["r2"])

        if s.get("role") == "blank":
            t, y = blanks.readings(s, trace, c)
            return dict(bg=pair(t, y, y), signal=None)
        local = self.a.local_stats(i)[c]
        b, t = (times[window(s[k])] for k in ("bg", "signal"))
        bg = processed_window(values, s, c, "bg", local["replaced_indices"])
        base, _ = self._baseline(i, c, b, local, s["bg"][0])
        raw = self.a.signal(i, c, local=True)
        t = [x for x, y in zip(t, raw) if y is not None]
        before = [y for y in raw if y is not None]
        after = [y for y in self.signal(i, c) if y is not None] if enabled(self.config) else before
        return dict(bg=pair(b, bg, [v-x for v, x in zip(bg, base)]),
                    signal=pair(t, before, after))

    def rows(self):
        a = self.a
        visible = ((i, s) for i, s in enumerate(a.items) if s.get("included", True) and not s.get("unmarked"))
        for i, s in sorted(visible, key=lambda p: self.centres[p[0]][1]):
            if self.row_cache is None:
                yield from self._records(i, s)
            else:
                yield from self.row_cache(i, self._records(i, s))

    def _records(self, i, s):
        a = self.a
        kind = s["kind"]
        role = "reference" if i in a.references else s.get("role", "sample")
        controls = self.controls.get((kind, self.config.get(kind, "")), {})
        name = material(a, i) or None
        internal = None if role == "blank" else cal.primary(a, i) or None
        known = a.references.get(i, {})
        local = {} if role == "blank" else a.local_stats(i)
        stats = {} if role == "blank" else a.stats(i)
        for c, values in a.trace(i)["channels"].items():
            before, row = local.get(c, {}), stats.get(c, {})
            ppm = known.get(c)
            d = self.detail(i, c)
            b, r = d["bg"], d["signal"] or {}
            measured = row.get("bg_local", row.get("bg")) if row else fmean(b["before"])
            if row and (row["bg"] is None or row.get("local_background") == "linear"):
                # The forecast at the signal is not an observation in the background window.
                measured = row["bg_observed"]["mean"]
            yield c, dict(index=i, name=s["name"], role=role, kind=kind, control=i in controls.values(),
                          bg_time=self.centres[i][0], time=self._centre(i, c),
                          bg_local=measured,
                          bg=row.get("bg"), bg_model=row.get("bg_model"),
                          net_before=row.get("net_before", row.get("net")), net=row.get("net"),
                          gain=row.get("gain", 1.), status=row.get("status", ""),
                          bg_slope=b["slope"], bg_after=b["slope_after"],
                          signal_slope=r.get("slope"), signal_after=r.get("slope_after"),
                          bg_r2=b["r2"], signal_r2=r.get("r2"),
                          material=name, internal=internal,
                          ratio_before=_ratio(a, i, local, c, internal, True),
                          ratio=_ratio(a, i, stats, c, internal),
                          sensitivity_before=before["net"]/ppm if ppm else None,
                          sensitivity=row["net"]/ppm if ppm and cal.valid_channel(stats, c) else None,
                          rsd_before=before.get("rsd"), rsd=row.get("rsd"))
    def report(self):
        rows = defaultdict(list)
        for c, record in self.rows():
            rows[c].append(record)
        return dict(rows=rows, clock=self.clock, groups=self.groups())
