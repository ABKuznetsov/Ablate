"""Series model. A window is an inclusive index pair, or [] while being marked."""

import math
import random
import re
from bisect import bisect_left, bisect_right
from statistics import fmean, median
from sys import float_info


PERIODS = (0, 1, 3, 5, 10)
COUNT_POOLS = (3, 5, 11, 21, 0)
DEFAULT_COUNT_POOL = 11
DESPIKE_THRESHOLDS = (3, 5, 7)
DEFAULT_DESPIKE_THRESHOLD = 5


def require(condition, message="Некорректная структура проекта."):
    if not condition:
        raise ValueError(message)


def positive(x):
    return type(x) in (float, int) and 0 < x <= 1e15


def validate_iolite(tables):
    """Validate the saved sheet structure before exposing it to clients."""
    message = "Некорректная структура исходных таблиц Iolite."
    require(type(tables) is dict, message)
    names = set()
    for name, rows in tables.items():
        require(type(name) is str and name.strip() and len(name) <= 31
                and not re.search(r"[\\/:?*\[\]\x00-\x1f]", name)
                and name.casefold() not in names, message)
        names.add(name.casefold())
        require(type(rows) is list and 2 <= len(rows) <= 1048576 and type(rows[0]) is list
                and 1 <= len(rows[0]) <= 16384 and all(type(h) is str for h in rows[0]), message)
        for row in rows:
            require(type(row) is list and len(row) == len(rows[0]), message)
            for value in row:
                require(value is None or (type(value) is str and len(value) <= 32767)
                        or (type(value) in (int, float) and abs(value) <= float_info.max), message)


def validate_raw(raw):
    require(type(raw["demo"]) is bool and type(raw["traces"]) is list)
    if not raw["traces"]:
        require(not raw["demo"] and raw.keys() == {"demo", "traces"}, "Некорректный пустой проект.")
    if "iolite" in raw:
        validate_iolite(raw["iolite"])
    for trace in raw["traces"]:
        require(isinstance(trace["source"], str) and isinstance(trace["name"], str))
        meta = trace.get("metadata", {})
        require(type(meta) is dict and all(isinstance(meta.get(k, ""), str) for k in ("instrument", "acquired")))
        t = trace["time"]
        channels = trace["channels"]
        from .project_arrays import Vector
        require(type(t) in (list, Vector) and len(t) >= 4 and type(channels) is dict and channels)
        for key, values in channels.items():
            require(re.fullmatch(r"[A-Z][a-z]?[0-9]{0,3}", key) and len(values) == len(t))
        if isinstance(t, Vector):
            require(all(isinstance(v, Vector) for v in channels.values()))
            continue
        for values in (t, *channels.values()):
            require(type(values) is list and all(type(v) in (int, float) and abs(v) < 1e30 for v in values))
        require(all(a < b for a, b in zip(t, t[1:])), "Время должно строго возрастать.")


def _validate_provenance(info, message):
    """Only passive, bounded data may travel with a saved scientific result."""
    digests = ("runtime_sha256", "signer_sha256", "input_sha256")
    require(type(info) is dict and info.keys() - {"parameter_types"} == {
        *digests, "algorithm_version", "execution", "parameters", "diagnostics"}, message)
    require(all(type(info[key]) is str and re.fullmatch(r"[a-f0-9]{64}", info[key])
                for key in digests), message)
    version = info["algorithm_version"]
    require(type(version) is str and 1 <= len(version) <= 64 and version.isprintable()
            and version.strip() and info["execution"] in ("python", "native", "remote"), message)
    params, diagnostics = info["parameters"], info["diagnostics"]
    kinds = info.get("parameter_types", {})
    require(type(kinds) is dict and type(params) is dict and kinds.keys() <= params.keys()
            and len(params) <= 32 and all(
        type(key) is str and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,39}", key)
        and ((key not in kinds and type(v) in (float, int) and abs(v) < 1e30)
             or (kinds.get(key) == "bool" and type(v) is bool)
             or (kinds.get(key) == "choice" and type(v) is str and 0 < len(v) <= 90 and v.strip()
                 and v.isprintable() and "<" not in v)) for key, v in params.items()), message)
    require(type(diagnostics) is list and len(diagnostics) <= 32 and all(
        type(line) is str and len(line) <= 512 and line.isprintable() for line in diagnostics), message)


def _validate_extensions(trace, extensions):
    """Validate saved numbers, including dormant windows, without loading a plugin."""
    message = "Некорректный сохранённый результат плагина."
    n = len(trace["time"])
    require(type(extensions) is dict and extensions.keys() <= trace["channels"].keys(), message)
    for snapshot in extensions.values():
        require(type(snapshot) is dict and snapshot.keys() == {"bg", "signal", "stages"}, message)
        bg, signal, stages = snapshot["bg"], snapshot["signal"], snapshot["stages"]
        for pair in (bg, signal):
            require(type(pair) is list and len(pair) == 2 and all(type(v) is int for v in pair)
                    and 0 <= pair[0] < pair[1] < n, message)
        require(bg[1] < signal[0] or signal[1] < bg[0], message)
        require(type(stages) is dict and stages.keys() <= {"background", "despike"}, message)
        for name, result in stages.items():
            field = "values" if name == "despike" else "value"
            extra = {"provenance", "model"} if name == "background" else {"provenance"}
            require(type(result) is dict and result.keys() - extra == {"id", "version", "sha256", field},
                    message)
            if "provenance" in result:
                _validate_provenance(result["provenance"], message)
            identifier, version, digest = result["id"], result["version"], result["sha256"]
            require(type(identifier) is str and 1 <= len(identifier) <= 48
                    and re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", identifier)
                    and not re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", identifier)
                    and type(version) is str
                    and re.fullmatch(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}", version)
                    and type(digest) is str and re.fullmatch(r"[0-9a-f]{64}", digest), message)
            if name == "despike":
                values = result["values"]
                require(type(values) is list and len(values) == n, message)
            else:
                values = [result["value"]]
            require(all(type(v) in (int, float) and abs(v) < 1e30 for v in values), message)
            if "model" in result:
                model = result["model"]
                require(type(model) is list and len(model) == n
                        and all(type(v) in (int, float) and abs(v) < 1e30 for v in model), message)
                level = fmean(model[signal[0]:signal[1] + 1])
                require(math.isclose(level, result["value"], rel_tol=1e-12, abs_tol=1e-12), message)


def validate(raw, settings):
    from . import gases
    gases.validate(settings)
    items = settings["items"]
    cal = settings["cal"]
    require(type(cal.get("comparison_only", False)) is bool, "Проверьте режим выбора эталонов.")
    require(cal.get("reference_mode", "all") in ("kind", "all"), "Проверьте режим выбора внешних эталонов.")
    method_fields = ("limits", "reduction", "required_analytes")
    if any(k in settings for k in method_fields):
        from .method import validate as validate_method
        validate_method({k: settings[k] for k in method_fields if k in settings})
    drift = settings.get("drift", {})
    require(type(drift) is dict and drift.keys() <= {"spot", "profile", "background", "level_spots", "pool", "downhole"}
            and drift.get("background", "local") in ("local", "series", "linear", "robust", "poisson")
            and ("pool" not in drift or (drift.get("background") == "poisson"
                 and type(drift["pool"]) is int and drift["pool"] in COUNT_POOLS))
            and type(drift.get("level_spots", False)) is bool
            and type(drift.get("downhole", False)) is bool
            and not (drift.get("level_spots") and drift.get("downhole"))
            and all(type(drift.get(k, "")) is str and len(drift.get(k, "")) <= 160
                    for k in ("spot", "profile")), "Некорректные параметры дрейфа.")
    require(type(items) is list, "Ожидается список интервалов.")
    if "protocol" in settings:
        from .protocol import validate_saved
        validate_saved(settings["protocol"])
        require(items, "Протоколу нужна серия измерений.")
    if not items:
        require(raw == {"demo": False, "traces": []} and not drift
                and cal == {"standard": None, "internal": "", "ppm": {}},
                "Проект без интервалов не может содержать измерения или настройки обработки.")
    for name in [settings["name"], *(s["name"] for s in items)]:
        require(isinstance(name, str) and 0 < len(name.strip()) <= 160, "Укажите название до 160 символов.")
    for s in items:
        require(type(s["trace"]) is int and 0 <= s["trace"] < len(raw["traces"]))
        t = raw["traces"][s["trace"]]["time"]
        require(s["kind"] in ("spot", "profile") and type(s["auto"]) is bool)
        require(s.get("role", "sample") in ("sample", "reference", "blank"))
        require(type(s.get("comparison", False)) is bool and not (s.get("comparison") and s.get("role") == "blank"))
        require(type(s.get("blank_anchor", False)) is bool)
        if "blank_range" in s:
            pair = s["blank_range"]
            require(s.get("role") == "blank" and type(pair) is list and len(pair) == 2
                    and all(type(x) is int for x in pair) and 0 <= pair[0] < pair[1] < len(t),
                    "Проверьте границы холостой пробы.")
        if "pending_standard" in s:
            ref = s["pending_standard"]
            require(s.get("role") == "reference" and s.get("unmarked") and type(ref) is dict
                    and type(ref.get("material")) is str and len(ref["material"]) <= 160
                    and type(ref.get("ppm")) is dict and all(positive(v) for v in ref["ppm"].values()),
                    "Проверьте состав эталона без разметки.")
            if "record" in ref:
                from .standards import validate_record
                require(validate_record(ref["record"]) == ref["record"])
        require(type(s.get("included", True)) is bool, "Некорректный признак включения в сводку.")
        background, periods = s.get("background", "mean"), s.get("periods", 0)
        require(type(background) is str and background in ("mean", "median", "off"), "Неизвестный метод расчёта фона.")
        if "local_background" in s:
            local = s["local_background"]
            require(type(local) is dict and all(
                c in raw["traces"][s["trace"]]["channels"] and method in ("mean", "median", "linear")
                for c, method in local.items()), "Неизвестный метод расчёта фона.")
        require(type(s.get("despike", False)) is bool, "Недопустимый параметр удаления всплесков.")
        threshold = s.get("despike_threshold", DEFAULT_DESPIKE_THRESHOLD)
        require(type(threshold) is int and threshold in DESPIKE_THRESHOLDS,
                "Выберите множитель порога Хампеля 3, 5 или 7.")
        require(type(periods) is int and periods in PERIODS, "Неизвестное окно усреднения.")
        for field in ("speed", "laser", "internal_ppm"):
            require(s[field] is None or positive(s[field]), "Скорость, частота и концентрация должны быть положительными.")
        require(type(s.get("unmarked", False)) is bool)
        if s.get("unmarked"):
            require(s["auto"] and not s.get("included", True) and s.get("role") != "blank"
                    and not (s["bg"] and s["signal"]) and not periods
                    and not s.get("masks") and not s.get("extensions"),
                    "Сначала задайте фон и сигнал.")
        for pair in (s["bg"], s["signal"]):
            if s.get("unmarked") and pair == []:
                continue
            require(isinstance(pair, (list, tuple)) and len(pair) == 2,
                    "Для каждого интервала нужны минимум два отсчёта в пределах файла.")
            a, b = pair
            require(type(a) is int and type(b) is int and 0 <= a < b < len(t),
                    "Для каждого интервала нужны минимум два отсчёта в пределах файла.")
        require(s.get("unmarked") or s["bg"][1] < s["signal"][0] or s["signal"][1] < s["bg"][0],
                "Фон и сигнал не должны пересекаться.")
        if "interval_method" in s:
            mark = s["interval_method"]
            require(type(mark) is dict and mark.keys() == {"id", "version", "sha256", "input_sha256",
                    "algorithm_version", "parameters", "bg", "signal"}
                    and type(mark["id"]) is str and re.fullmatch(r"[a-z][a-z0-9-]{0,47}", mark["id"])
                    and all(type(mark[k]) is str and 0 < len(mark[k]) <= 64 and mark[k].isprintable()
                            for k in ("version", "algorithm_version"))
                    and all(type(mark[k]) is str and re.fullmatch("[a-f0-9]{64}", mark[k])
                            for k in ("sha256", "input_sha256"))
                    and type(mark["parameters"]) is dict and len(mark["parameters"]) <= 32
                    and all(type(k) is str and re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,39}", k)
                            and (type(v) is bool or (type(v) in (float, int) and abs(v) < 1e30)
                                 or (type(v) is str and 1 <= len(v) <= 90 and v.isprintable()))
                            for k, v in mark["parameters"].items()))
            for field in ("bg", "signal"):
                pair = mark[field]
                require(type(pair) is list and len(pair) == 2 and all(type(j) is int for j in pair)
                        and 0 <= pair[0] < pair[1] < len(t))
        if "extensions" in s:
            _validate_extensions(raw["traces"][s["trace"]], s["extensions"])
        if "blank_masks" in s:
            from .blanks import selection
            from .masks import validate_masks
            require(s.get("role") == "blank", "Исключения фона допустимы только для бланка.")
            tr = raw["traces"][s["trace"]]
            validate_masks(selection(s, tr), tr["channels"])
        if "masks" in s:
            from .masks import validate_masks
            validate_masks(s, raw["traces"][s["trace"]]["channels"])
    standard = cal["standard"]
    require(standard is None or (type(standard) is int and 0 <= standard < len(items)))
    require(standard is None or items[standard].get("role") != "blank",
            "Холостую пробу нельзя использовать для калибровки.")
    require(standard is None or items[standard].get("included", True),
            "Чтобы исключить эталон из сводки, сначала снимите его выбор в калибровке.")
    channels = {c for tr in raw["traces"] for c in tr["channels"]}
    for item in items:
        u = item.get("composition_u", {})
        require(type(u) is dict and all(
            c in channels and type(entry) is list and len(entry) == 3 and
            type(entry[0]) is str and len(entry[0]) <= 256 and positive(entry[1]) and
            type(entry[2]) in (int, float) and 0 <= entry[2] <= 1e15
            for c, entry in u.items()), "Проверьте стандартные неопределённости составов в ppm.")
    require(cal["internal"] in channels or cal["internal"] == "")
    require(all(c in channels and positive(v) for c, v in cal["ppm"].items()),
            "Для эталона нужны положительные концентрации в ppm.")
    extra = cal.get("internals", [])
    require(type(extra) is list and (not extra or cal["internal"])
            and all(c in channels for c in extra) and len(set(extra)) == len(extra)
            and cal["internal"] not in extra, "Проверьте каналы внутренних стандартов.")
    refs = cal.get("references", [])
    require(type(refs) is list and (not refs or standard is not None))
    selected = set() if standard is None else {standard}
    for r in refs:
        j = r["index"]
        require(type(j) is int and 0 <= j < len(items) and j not in selected
                and items[j].get("included", True) and items[j].get("role") != "blank",
                "Эталон должен быть уникальным и входить в сводку. Холостая проба не подходит.")
        require(all(c in channels and positive(v) for c, v in r["ppm"].items()),
                "Для эталона нужны положительные концентрации в ppm.")
        selected.add(j)
    compositions = {}
    for r in [cal, *refs]:
        require(type(r.get("material", "")) is str and len(r.get("material", "")) <= 160,
                "Название эталона должно быть не длиннее 160 символов.")
        name = r.get("material", "").strip().casefold()
        require(not name or compositions.setdefault(name, r["ppm"]) == r["ppm"],
                "У повторов одного материала должны совпадать составы.")
    library = cal.get("library", {})
    require(type(library) is dict, "Ожидался словарь карточек эталонов.")
    if library:
        from .calibration import materials
        from .standards import validate_record
        used = {name for name in materials(cal).values() if name.strip()}
        for name, record in library.items():
            require(name in used, "Карточка должна относиться к материалу выбранного эталона.")
            require(validate_record(record) == record, "Сохраните полную карточку эталона.")
    for s in items:
        require(all(c in extra and positive(v) for c, v in s.get("internal_values", {}).items()),
                "Проверьте концентрации внутренних стандартов.")
        ids = s.get("reference_ids", [])
        require(type(ids) is list and all(type(j) is int and j in selected for j in ids)
                and len(set(ids)) == len(ids), "Проверьте привязку спектра к эталонам.")
        links = s.get("element_references", {})
        require(type(links) is dict and all(
            c in raw["traces"][s["trace"]]["channels"] and type(subset) is list and subset
            and all(type(j) is int and j in ids for j in subset) and len(set(subset)) == len(subset)
            for c, subset in links.items()),
            "Для каждого аналита выберите подмножество эталонов, назначенных пробе вручную.")
        is_ids = s.get("internal_ids", [])
        require(type(is_ids) is list and all(c and c in [cal["internal"], *extra] for c in is_ids)
                and len(set(is_ids)) == len(is_ids), "Проверьте выбор ВС для измерения.")


def suggest(trace, *, strict=False, limit_spot=False):
    """Use adaptive boundaries for explicit Auto, keep legacy import defaults."""
    if strict or limit_spot:
        from .auto_intervals import detect
        return detect(trace, limit_spot=limit_spot)

    t = trace["time"]
    n = len(t)
    k = max(2, min(n // 10, max(5, n // 20)))
    minimum = max(2, min(6, n // 50 + 1))
    votes = [0] * n
    usable = 0
    for values in trace["channels"].values():
        # A large steady isotope must not hide a small responsive isotope.
        early = values[:k]
        base = median(early)
        noise = max(1.4826 * median(abs(y - base) for y in early),
                    median(abs(x-y) for x, y in zip(early, early[1:])),
                    abs(base) * 1e-10)
        high = sorted(values)[max(0, n - max(minimum, n // 20))]
        if high <= base + 6 * noise:
            continue
        threshold = base + max(4 * noise, (high - base) * .10)
        flags = [x > threshold for x in values]
        # An isolated impulse, even a very strong one, is not a transition.
        if not any(all(flags[j:j+minimum]) for j in range(k, n - minimum + 1)):
            continue
        usable += 1
        for j in range(k, n):
            votes[j] += flags[j]
    quorum = max(1, math.ceil(.35 * usable))
    active = [count >= quorum for count in votes]
    for j in range(k+1, n-1):
        if not active[j] and active[j-1] and active[j+1]:
            active[j] = True
    runs = []
    start = k
    for j in range(k, n+1):
        if j == n or not active[j]:
            if j - start >= minimum and sum(votes[start:j]) >= quorum * minimum:
                runs.append((start, j-1))
            start = j + 1
    if not runs:
        # The legacy constructor for synthetic and already integrated traces
        # requires complete windows. The explicit Auto command never uses these.
        return [0, k - 1], [min(n - 2, max(k, n // 4)), n - 1]

    def blank_before(rise):
        # Keep the most recent 16 s, reserving 10% of the pre-rise time as a gap.
        end = max(1, bisect_right(t, t[0] + 0.9 * (t[rise] - t[0]), 0, rise) - 1)
        begin = min(end - 1, bisect_left(t, t[end] - 16, 0, end))
        return begin, end

    a, b = max(runs, key=lambda run: t[run[1]] - t[run[0]])
    begin, end = blank_before(a)
    # Keep the longest signal. Move only a contaminated blank, checking each
    # earlier sustained pulse again after the window has shifted to the left.
    for left, right in reversed(runs):
        if right < begin:
            break
        if left <= end:
            begin, end = blank_before(left)
    trim = (b - a) // 20
    return [begin, end], [a + trim, b - trim]


def set_intervals(item, bg, signal, *, auto=False):
    """Include a freshly imported recording only when both windows are defined."""
    if bg and signal and item.pop("unmarked", False):
        item["included"] = True
    item.update(bg=list(bg), signal=list(signal), auto=auto or bool(item.get("unmarked")))


def make_series(traces, kind="spot", laser=None, speed=None, demo=False, *, background="local", auto_mark=True, gases=None, checkpoint=None):
    require(traces, "Для импорта нужно хотя бы одно измерение.")
    raw = {"traces": traces, "demo": demo}
    validate_raw(raw)
    items = []
    last_kind = "spot"
    for i, trace in enumerate(traces):
        if checkpoint:
            checkpoint()
        # Qtegra names such as NIST 610 1 line mark the following Chr runs.
        # The reference role is metadata only. Calibration is selected separately.
        words = re.findall(r"[^\W\d_]+", trace["name"].casefold())
        first = words[0] if words else ""
        role = {"blank": "blank", "nist": "reference"}.get(first, "sample")
        if (trace.get("metadata", {}).get("instrument") == "XSeries"
                and re.fullmatch(r"(uqac|mass)(?:\s+\d+)?", trace["name"].strip(), re.I)):
            role = "reference"
        item_kind = kind
        if kind == "auto":
            marker = next((w for w in reversed(words) if w in ("line", "point")), None)
            if marker:
                last_kind = "profile" if marker == "line" else "spot"
            item_kind = last_kind if marker or first == "chr" else "spot"
        pending = not auto_mark and not demo and role != "blank"
        # Blanks use the entire acquisition. Their legacy bounds are unused.
        if pending:
            bg, signal = [], []
        elif not auto_mark and role == "blank":
            bg, signal = [0, 1], [2, 3]
        else:
            bg, signal = suggest(trace)
        items.append(dict(name=trace["name"], trace=i, kind=item_kind, role=role, bg=bg, signal=signal,
                          background="mean", despike=False, despike_threshold=DEFAULT_DESPIKE_THRESHOLD,
                          periods=0, included=True,
                          laser=laser, speed=speed, internal_ppm=None, auto=True))
        if role == "blank":
            items[-1]["blank_anchor"] = True
        if pending:
            items[-1].update(unmarked=True, included=False)
        elif not auto_mark and role == "blank":
            items[-1]["whole_trace"] = True
    stems = {re.sub(r"[_ -]\d+$", "", tr["source"].rsplit(".", 1)[0]) for tr in traces}
    title = next(iter(stems)) if len(stems) == 1 else "Новая серия"
    settings = dict(name=traces[0]["name"] if len(traces) == 1 else (title[:160] or "Новая серия"),
                    items=items, cal=dict(standard=None, internal="", ppm={}))
    from .gases import store as store_gases
    store_gases(settings, gases)
    if not demo and background != "local":
        settings["drift"] = dict(background=background)
    if demo:
        settings["name"] = "Апатиты"
        settings["cal"] = dict(standard=0, internal="Ca43",
                               ppm=dict(Ca43=85000, Sr88=490, Y89=85, La139=120, Ce140=254, Nd146=94))
        for i, s in enumerate(items):
            s.update(bg=[20, 140], signal=[200, 820], auto=False,
                     role="sample" if i else "reference",
                     kind="profile" if i in (1, 2, 3) else "spot",
                     internal_ppm=396000 if i else None)
    validate(raw, settings)
    return raw, settings


def new_project(*args, **kwargs):
    from .history import History
    return History(*make_series(*args, **kwargs))


def empty_project():
    """A new document has a real history but no acquisition or calibration."""
    from .history import History
    return History(dict(demo=False, traces=[]),
                   dict(name="Новый проект", items=[], cal=dict(standard=None, internal="", ppm={})))


def demo_project():
    """Deterministic synthetic traces with compositional zoning and a 5 Hz component."""
    rng = random.Random(4501)
    t = [j / 25 for j in range(1001)]
    traces = []
    for i in range(9):
        name = "RM-01" if i == 0 else f"AP-{i:02}"
        channels = {}
        for j, (key, level) in enumerate(zip(("Ca43", "Sr88", "Y89", "La139", "Ce140", "Nd146"),
                                             (78300, 51400, 27400, 16700, 36400, 8100))):
            values = []
            offset = 120 + 73 * j
            scale = (0.77 + rng.random() * 0.35) if i != 1 else 1.0
            for sec in t:
                u = max(0, sec - 6.5)
                envelope = (1 - math.exp(-u * 2.8)) * math.exp(-max(0, sec - 34) * 1.55)
                wave = 0.025 * math.sin(2 * math.pi * 5 * sec + j / 5)
                texture = 0.025 * math.sin(u * 1.52 + j) + 0.016 * math.sin(u * 4.3 + j)
                trend = -u * 0.003
                if i in (1, 2, 3):
                    a = math.exp(-((u - 9 - i) / 3.4) ** 2)
                    b = math.exp(-((u - 18 - i) / 2.3) ** 2)
                    trend += (0.09, -0.22, 0.48, 0.22, -0.25, 0.72)[j] * a
                    trend += (-0.12, 0.26, -0.23, 0.35, 0.21, 0.15)[j] * b
                    trend += 0.045 * math.sin(u * 0.8 - j - i)
                mean = offset + scale * level * envelope * (1 + wave + texture + trend)
                values.append(round(max(0, rng.gauss(mean, math.sqrt(mean) * 3.4)), 2))
            channels[key] = values
        traces.append(dict(name=name, source=f"{name}.csv", time=t, channels=channels))
    return new_project(traces, laser=5, speed=12, demo=True)
