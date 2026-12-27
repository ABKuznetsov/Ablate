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


def dependencies(a, previous=(), updated=None):
    """Fingerprint every input that can change another row's result.

    Calibration uses the assigned spectra, including per-element overrides.
    A shared baseline or gain also uses the acquisition clock and anchors.
    Keep unknown fields in the keys so new processing options invalidate safely.
    """
    drift = a.settings.get("drift", {})
    shared = drift.get("background") in ("robust", "poisson", "series")
    gain = drift.get("spot") or drift.get("profile")
    # Protocol provenance is used in reports. Its effective parameters are
    # already in the item, calibration and drift settings hashed below.
    common = {k: v for k, v in a.settings.items() if k not in ("items", "protocol")}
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
    # Concentrations affect their own reference and its assigned samples.
    # Keep membership, material names and all other calibration options global.
    cal = common["cal"] = dict(a.cal)
    cal.pop("ppm", None)
    if "references" in cal:
        cal["references"] = [{k: v for k, v in ref.items() if k != "ppm"}
                             for ref in cal["references"]]
    controls = {}
    if gain:
        from .drift import material
        for kind in ("spot", "profile"):
            if drift.get(kind):
                controls[kind] = _digest([(i, s) for i, s in enumerate(a.items)
                                          if s["kind"] == kind and material(a, i) == drift[kind]])
    base = _digest(common)
    # A sample may be calibrated against a reference of the other kind.
    refs = {i: _digest([a.items[i], ppm, controls.get(a.items[i]["kind"])])
            for i, ppm in a.references.items()}
    # Resolve automatic assignments once per kind. Keep exact canonical JSON
    # bytes so mutable inputs, signed zero and numeric types cannot alias.
    defaults = {}
    groups = {}
    budget = 16 << 20  # Cache budget only, independent of series size.
    encode = json.JSONEncoder(sort_keys=True, allow_nan=False, ensure_ascii=False,
                              separators=(",", ":")).encode
    prefix = b"[" + encode(base).encode() + b","
    for i, s in enumerate(a.items):
        kind = s["kind"]
        ids = ()
        if i not in refs and s.get("role", "sample") == "sample":
            if "reference_ids" in s or s.get("element_references"):
                assigned = set(calibration.assigned(a, i))
                for values in s.get("element_references", {}).values():
                    assigned.update(values)
                ids = tuple(sorted(assigned))
            else:
                if kind not in defaults:
                    defaults[kind] = tuple(sorted(calibration.assigned(a, i)))
                ids = defaults[kind]
        group = kind, refs.get(i), ids
        if group not in groups:
            tail = [controls.get(kind), refs.get(i), [(j, refs[j]) for j in ids]]
            suffix = b"," + encode(tail)[1:].encode()
            budget -= len(suffix) + 256
            if budget >= 0:
                groups[group] = suffix
        else:
            suffix = groups[group]
        item = encode(s).encode()
        old = previous[i] if i < len(previous) else None
        if old and old[0] == prefix and old[1] == item and old[2] == suffix:
            key = old[3]
        else:
            key = sha256(prefix + item + suffix).hexdigest()
        budget -= len(item) + 256
        if updated is not None and budget >= 0:
            updated.append((prefix, item, suffix, key))
        yield key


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
        self._inputs = ()
        self.restored = ()
        self._environment = sdk._fingerprint(f"laicp.results.v1:{public.API_VERSION}".encode())

    def _keys(self, analysis):
        # Publish only a complete generation. Concurrent readers retain their
        # own immutable previous generation until they finish.
        updated = []
        keys = tuple(dependencies(analysis, self._inputs, updated))
        self._inputs = updated
        return keys

    def _start(self):
        if self._close:
            self._close()
        app = self._app = sdk.Application()
        self._close = finalize(self, app.close)
        current = self._current = []
        # The finalizer retains app, and app retains compute. Capturing self
        # here would keep every retired acquisition alive until process exit.
        def compute(source, params):
            return public.encode(public.measurement_result(current[0], params["index"]))

        self._selection = sdk.prepare_operation(app, "laicp.row", self._source, compute, incremental=True)
        self._workflow = IncrementalWorkflow(app, sdk._PROJECT, "laicp.rows")
        self._count = self._bytes = 0

    def _drift_cache(self, a, keys):
        # Even without gain correction, report times depend on all marked traces.
        clock = _digest(sorted({s["trace"] for s in a.items if not s.get("unmarked")}))
        cache = self.cache

        def records(i, fresh):
            name = f"transient/{clock}/{i}/{keys[i]}"
            data = cache.transient(name)
            if data is not None:
                return json.loads(data)
            rows = list(fresh)
            cache.remember(name, public.encode(rows))
            return rows

        return records

    def compare(self, before, after, chosen, checkpoint):
        """Read only changed dependencies and explicitly requested measurements."""
        if IncrementalWorkflow is None:
            return None
        old, new = self._keys(before), self._keys(after)
        indices = chosen.union(i for i, key in enumerate(new) if old[i] != key)
        checkpoint()
        left = self._rows(before, indices, old)
        checkpoint()
        right = self._rows(after, indices, new)
        return ((i, left[i], right[i]) for i in sorted(indices))

    def _rows(self, a, included, keys, *, encoded=False):
        with self.lock:
            try:
                return self._load_rows(a, included, keys, encoded)
            except Exception:
                if self._close:
                    self._close()
                    self._close = None
                raise

    def _load_rows(self, a, included, keys, encoded):
        names = self.cache.row_names(keys)
        trusted = set() if encoded else None
        saved = self.cache.load((names[i] for i in included), trusted=trusted)
        rows = {}
        for i in included:
            if names[i] in saved:
                try:
                    data = saved[names[i]]
                    if encoded and names[i] in trusted:
                        rows[i] = data
                        continue
                    row = json.loads(data)
                    if type(row) is dict:
                        rows[i] = public.encode(row) if encoded else row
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
                 for i, d in enumerate(keys) if i in included and i not in rows]
        if a.raw is None:
            a.raw = json.loads(self.payload)
        self._current.append(a)
        try:
            # Core runs this closure synchronously. ACF readers are thread-local
            # and nested block reads borrow the connection for this batch.
            if isinstance(self.payload, bytes):
                result = self._workflow.run(steps)
            else:
                with self.payload.reader():
                    result = self._workflow.run(steps)
        finally:
            self._current.clear()
        executed = set(result.executed)
        for step, (out,) in result.outputs.items():
            data = self._app.store.revisions.get(out.ref).snapshot.payload
            if step in executed:
                self._app.permissions.grant(self._selection.release, "read", out.ref)
                self._bytes += len(data)
                self._count += 1
                self.cache.remember(names[int(step[4:])], data, encoded_row=True)
            rows[int(step[4:])] = data if encoded else json.loads(data)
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
        # Series dependency keys use only settings. Avoid decoding the entire
        # acquisition when all requested rows are already available.
        defer = params["op"] == "series_results" and IncrementalWorkflow is not None and params["settings"]["items"]
        raw = self.payload.raw if indexed else (None if defer else json.loads(payload))
        a = Analysis(raw, params["settings"])
        if params["op"] == "series_signals":
            if indexed:
                with self.payload.reader():
                    return public.calculate(payload, params, analysis=a)
            return public.calculate(payload, params, analysis=a)
        keys = None
        if params["op"] == "drift":
            keys = self._keys(a)
            # Build Drift inside the indexed reader, where time columns are available.
            a.drift_row_cache = self._drift_cache(a, keys)
        selected = ()
        if params["op"] == "series_results":
            selected = range(len(a.items))
        elif params["op"] == "drift" and params.get("include_results"):
            selected = {i for i, item in enumerate(a.items) if item.get("role") != "blank"}
        elif params["op"] == "series_sheet":
            if params["view"] == "summary":
                from .series_results import summary_indices
                selected = set(summary_indices(a, (params.get("options") or {}).get("indices")))
            elif params["view"] in ("net", "ppm"):
                selected = {i for i, item in enumerate(a.items)
                            if item.get("role") != "blank" and item.get("included", True)}
        if selected and IncrementalWorkflow is not None:
            if keys is None:
                keys = self._keys(a)
            rows = self._rows(a, selected, keys, encoded=params["op"] == "series_results")
            if params["op"] == "series_results":
                # Avoid copying the entire table twice to add delimiters.
                from io import BytesIO
                output = BytesIO()
                for i in range(len(a.items)):
                    output.write(b"," if i else b"[")
                    output.write(rows[i])
                output.write(b"]")
                return output.getvalue()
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
