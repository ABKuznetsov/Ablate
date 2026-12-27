"""Validate numeric recipes and passive data packs for the host and offline SDK.

Only numeric recipes are accepted by the isolated calculation worker.
No paths, project references or code are resolved.
"""
import json
import re
import sys
from statistics import fmean, median
from unicodedata import category

MAX_RECIPE_BYTES = 16 * 1024
MAX_GUIDE_BYTES = 128 * 1024
MAX_LANGUAGE_BYTES = 1024**2
MAX_REQUEST_BYTES = 64 * 1024**2


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повторяющийся ключ JSON.")
        result[key] = value
    return result


def _invalid_constant(_):
    raise ValueError("В JSON нельзя использовать NaN и бесконечность.")


def _decode(raw, limit):
    if type(raw) is not bytes or len(raw) > limit:
        raise ValueError(f"Ожидается JSON в кодировке UTF-8 размером до {limit // 1024} КиБ.")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_object, parse_constant=_invalid_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("Не удалось прочитать JSON в кодировке UTF-8.") from exc


def _fields(obj, *names):
    if type(obj) is not dict or set(obj) != set(names):
        raise ValueError("Ожидаются ровно следующие поля JSON — " + ", ".join(names) + ".")


def _number(value, lo, hi):
    return type(value) in (int, float) and lo <= value <= hi


def _validate_title(recipe):
    for key, limit in (("title", 80), ("description", 400)):
        text = recipe[key]
        # A description is plain text, never Qt rich text or HTML.
        if (type(text) is not str or not 1 <= len(text) <= limit or not text.isprintable()
                or text.strip() != text or "<" in text):
            raise ValueError(f"Поле {key} должно содержать от 1 до {limit} символов в одну строку без разметки.")


def _language(recipe):
    _fields(recipe, "title", "description", "language", "translations")
    _validate_title(recipe)
    code = recipe["language"]
    if type(code) is not str or code == "en" or not re.fullmatch("[a-z]{2}", code):
        raise ValueError("Для языка нужны две строчные латинские буквы. Код en зарезервирован.")
    translations = recipe["translations"]
    if type(translations) is not dict or not translations:
        raise ValueError("Нужен непустой словарь переводов.")
    for key, text in translations.items():
        if not re.fullmatch("[0-9a-f]{16}", key):
            raise ValueError("Ключ перевода должен состоять из 16 символов 0–9 и a–f.")
        # Permit comparisons such as "C < 3 SD" but no rich text, invisible
        # direction controls, lone surrogates or control characters other than LF.
        if (type(text) is not str or len(text) > 4096 or not text.strip()
                or re.search(r"<\s*(?:[!?/]|[a-zA-Z][^<>]*>)", text)
                or (not text.isprintable() and any(
                    c != "\n" and not c.isprintable() and category(c) != "Zs" for c in text))):
            raise ValueError("Перевод должен содержать 1–4096 символов без разметки и управляющих знаков.")
    return recipe


GUIDE_STEPS = frozenset(("import", "roles", "intervals", "external", "internal", "method",
                         "concentrations", "qa", "results", "signals", "stability", "profiles",
                         "inclusions", "export"))


class _PassiveDocument(dict):
    """Compatibility with API 1 hosts predating a passive operation."""
    def __missing__(self, key):
        # Older wheel inspectors compare X-Ablate-Operation with
        # ",".join(document["methods"]). Never add a methods key to the JSON,
        # .get(), or membership checks used for calculation authorization.
        if key == "methods":
            return ("shell",) if "shell" in self else ("layout",) if "layout" in self else ("guide",)
        raise KeyError(key)


def _guide(recipe):
    """Read plain labels and ordered step IDs. The Shell owns all commands."""
    _fields(recipe, "title", "description", "guide")
    _validate_title(recipe)
    guide = recipe["guide"]
    _fields(guide, "steps", "scenarios")
    steps, scenarios = guide["steps"], guide["scenarios"]
    if type(steps) is not dict or not steps or steps.keys() - GUIDE_STEPS:
        raise ValueError("Укажите известные этапы гида.")
    if type(scenarios) is not list or not 1 <= len(scenarios) <= 32:
        raise ValueError("В гиде должно быть от 1 до 32 сценариев.")

    def plain(record, key, limit):
        multiline = key in ("how", "why")
        for field in (key, key + "_en"):
            text = record[field]
            if (type(text) is not str or not 1 <= len(text) <= limit or text.strip() != text
                    or "<" in text or (key == "button" and "&" in text)
                    or any(not c.isprintable() and category(c) != "Zs"
                           and not (multiline and c == "\n") for c in text)):
                raise ValueError(f"В поле {field} нужен обычный текст длиной от 1 до {limit} символов.")

    for step in steps.values():
        _fields(step, "title", "title_en", "why", "why_en", "how", "how_en", "button", "button_en")
        for key, limit in (("title", 120), ("why", 2048), ("how", 2048), ("button", 96)):
            plain(step, key, limit)
    seen = set()
    for scenario in scenarios:
        _fields(scenario, "id", "kind", "title", "title_en", "steps")
        plain(scenario, "title", 120)
        code, route = scenario["id"], scenario["steps"]
        if (type(code) is not str or not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", code) or code in seen
                or scenario["kind"] not in ("spot", "profile", "all")):
            raise ValueError("Проверьте тип измерений и уникальный идентификатор сценария гида.")
        seen.add(code)
        if (type(route) is not list or not 1 <= len(route) <= len(steps)
                or any(type(key) is not str or key not in steps for key in route)
                or len(set(route)) != len(route)):
            raise ValueError("Сценарий должен содержать известные этапы гида без повторов.")
    return _PassiveDocument(recipe)


# Passive packs may request a host-provided backend only by its bound ID.
# This table is also shipped in the offline recipe validator.
FIXED_SHELLS = {"qt": "shell-qt"}


def _shell(recipe):
    """A shell pack describes a workspace. The host owns the adapter and commands."""
    _fields(recipe, "title", "description", "shell")
    _validate_title(recipe)
    spec = recipe["shell"]
    if spec == {"backend": "plugin"} or any(spec == {"backend": k} for k in FIXED_SHELLS):
        # A fixed capability of the host, with no executable or configurable fields.
        return _PassiveDocument(recipe)
    _fields(spec, "backend", "layout", "start", "log_y", "accent")
    if (spec["backend"] != "tk" or spec["layout"] not in ("left", "right")
            or spec["start"] not in ("signal", "series") or type(spec["log_y"]) is not bool
            or type(spec["accent"]) is not str or not re.fullmatch("#[0-9a-fA-F]{6}", spec["accent"])):
        raise ValueError("Проверьте параметры оболочки Tk.")
    rgb = [int(spec["accent"][i:i+2], 16) / 255 for i in (1, 3, 5)]
    linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in rgb]
    if sum(v * w for v, w in zip(linear, (.2126, .7152, .0722))) > .183:
        raise ValueError("Выберите более тёмный цвет для белых надписей.")
    return _PassiveDocument(recipe)


def validate_shell_id(identifier, document):
    """Bind the passive shell declaration to its externally verified package name."""
    if "shell" in document and identifier in ("tk", *FIXED_SHELLS):
        raise ValueError(f"Идентификатор {identifier} зарезервирован для приложения.")
    for backend, package in FIXED_SHELLS.items():
        if (identifier == package) != (document.get("shell") == {"backend": backend}):
            raise ValueError(f"Для оболочки {backend.title()} допустим только пакет {package}.")


def _periodic(recipe):
    """Data-only reference table. Only the host constructs widgets."""
    _fields(recipe, "title", "description", "periodic", "source")
    _validate_title(recipe)
    elements = "H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og".split()
    def check(ok):
        if not ok:
            raise ValueError("Проверьте данные таблицы Менделеева.")
    from decimal import Decimal
    rows = recipe["periodic"]
    check(type(rows) is list and len(rows) == 118)
    check(type(recipe["source"]) is str and re.fullmatch(r"[a-zA-Z0-9 .-]{1,60}", recipe["source"]))
    for z, row in enumerate(rows, 1):
        check(type(row) is list and len(row) == 5 and row[0] == elements[z-1])
        _, local, english, weight, masses = row
        check(all(type(s) is str and 1 <= len(s) <= 48 and s.isalpha() for s in (local, english)))
        check(type(weight) is str and (weight == "—" or re.fullmatch(r"\d{1,3}(?:\.\d{1,9})? ± \d(?:\.\d{1,9})?", weight)))
        check(type(masses) is dict and len(masses) <= 64)
        low = high = rounding = Decimal(0)
        for mass, fraction in masses.items():
            check(re.fullmatch(r"[1-9][0-9]{0,2}", mass) and z <= int(mass) <= 400)
            check(type(fraction) is str and len(fraction) <= 48)
            if fraction.startswith("["):
                check(re.fullmatch(r"\[[01](?:\.[0-9]+)?,[01](?:\.[0-9]+)?\]", fraction))
                a, b = map(Decimal, fraction[1:-1].split(","))
                check(0 <= a <= b <= 1)
            else:
                check(re.fullmatch(r"[01](?:\.[0-9]+)?(?:\([0-9]{1,9}\))?", fraction)
                      and 0 <= Decimal(fraction.partition("(")[0]) <= 1)
                a = b = Decimal(fraction.partition("(")[0])
                if a not in (0, 1):
                    rounding += Decimal("0.5").scaleb(a.as_tuple().exponent)
            low += a
            high += b
        if masses:
            check(low - rounding <= 1 <= high + rounding)
    return recipe


def _validate(recipe):
    _fields(recipe, "title", "description", "methods")
    _validate_title(recipe)
    methods = recipe["methods"]
    if type(methods) is not dict or not methods or methods.keys() - {"background", "despike"}:
        raise ValueError("Укажите хотя бы один из методов background и despike.")
    for method, spec in methods.items():
        if type(spec) is not dict or type(spec.get("op")) is not str:
            raise ValueError("Для каждого метода нужна операция op.")
        op = spec["op"]
        if method == "background" and op in ("median", "mean"):
            _fields(spec, "op")
        elif method == "background" and op == "quantile":
            _fields(spec, "op", "p")
            if not _number(spec["p"], 0, 1):
                raise ValueError("Для квантиля укажите p от 0 до 1.")
        elif method == "despike" and op in ("median", "hampel"):
            if op == "hampel":
                _fields(spec, "op", "radius", "sigma")
                if not _number(spec["sigma"], 1, 10):
                    raise ValueError("Для фильтра Хампеля укажите sigma от 1 до 10.")
            else:
                _fields(spec, "op", "radius")
            if type(spec["radius"]) is not int or not 1 <= spec["radius"] <= 15:
                raise ValueError("Радиус окна должен быть целым числом от 1 до 15.")
        else:
            raise ValueError("Операция недоступна для выбранного метода.")
    return recipe


def parse(raw_bytes: bytes) -> dict:
    """Validate one UTF-8 document without running any operation."""
    data = _decode(raw_bytes, MAX_LANGUAGE_BYTES)
    if type(data) is dict and "guide" in data:
        if len(raw_bytes) > MAX_GUIDE_BYTES:
            raise ValueError("Пакет гида превышает допустимый размер 128 КиБ.")
        return _guide(data)
    if type(data) is dict and "periodic" in data:
        return _periodic(data)
    if type(data) is dict and "language" in data:
        return _language(data)
    if len(raw_bytes) > MAX_RECIPE_BYTES:
        raise ValueError("Рецепт превышает допустимый размер 16 КиБ.")
    if type(data) is dict and "shell" in data:
        return _shell(data)
    if type(data) is dict and "layout" in data:
        _fields(data, "title", "description", "layout")
        _validate_title(data)
        if __package__:
            from .ui_schema import validate_layout
        else:
            from ui_schema import validate_layout
        validate_layout(data["layout"])
        return _PassiveDocument(data)
    return _validate(data)


def _background(spec, values):
    if spec["op"] == "mean":
        return fmean(values)
    if spec["op"] == "median":
        return float(median(values))
    ordered = sorted(values)
    position = spec["p"] * (len(values) - 1)
    index = int(position)
    fraction = position - index
    if not fraction:
        return ordered[index]
    return ordered[index] * (1 - fraction) + ordered[index + 1] * fraction


def _despike(spec, values):
    # Full symmetric windows only. Every window uses the unmodified input.
    radius = spec["radius"]
    output = values.copy()
    for index in range(radius, len(values) - radius):
        sample = values[index - radius:index + radius + 1]
        center = median(sample)
        if spec["op"] == "hampel":
            mad = median(abs(v - center) for v in sample)
            # Zero MAD gives no usable scale. Preserve sparse counting events.
            if mad == 0 or abs(values[index] - center) <= spec["sigma"] * 1.4826 * mad:
                continue
        output[index] = center
    return output


def calculate(recipe: dict, method: str, values: list[float]) -> float | list[float]:
    """Use a background window or one contiguous signal interval, never the project."""
    methods = _validate(recipe)["methods"]
    if type(method) is not str or method not in methods:
        raise ValueError("Этот метод не заявлен в рецепте.")
    if (type(values) is not list or not values
            or any(type(v) not in (int, float) or not -10**30 < v < 10**30 for v in values)):
        raise ValueError("Нужен непустой список конечных отсчётов CPS по модулю меньше 10³⁰.")
    data = [float(v) for v in values]
    if any(abs(v) >= 1e30 for v in data):
        raise ValueError("После округления значение CPS вышло за допустимые границы.")
    if method == "background":
        # Roundoff in a sum or interpolation must not leave the observed range.
        estimate = _background(methods[method], data)
        return min(max(data), max(min(data), estimate))
    return _despike(methods[method], data)


def _main():
    try:
        request = _decode(sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1), MAX_REQUEST_BYTES)
        _fields(request, "recipe", "method", "values")
        result = calculate(request["recipe"], request["method"], request["values"])
        sys.stdout.buffer.write(json.dumps(result, allow_nan=False, separators=(",", ":")).encode("ascii"))
    except ValueError as exc:
        sys.stderr.buffer.write((str(exc) + "\n").encode("utf-8"))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
