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


def targets(a, i, marks, selected, group):
    eligible = [j for j, s in enumerate(a.items) if s.get("role") != "blank" and not s.get("unmarked")]
    name = sample_key(a, i, marks)
    item = a.items[i]
    return {"current": [i] if i in eligible else [],
            "selected": sorted(set(selected).intersection(eligible)),
            "sample": [j for j in eligible if name and (sample_key(a, j, marks) or "").casefold() == name.casefold()],
            "group": sorted(set(group).intersection(eligible)),
            "kind": [j for j in eligible if a.items[j]["kind"] == item["kind"]],
            "background": [j for j in eligible if a.items[j].get("background", "mean") == item.get("background", "mean")],
            "series": eligible}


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
