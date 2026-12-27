"""View-only grouping and explicit target lists. Sequence order in the project never changes."""
import json
import re
import unicodedata

from . import review, standards_workflow
from .timeline import _offsets


GROUPS = {"kind": "По типу", "sample": "По образцу", "time": "По времени",
          "state": "По состоянию", "tag": "По меткам"}
KINDS = {"spot": "Точки", "profile": "Профили", "reference": "Стандарты", "comparison": "Образцы сравнения", "blank": "Холостые"}
SCOPES = {"current": "Текущее измерение", "selected": "Выделенные",
          "sample": "Тот же образец", "group": "Видимая группа", "kind": "Тот же тип",
          "background": "Та же оценка фона", "series": "Вся серия"}


def sample(name):
    """Recognize a trailing replicate, without dropping the only number in 'Chr 1'."""
    name = name.strip()
    match = re.fullmatch(r"(.+?)\s*[-–—_.]\s*[0-9]+", name)
    if not match:
        match = re.fullmatch(r"(.+\d)\s+[0-9]+", name)
    return match[1].strip() if match and match[1].strip() else name


def sample_key(a, i, marks):
    item = a.items[i]
    if not review.sample(a, i):
        return None
    return marks.get(str(item["trace"]), {}).get("sample") or sample(item["name"])


def group_rows(a, mode, marks, states):
    """One tree node per interval. Group combinations of tags without duplicating rows."""
    groups = {}
    if mode == "kind":
        groups = {k: (v, []) for k, v in KINDS.items()}
    offsets = _offsets(a.raw["traces"]) if mode == "time" else None
    for i, item in enumerate(a.items):
        role = "reference" if i in a.references else item.get("role", "sample")
        if mode == "time":
            j = item["trace"]
            if offsets is None:
                start = j // 10 * 10
                title = f"№ {start+1}–{min(start+10, len(a.raw['traces']))}"
            else:
                start = int(offsets[j] // 1800) * 30
                title = f"+{start//60:02}:{start%60:02} – +{(start+30)//60:02}:{(start+30)%60:02}"
            key = str(start)
        elif mode == "state":
            key = states[i]
            title = review.LABELS[key]
        elif mode == "tag":
            tags = marks.get(str(item["trace"]), {}).get("tags", ())
            title = " · ".join(tags) or "Без метки"
            key = json.dumps(tags, ensure_ascii=False)
        elif mode == "sample" and role == "sample":
            title = sample_key(a, i, marks)
            key = "name/" + title.casefold()
        else:
            key = standards_workflow.group(a, i)
            title = KINDS[key]
        groups.setdefault(key, (title, []))[1].append(i)
    order = sorted(groups, key=int) if mode == "time" else groups
    return [(k, *groups[k]) for k in order if groups[k][1]]


class TargetIndex:
    """Processing scopes for one tree revision. Lists are borrowed read-only."""
    def __init__(self, a, marks):
        self.series = []
        self.samples, self.kinds, self.backgrounds = {}, {}, {}
        self.visible = [None] * len(a.items)
        self.eligible = bytearray(len(a.items))
        for j, item in enumerate(a.items):
            if item.get("role") == "blank" or item.get("unmarked"):
                continue
            self.eligible[j] = 1
            self.series.append(j)
            name = sample_key(a, j, marks)
            if name:
                self.samples.setdefault(name.casefold(), []).append(j)
            self.kinds.setdefault(item["kind"], []).append(j)
            self.backgrounds.setdefault(item.get("background", "mean"), []).append(j)

    def _eligible_ids(self, indices):
        return sorted({j for j in indices if 0 <= j < len(self.eligible) and self.eligible[j]})

    def set_group(self, members, shown):
        # A hidden current measurement still targets its visible siblings.
        ids = self._eligible_ids(shown)
        for j in members:
            self.visible[j] = ids
        return ids

    def targets(self, a, i, marks, selected, group):
        item = a.items[i]
        name = sample_key(a, i, marks)
        return {"current": [i] if self.eligible[i] else [],
                "selected": self._eligible_ids(selected),
                "sample": self.samples.get(name.casefold(), []) if name else [],
                "group": group,
                "kind": self.kinds.get(item["kind"], []),
                "background": self.backgrounds.get(item.get("background", "mean"), []),
                "series": self.series}


def trace_regions(items):
    """No secondary index for the usual single interval per recording."""
    if all(i == item["trace"] for i, item in enumerate(items)):
        return None
    by_trace = {}
    for i, item in enumerate(items):
        if item.get("role") != "blank":
            by_trace.setdefault(item["trace"], []).append(i)
    return by_trace


def targets(a, i, marks, selected, group):
    index = TargetIndex(a, marks)
    return index.targets(a, i, marks, selected, index.set_group((), group))


def channel_matches(key, query):
    key = unicodedata.normalize("NFKC", key).casefold()
    query = unicodedata.normalize("NFKC", query).casefold().strip().replace(" ", "")
    reverse = re.sub(r"^([a-z]+)(\d+)$", r"\2\1", key)
    return not query or query in key or query in reverse


def method_key(settings, series_digest):
    template = settings.get("protocol", {}).get("template")
    if not template:
        return "series/" + series_digest
    from .protocol import fingerprint
    return "method/" + fingerprint(template)
