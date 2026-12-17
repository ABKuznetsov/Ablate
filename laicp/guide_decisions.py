"""Local review marks. They never enter numeric processing or scientific history."""
from hashlib import sha256
import json

from . import calibration, review


def _digest(obj):
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return sha256(raw.encode()).hexdigest()


def auto_issue(i):
    return dict(code="auto", index=i, channel=None, state="warn", target="external",
                text="Автопривязка действует · список не закреплён", en="Auto-assigned · list not pinned")


class Decisions:
    """Bind decisions to the recording and the conditions that produced an issue."""
    def __init__(self, data=None):
        self.data = {k: v for k, v in (data or {}).items() if v in ("accepted", "skipped")}
        self.analysis = None

    def bind(self, a):
        if self.analysis is a:
            return
        self.analysis = a
        self._settings = None
        self._measurement = {}
        self._ids = {}
        self._standards = {}
        self.accepted_auto = {i for i in review.automatic(a)
                              if self.state(auto_issue(i)) == "accepted"} if self.data else set()

    def key(self, issue):
        a = self.analysis
        i = issue["index"]
        label = (issue["code"], i, issue.get("channel"), issue["target"])
        if label not in self._ids:
            if issue["code"] == "auto":
                item = a.items[i]
                refs = tuple(calibration.assigned(a, i))
                if refs not in self._standards:
                    self._standards[refs] = _digest([(j, a.items[j], a.materials.get(j), a.references[j])
                                                     for j in refs])
                context = (item["trace"], item["name"], item["kind"], item.get("element_references"),
                           a.cal.get("reference_mode"), self._standards[refs])
            else:
                if self._settings is None:
                    # Changes to unrelated sample names must not reopen an entire
                    # review. A shared fit can depend on other samples' windows.
                    parameters = {k: v for k, v in a.settings.items() if k not in ("items", "name")}
                    drift = a.settings.get("drift") or {}
                    shared = drift.get("background", "local") != "local" or drift.get("spot") or drift.get("profile")
                    dependencies = [(j, {k: v for k, v in item.items() if k != "name" or j in a.references})
                                    for j, item in enumerate(a.items) if shared or j in a.references]
                    self._settings = _digest((parameters, dependencies))
                if i not in self._measurement:
                    self._measurement[i] = _digest((self._settings, a.items[i] if i is not None else None))
                context = self._measurement[i]
            self._ids[label] = _digest((label, context))
        return self._ids[label]

    def state(self, issue):
        return self.data.get(self.key(issue), "open") if self.data else "open"

    def mark(self, issues, state):
        if state not in ("open", "accepted", "skipped"):
            raise ValueError(state)
        for issue in issues:
            key = self.key(issue)
            if state == "open":
                self.data.pop(key, None)
            else:
                self.data[key] = state
            if issue["code"] == "auto":
                change = self.accepted_auto.add if state == "accepted" else self.accepted_auto.discard
                change(issue["index"])
