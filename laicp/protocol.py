"""Portable series processing choices. Only explicit previews may invoke installed methods."""
from copy import deepcopy
from dataclasses import dataclass
import json
from hashlib import sha256
import re
from concurrent.futures import CancelledError

from .series import COUNT_POOLS, DEFAULT_COUNT_POOL, DESPIKE_THRESHOLDS, require, validate


LIMIT = 256 * 1024
STAGES = ("despike", "background")
MODELS = ("keep", "local", "linear", "series", "robust", "poisson")
_INVALID = "Проверьте структуру и версию протокола."


def template():
    return dict(version=1, revision="1", name="Протокол серии", despike={"mode": "keep"},
                background={"mode": "keep"}, model="keep", pool=DEFAULT_COUNT_POOL, sensitivity={})


def _plain(value, empty=False):
    return (type(value) is str and len(value) <= 160 and (empty or bool(value))
            and value == value.strip() and value.isprintable() and "<" not in value)


def _validate(doc):
    from . import method
    require(type(doc) is dict and doc.keys() - method.OPTIONS in (template().keys(), template().keys() - {"revision"})
            and _plain(doc.get("revision", "1")) and len(doc.get("revision", "1")) <= 32 and type(doc["version"]) is int
            and doc["version"] == 1 and _plain(doc["name"]), _INVALID)
    method.validate(doc)
    for stage, choices in (("despike", ("keep", "off", "hampel", "plugin")),
                           ("background", ("keep", "mean", "median", "off", "plugin"))):
        spec = doc[stage]
        require(type(spec) is dict and spec.get("mode") in choices, _INVALID)
        if spec["mode"] == "plugin":
            pin = spec.get("plugin")
            if "parameters" in spec:
                params = spec["parameters"]
                require(type(params) is dict and len(params) <= 32 and all(
                    type(k) is str and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,39}", k)
                    and (type(v) is bool or (type(v) in (float, int) and abs(v) < 1e30)
                         or (type(v) is str and 0 < len(v) <= 90 and v.strip() and v.isprintable() and "<" not in v))
                    for k, v in params.items()), _INVALID)
            require(spec.keys() - {"parameters"} == {"mode", "plugin"} and type(pin) is dict
                    and pin.keys() == {"id", "version", "sha256"}
                    and all(type(v) is str for v in pin.values())
                    and len(pin["id"]) <= 48 and re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", pin["id"])
                    and not re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", pin["id"])
                    and re.fullmatch(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}", pin["version"])
                    and re.fullmatch("[0-9a-f]{64}", pin["sha256"]), _INVALID)
        elif spec["mode"] == "hampel":
            require(spec.keys() == {"mode", "threshold"} and type(spec["threshold"]) is int
                    and spec["threshold"] in DESPIKE_THRESHOLDS, _INVALID)
        else:
            require(spec.keys() == {"mode"}, _INVALID)
    require(doc["model"] in MODELS and type(doc["pool"]) is int and doc["pool"] in COUNT_POOLS
            and type(doc["sensitivity"]) is dict and doc["sensitivity"].keys() <= {"spot", "profile"}
            and all(_plain(v, True) for v in doc["sensitivity"].values()), _INVALID)
    require(doc["background"]["mode"] != "plugin" or doc["model"] == "keep",
            "Фон плагина заменяет модель. Оставьте модель серии без изменений.")


def validate_saved(saved):
    """Validate metadata for the last application, even when its plugins are gone."""
    require(type(saved) is dict and saved.keys() == {"template", "scope", "count"}
            and saved["scope"] in ("series", "selection")
            and type(saved["count"]) is int and saved["count"] >= 1, _INVALID)
    _validate(saved["template"])


def fingerprint(doc):
    _validate(doc)
    return sha256(json.dumps(doc, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")).hexdigest()


def dumps(doc):
    _validate(doc)
    data = json.dumps(doc, ensure_ascii=False, indent=2).encode("utf-8")
    require(len(data) <= LIMIT, "Протокол должен быть файлом JSON до 256 КиБ.")
    return data


def decode(data):
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), _INVALID)
        return result
    require(type(data) is bytes and len(data) <= LIMIT, "Протокол должен быть файлом JSON до 256 КиБ.")
    try:
        doc = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError(_INVALID) from exc
    require(type(doc) is dict, _INVALID)
    return doc


def loads(data):
    doc = decode(data)
    _validate(doc)
    return doc


def document(extra, *, name, revision, model, reduction, despike, background):
    """Combine the editors' choices with their optional rules and pinned plugins."""
    doc = dict(extra, name=name.strip(), revision=revision.strip(), model=model)
    for stage, mode in zip(STAGES, (despike, background)):
        require(isinstance(mode, str), _INVALID)
        if mode == "plugin":
            require(isinstance(doc.get(stage), dict) and doc[stage].get("mode") == "plugin",
                    "Загрузите протокол с данными плагина.")
        else:
            doc[stage] = dict(mode="hampel", threshold=int(mode)) if mode.isdigit() else dict(mode=mode)
    if reduction != "keep":
        doc["reduction"] = reduction
    else:
        doc.pop("reduction", None)
    _validate(doc)
    return doc


def read(path):
    from pathlib import Path
    with Path(path).open("rb") as stream:
        return loads(stream.read(LIMIT + 1))


def targets(a, indices=None):
    chosen = list(range(len(a.items))) if indices is None else list(indices)
    require(all(type(i) is int and 0 <= i < len(a.items) for i in chosen), "Проверьте выбор измерений.")
    return tuple(i for i in dict.fromkeys(chosen) if a.items[i].get("included", True)
                 and a.items[i].get("role") != "blank")


def groups(a):
    from .drift import Drift
    return Drift(a).groups()


def _authorize(manager, doc, applying=False):
    methods = {}
    for stage in STAGES:
        pin = doc[stage].get("plugin")
        if not pin:
            continue
        name = pin["id"]
        require(manager is not None and name in manager.center.inventory(),
                "Нет установленного плагина протокола — " + name)
        manager.require(name, *manager.schema["methods"][stage]["requires"],
                        *(["project.apply"] if applying else []))
        if name in getattr(manager.host, "scientific", {}):
            from .sci_runtime import authorize
            require(not manager.host.scientific[name].url, "Удалённый метод запускается для одного канала.")
            authorize(manager, name)
        actual = manager.host.verify(name)
        require(actual.version == pin["version"] and actual.sha256 == pin["sha256"],
                "Версия или SHA-256 плагина не совпадает с протоколом — " + name)
        if "parameters" in doc[stage]:
            obj = getattr(manager.host, "scientific", {}).get(name)
            from .sci_package import parameters
            require(obj is not None and manager.host.store.parameters(obj) ==
                    parameters(obj.parameters, doc[stage]["parameters"]),
                    "Сверьте параметры плагина с методикой" + " · " + name)
        methods[stage] = name
    return methods


def _configure_series(a, settings, doc, selection, confirmed):
    from .drift import enabled
    if doc["model"] == "keep" and not doc["sensitivity"]:
        return
    config = dict(settings.get("drift", {}))
    if doc["model"] != "keep":
        config["background"] = doc["model"]
        config.pop("pool", None)
        if doc["model"] == "poisson":
            config["pool"] = doc["pool"]
    available = groups(a) if doc["sensitivity"] else {}
    for kind, name in doc["sensitivity"].items():
        if name:
            require(available[kind].get(name, 0) >= 2,
                    "Для поправки нужны две разные записи материала того же типа — " + name)
            require(confirmed or config.get(kind) == name,
                    "Подтвердите совпадение контрольного материала в этой серии.")
        config[kind] = name
    if enabled(config):
        settings["drift"] = config
    else:
        settings.pop("drift", None)
    require(not selection or settings.get("drift") == a.settings.get("drift"),
            "Модель фона и чувствительность относятся ко всей серии. Для выбора оставьте их без изменений.")


@dataclass(frozen=True)
class Preview:
    original: object
    settings: dict
    indices: tuple
    rows: list


def preview(a, doc, indices=None, manager=None, *, confirmed=False, progress=None, cancel=None,
            checkpoint=None, compare=None):
    """Run on a copy. Inspect all dependent results, including changes outside a selection."""
    from .analysis import Analysis, active_stages
    from .pipeline import reduce_channel
    _validate(doc)
    doc = deepcopy(doc)
    chosen = targets(a, indices)
    require(chosen, "Выберите включённые образцы или стандарты.")
    settings = deepcopy(a.settings)
    from .method import configure
    configure(a, settings, doc, chosen, indices is not None)
    _configure_series(a, settings, doc, indices is not None, confirmed)
    settings["protocol"] = dict(template=doc, count=len(chosen),
                                scope="series" if indices is None else "selection")
    methods = _authorize(manager, doc)
    keep = {stage for stage in STAGES if doc[stage]["mode"] == "keep"}
    total = sum(len(a.trace(i)["channels"]) for i in chosen)
    done = 0

    def check():
        if checkpoint:
            checkpoint()
        if cancel is not None and cancel.is_set():
            raise CancelledError

    check()
    for i in chosen:
        item = settings["items"][i]
        trace = a.trace(i)
        if doc["despike"]["mode"] in ("off", "hampel"):
            item["despike"] = doc["despike"]["mode"] == "hampel"
            if item["despike"]:
                item["despike_threshold"] = doc["despike"]["threshold"]
        if doc["background"]["mode"] in ("mean", "median", "off"):
            item["background"] = doc["background"]["mode"]
            if item["background"] == "off":
                item.pop("local_background", None)
        for channel in trace["channels"]:
            check()
            if len(keep) < 2:
                require("background" not in keep or "background" not in active_stages(item, channel),
                        "При смене фильтра задайте заново фон ранее применённого плагина.")
                if methods or channel in item.get("extensions", {}):
                    stages, _ = reduce_channel(manager, trace, item, channel, methods, keep)
                    for stage in methods:
                        if "parameters" in doc[stage]:
                            require(stages[stage].get("provenance", {}).get("parameters") == doc[stage]["parameters"],
                                    "Параметры плагина изменились во время расчёта.")
                        require(all(stages[stage][k] == v for k, v in doc[stage]["plugin"].items()),
                                "Плагин изменился во время расчёта.")
            done += 1
            if progress:
                progress(done, total)
    validate(a.raw, settings)
    check()
    selected = set(chosen)
    before, after = Analysis(a.raw, a.settings), Analysis(a.raw, settings)
    pairs = compare(before, after, selected, check) if compare else None
    if pairs is None:
        from .public import measurement_result
        pairs = ((i, measurement_result(before, i), measurement_result(after, i)) for i in range(len(a.items)))
    rows = []
    for i, old, new in pairs:
        check()
        rows.extend((i, c, old[c], new[c]) for c in old if i in selected or old[c] != new[c])
    _authorize(manager, doc)
    return Preview(a, settings, chosen, rows)


def authorize_apply(result, manager):
    saved = result.settings["protocol"]
    validate_saved(saved)
    _authorize(manager, saved["template"], applying=True)
