"""Pure, bounded contracts for local analytical plugins. Also shipped in the offline SDK."""
import re

# Method -> display name, read scope, output shape.
CONTRACTS = {
    "overlap": ("Наложения изотопов", "masses", "findings"),
    "multichannel": ("Многоканальный анализ", "channels", "scores"),
    "intervals": ("Поиск интервалов", "channels", "intervals"),
    "interference": ("Поправка интерференций", "channels", "curves"),
    "reduction": ("Интегрирование сигнала", "signals", "scalars"),
    "drift": ("Дрейф чувствительности", "standards", "curves"),
    "calibration": ("Модель калибровки", "calibration", "curves"),
    "uncertainty": ("Оценка неопределённости", "uncertainty", "curves"),
    "quality": ("Контроль качества", "results", "curves"),
    "spatial": ("Анализ профиля", "profile", "curves"),
    "interpretation": ("Интерпретация результатов", "results", "scores"),
}
SCOPES = {
    "masses": "Только обозначения изотопов",
    "channels": "Исходные каналы, интервалы и маски",
    "signals": "Чистые сигналы с масками",
    "standards": "Отклики и составы эталонов серии",
    "calibration": "Сигналы, эталоны, привязки и ВС серии",
    "uncertainty": "Сигналы, SD и концентрации серии",
    "results": "Концентрации и роли измерений серии",
    "profile": "Расстояния и концентрации профиля",
}
BATCH = ("standards", "calibration", "uncertainty", "results")
FIELDS = {"standards": ("net", "known"), "calibration": ("net", "known"),
          "uncertainty": ("net", "sd", "count", "ppm"), "results": ("ppm",)}
AXIS = {"channels": "time_s", "signals": "time_s", "profile": "distance_um"}


def permissions(method):
    return ["data." + CONTRACTS[method][1], "method." + method, "ui.menu", "ui.button", "export.csv",
            *(["project.apply"] if method == "intervals" else [])]


def _check(ok, message="Проверьте структуру данных научного метода."):
    if not ok:
        raise ValueError(message)


def numeric(value):
    return type(value) in (float, int) and abs(value) < 1e30


def _bounds(data, n):
    _check(type(data) is dict and data.keys() == {"background", "signal"})
    for pair in data.values():
        _check(type(pair) is list and len(pair) == 2 and all(type(x) is int for x in pair)
               and 0 <= pair[0] < pair[1] < n, "Проверьте границы интервалов плагина.")
    a, b = data["background"], data["signal"]
    _check(a[1] < b[0] or b[1] < a[0], "Интервалы плагина не должны пересекаться.")


def _mapping(data, keys, check):
    _check(type(data) is dict and data.keys() == keys and all(check(x) for x in data.values()))


def _record(row, scope, keys, n):
    fields = FIELDS[scope]
    links = {"references", "internals"} if scope == "calibration" else set()
    _check(type(row) is dict and row.keys() == {"role", "kind", "trace", "time_s", *fields, *links})
    _check(row["role"] in ("sample", "reference") and row["kind"] in ("spot", "profile")
           and type(row["trace"]) is int and 0 <= row["trace"] < 2000
           and (row["time_s"] is None or numeric(row["time_s"])))
    if scope == "standards":
        _check(row["role"] == "reference")
    for field in fields:
        _mapping(row[field], keys, lambda v: v is None or numeric(v))
        if field in ("sd", "known", "count"):
            _check(all(v is None or v >= 0 for v in row[field].values()))
        if field == "count":
            _check(all(v is None or type(v) is int for v in row[field].values()))
    if links:
        _mapping(row["references"], keys, lambda ids: type(ids) is list and
                 all(type(i) is int and 0 <= i < n for i in ids) and len(ids) == len(set(ids)))
        ids = row["internals"]
        _check(type(ids) is list and all(type(k) is str and k in keys for k in ids) and len(ids) == len(set(ids)))


def validate_input(method, data, limit=1_000_000):
    scope = CONTRACTS[method][1]
    _check(type(data) is dict)
    channels = data.get("channels")
    _check(type(channels) is (list if scope in BATCH or scope == "masses" else dict) and 1 <= len(channels) <= 256
           and all(type(c) is str and re.fullmatch(r"[A-Z][a-z]?[0-9]{0,3}", c) for c in channels)
           and len(channels) == len(set(channels)), "Нужны уникальные каналы измерения.")
    keys = set(channels)
    if scope == "masses":
        _check(data.keys() == {"channels"} and len(keys) <= limit)
        return len(keys)
    if scope in BATCH:
        rows = data.get("records")
        _check(data.keys() == {"records", "channels"} and type(rows) is list and
               1 <= len(rows) <= min(2000, limit), "Нет подходящих измерений для научного метода.")
        for row in rows:
            _record(row, scope, keys, len(rows))
        if scope == "calibration":
            _check(all(rows[i]["role"] == "reference" for row in rows
                       for ids in row["references"].values() for i in ids))
        return len(rows)
    axis = AXIS[scope]
    _check(data.keys() == {axis, "channels"} | ({"background", "signal"} if scope == "channels" else set()))
    times = data[axis]
    _check(type(times) is list and 2 <= len(times) <= limit and all(map(numeric, times))
           and all(a < b for a, b in zip(times, times[1:])), "Проверьте шкалу времени или расстояния.")
    n = len(times)
    if scope == "channels":
        _bounds({k: data[k] for k in ("background", "signal")}, n)
    _mapping(channels, keys, lambda values: type(values) is list and len(values) == n
             and all(v is None or numeric(v) for v in values))
    return n


KINDS = {"isobar": "Изобара", "polyatomic": "Многоатомный ион", "oxide": "Оксид",
         "hydride": "Гидрид", "double": "Двухзарядный ион"}


def _findings(rows, keys):
    _check(type(rows) is list and len(rows) <= 4096)
    seen = set()
    for row in rows:
        _check(type(row) is dict and row.keys() == {"channel", "kind", "species", "monitor"})
        c, kind, species, monitor = (row[k] for k in ("channel", "kind", "species", "monitor"))
        _check(type(c) is str and c in keys and type(kind) is str and kind in KINDS)
        _check(type(species) is str and re.fullmatch(r"[A-Za-z0-9⁰¹²³⁴⁵⁶⁷⁸⁹][A-Za-z0-9⁰¹²³⁴⁵⁶⁷⁸⁹⁺()+ ]{0,47}", species))
        _check(monitor is None or (type(monitor) is str and monitor != c
                                    and re.fullmatch(r"[A-Z][a-z]?[0-9]{1,3}", monitor)))
        _check((c, species, kind) not in seen)
        seen.add((c, species, kind))
    return rows


def validate_result(method, result, data):
    """Return a deterministic flat view solely for comparing test cases."""
    _, scope, shape = CONTRACTS[method]
    if shape == "findings":
        return _findings(result, set(data["channels"]))
    n = len(data["records"] if scope in BATCH else data[AXIS[scope]])
    keys = set(data["channels"])
    is_number = lambda v: v is None or (numeric(v) and (method != "uncertainty" or v >= 0)
                                        and (method != "drift" or v > 0))
    def vector(v):
        return type(v) is list and len(v) == n and all(is_number(x) for x in v)
    if shape == "intervals":
        _bounds(result, n)
        return result["background"] + result["signal"]
    if shape == "scores":
        _check(vector(result), "Нужна оценка для каждой точки или записи.")
        return result
    if shape == "scalars":
        _mapping(result, keys, is_number)
        return [result[c] for c in sorted(keys)]
    _mapping(result, keys, vector)
    if scope not in BATCH:
        _check(all(x is not None or y is None for c in keys for x, y in
                   zip(data["channels"][c], result[c])), "Сохраните пропуски исключённых отсчётов.")
    return [v for c in sorted(keys) for v in result[c]]


def error(method, actual, expected, data):
    validate_input(method, data)
    left, right = (validate_result(method, val, data) for val in (actual, expected))
    if method == "overlap":
        return 0. if left == right else float("inf")
    _check(all((a is None) == (b is None) for a, b in zip(left, right, strict=True)),
           "Пропуски не совпадают с контрольным примером.")
    return max((abs(a-b) for a, b in zip(left, right) if a is not None), default=0.)


def example(method):
    """Synthetic executable interface examples. No inferred laboratory coefficients."""
    _, scope, shape = CONTRACTS[method]
    if method == "overlap":
        row = dict(channel="Pb204", kind="isobar", species="204Hg+", monitor="Hg202")
        code = ("def calculate(data, parameters):\n"
                f"    return [{row!r}] if 'Pb204' in data['channels'] else []\n")
        return dict(input=dict(channels=["Pb204", "Hg202"]), expected=[row], code=code)
    channels = {"Ca43": [2, 2, 8, 12], "Sr88": [1, 1, 3, 5]}
    if scope in BATCH:
        rows = []
        for i in range(2):
            row = dict(role="reference" if i == 0 or scope == "standards" else "sample",
                       kind="spot", trace=i, time_s=30*i)
            for field in FIELDS[scope]:
                row[field] = dict(Ca43=10, Sr88=5) if field != "count" else dict(Ca43=25, Sr88=25)
            if scope == "calibration":
                row.update(references={"Ca43": [0], "Sr88": [0]}, internals=["Ca43"])
                if i == 1:
                    row["known"]["Sr88"] = None
            rows.append(row)
        data = dict(channels=list(channels), records=rows)
    else:
        data = {"channels": channels, AXIS[scope]: [0., 1., 2., 3.]}
        if scope == "channels":
            data.update(background=[0, 1], signal=[2, 3])
    if method == "intervals":
        body = "return {k: data[k] for k in ('background', 'signal')}"
        expected = dict(background=[0, 1], signal=[2, 3])
    elif method == "multichannel":
        body = "return [sum(x for x in row if x is not None) for row in zip(*data['channels'].values())]"
        expected = [3, 3, 11, 17]
    elif method == "reduction":
        body = ("out = {}\n    for key, values in data['channels'].items():\n"
                "        kept = [v for v in values if v is not None]\n"
                "        out[key] = sum(kept)/len(kept) if kept else None\n    return out")
        expected = dict(Ca43=6, Sr88=2.5)
    elif method == "interpretation":
        body = "return [sum(v is not None for v in r['ppm'].values()) for r in data['records']]"
        expected = [2, 2]
    elif scope in BATCH:
        expr = {"drift": "1.0 if r['net'][k] is not None else None",
                "quality": "int(r['ppm'][k] is not None)",
                "calibration": "r['known'][k]",
                "uncertainty": "r['sd'][k] / r['count'][k]**0.5 if r['count'][k] and r['sd'][k] is not None else None"}[method]
        body = "return {k: [" + expr + " for r in data['records']] for k in data['channels']}"
        expected = {"drift": dict(Ca43=[1, 1], Sr88=[1, 1]), "quality": dict(Ca43=[1, 1], Sr88=[1, 1]),
                    "calibration": dict(Ca43=[10, 10], Sr88=[5, None]),
                    "uncertainty": dict(Ca43=[2, 2], Sr88=[1, 1])}[method]
    else:
        body, expected = "return data['channels']", channels
    return dict(input=data, expected=expected, code="def calculate(data, parameters):\n    " + body + "\n")


def starter_files():
    """Distributable SDK projects with known inputs and independent expected outputs."""
    import json
    def pretty(obj):
        return json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    outputs = {"overlap": "species", "calibration": "ppm", "drift": "factor", "spatial": "ppm",
               "uncertainty": "CPS", "multichannel": "CPS", "reduction": "CPS",
               "intervals": "scan", "quality": "flag", "interpretation": "count", "interference": "CPS"}
    files = {"contracts.json": pretty({key: dict(name=title, scope=scope, shape=shape,
                                                 permissions=permissions(key))
                                       for key, (title, scope, shape) in CONTRACTS.items()})}
    for method, (title, scope, shape) in CONTRACTS.items():
        ex = example(method)
        code = ex.pop("code")
        m = dict(format="ablate.scientific/1", id="demo-" + method, title=title + " · SDK",
                 version="1.0.0", method=method, scope=scope, permissions=permissions(method),
                 distribution="open", execution="python", platform="win-x64", license="free",
                 requires_license=False, passport=dict(author="Ablate SDK", organization="Ablate",
                     purpose="Synthetic demonstration of the " + method + " interface.",
                     inputs=SCOPES[scope], outputs=shape, units=outputs[method],
                     applicability="API verification on synthetic data only.",
                     limitations="Interface example. Not a validated analytical method.", algorithm_version="1.0.0"))
        runtime = "import json\nimport sys\n\n\n" + code + """
if __name__ == "__main__":
    req = json.loads(sys.stdin.buffer.read())
    if req["format"] != "ablate.analysis/1" or req["method"] != "%s":
        raise ValueError("Wrong method")
    result = calculate(req["input"], req["parameters"])
    reply = dict(status="ok", result=result, algorithm_version="1.0.0", diagnostics=["SDK example"])
    sys.stdout.buffer.write(json.dumps(reply, allow_nan=False).encode("utf-8"))
""" % method
        members = {"manifest.json": pretty(m), "runtime/main.py": runtime,
                   "validation/examples.json": pretty([dict(name="Synthetic", **ex, parameters={}, atol=1e-9)]),
                   "parameters.json": "{}\n", "ui.json": "{}\n", "LICENSE": "MPL-2.0\n",
                   "README.md": "# " + title + "\n\nSynthetic contract test. See ../../analysis-plugins.md.\n"}
        files.update({"contracts/" + method + "/" + key: text for key, text in members.items()})
    return files
