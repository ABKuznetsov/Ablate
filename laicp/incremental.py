"""Private, bounded calculation history for one immutable acquisition set."""

import json
from hashlib import sha256
from threading import RLock
from weakref import finalize

from . import calibration, execution as sdk, public
from .analysis import Analysis

try:
    from scientific_core.workflow.incremental import Calculation, IncrementalWorkflow
except ImportError:  # Projects can still run with an earlier compatible Core.
    IncrementalWorkflow = None


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False,
                             separators=(",", ":")).encode()).hexdigest()


def dependencies(a):
    """Fingerprint every input that can change another row's result.

    Calibration uses the assigned spectra, including per-element overrides.
    A shared baseline or gain also uses the acquisition clock and anchors.
    Keep unknown fields in the keys so new processing options invalidate safely.
    """
    drift = a.settings.get("drift", {})
    shared = drift.get("background") in ("robust", "poisson", "series")
    gain = drift.get("spot") or drift.get("profile")
    common = {k: v for k, v in a.settings.items() if k != "items"}
    if shared or gain:
        common["clock"] = sorted({s["trace"] for s in a.items if not s.get("unmarked")})
    if shared:
        local = {"internal_ppm", "internal_values", "internal_ids", "element_references",
                 "reference_ids", "auto", "periods"}
        def anchor(s):
            # Signal and baseline are disjoint by validation. A saved plugin
            # stage, however, depends on both windows, even for the baseline.
            omit = local if s.get("extensions") or s.get("role") == "blank" else local | {"signal", "masks"}
            return {k: v for k, v in s.items() if k not in omit}

        common["anchors"] = [anchor(s)
                             for s in a.items if not s.get("unmarked") and s.get("included", True)
                             and (s.get("role") != "blank" or s.get("blank_anchor"))]
    if gain:
        common["controls"] = [(i, s) for i, s in enumerate(a.items)
                              if i in a.references or s.get("role") == "reference"]
    base = _digest(common)
    refs = {i: _digest(a.items[i]) for i in a.references}
    for i, s in enumerate(a.items):
        assigned = set()
        if i not in refs and s.get("role", "sample") == "sample":
            assigned.update(calibration.assigned(a, i))
            for ids in s.get("element_references", {}).values():
                assigned.update(ids)
        yield _digest([base, s, [(j, refs[j]) for j in sorted(assigned)]])


class ResultGraph:
    """Share only verified SDK receipts, never mutable Analysis/GUI results."""
    def __init__(self, payload, source=None):
        self.payload = payload
        self.lock = RLock()
        self.executed = self.reused = ()
        self._close = None
        self._source = sha256(payload).digest() if isinstance(payload, bytes) else bytes.fromhex(payload.digest)
        from .project_results import ResultCache
        self.cache = ResultCache(self._source.hex(), source)
        self.restored = ()
        self._environment = sdk._fingerprint(f"laicp.results.v1:{public.API_VERSION}".encode())

    def _start(self):
        if self._close:
            self._close()
        app = self._app = sdk.Application()
        self._close = finalize(self, app.close)
        current = self._current = []

        def compute(source, params):
            if isinstance(self.payload, bytes):
                row = public.measurement_result(current[0], params["index"])
            else:
                with self.payload.reader():
                    row = public.measurement_result(current[0], params["index"])
            return json.dumps(row, ensure_ascii=False,
                              allow_nan=False, separators=(",", ":")).encode()

        self._selection = sdk.prepare_operation(app, "laicp.row", self._source, compute, incremental=True)
        self._workflow = IncrementalWorkflow(app, sdk._PROJECT, "laicp.rows")
        self._count = self._bytes = 0

    def _rows(self, a, included):
        names = self.cache.rows(a)
        saved = self.cache.load(names[i] for i in included)
        rows = {}
        for i in included:
            if names[i] in saved:
                try:
                    row = json.loads(saved[names[i]])
                    if type(row) is dict:
                        rows[i] = row
                except (ValueError, RecursionError):
                    pass
        self.restored = tuple(rows)
        if len(rows) == len(included):
            self.executed, self.reused = (), self.restored
            return rows
        if not self._close or self._count >= max(64, 6 * len(a.items)) or self._bytes >= 64 << 20:
            self._start()
        steps = [Calculation(f"row.{i}", self._selection, (sdk.Binding("source", sdk._SOURCE),),
                             sdk._parameters(dict(index=i, dependencies=d)), self._environment)
                 for i, d in enumerate(dependencies(a)) if i in included and i not in rows]
        self._current.append(a)
        try:
            result = self._workflow.run(steps)
        finally:
            self._current.clear()
        for step, (out,) in result.outputs.items():
            data = self._app.store.revisions.get(out.ref).snapshot.payload
            if step in result.executed:
                self._app.permissions.grant(self._selection.release, "read", out.ref)
                self._bytes += len(data)
                self._count += 1
                self.cache.remember(names[int(step[4:])], data)
            rows[int(step[4:])] = json.loads(data)
        self.executed = tuple(int(k[4:]) for k in result.executed)
        self.reused = self.restored + tuple(int(k[4:]) for k in result.reused)
        return rows

    def calculate(self, payload, params):
        indexed = not isinstance(self.payload, bytes)
        if payload != (self._source if indexed else self.payload):
            raise ValueError("Входные данные не соответствуют открытому проекту.")
        report = None
        if params["op"] in ("series_sheet", "drift"):
            report = self.cache.report(params["settings"]) + _digest({k:v for k,v in params.items() if k != "settings"})
            saved = self.cache.load((report,))
            if report in saved:
                return saved[report]
        a = Analysis(self.payload.raw if indexed else json.loads(payload), params["settings"])
        if params["op"] == "series_signals":
            if indexed:
                with self.payload.reader():
                    return public.calculate(payload, params, analysis=a)
            return public.calculate(payload, params, analysis=a)
        selected = {i for i, item in enumerate(a.items)
                    if params["op"] == "series_results" or (item.get("role") != "blank"
                    and (params["op"] != "series_sheet" or item.get("included", True)))}
        if selected and IncrementalWorkflow is not None and (params["op"] != "series_sheet" or
                params["view"] in ("net", "ppm")):
            with self.lock:
                try:
                    rows = self._rows(a, selected)
                except Exception:
                    if self._close:
                        self._close()
                        self._close = None
                    raise
            if params["op"] == "series_results":
                return public.encode([rows[i] for i in range(len(a.items))])
            original = a.results
            a.results = lambda i: rows[i] if i in rows else original(i)
        if indexed:
            with self.payload.reader():
                result = public.calculate(payload, params, analysis=a)
        else:
            result = public.calculate(payload, params, analysis=a)
        if report:
            self.cache.remember(report, result)
        return result
