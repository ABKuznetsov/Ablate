"""Shared workspace display preferences, independent of the scientific project."""
import json
from math import isfinite
import re

TITLE = ("Настройки осей и линий…", "Axes and lines…")
X_STEP = ("Шаг делений X · Авто, если пусто", "X tick interval · Blank for auto")
Y_FORMAT = ("Числа на оси Y", "Y-axis number format")
COLORS = ("Цвет линии канала", "Channel line colour")
FORMATS = {"power": "×10ⁿ", "exponent": "E"}


def _path():
    from .shell_plugins import _profile
    return _profile() / "graph_options.json"


def validate(step, notation, colours):
    try:
        step = float(str(step).strip().replace(",", ".")) if step is not None and str(step).strip() else None
    except ValueError:
        raise ValueError("Введите положительный шаг оси X или оставьте поле пустым.") from None
    if step is not None and (not isfinite(step) or not 1e-20 <= step <= 1e25):
        raise ValueError("Введите положительный шаг оси X или оставьте поле пустым.")
    if notation not in FORMATS or type(colours) is not dict or any(
            type(v) is not str or not re.fullmatch(r"#[0-9A-Fa-f]{6}", v) for v in colours.values()):
        raise ValueError("Выберите формат оси Y и цвет #RRGGBB.")
    return dict(x_step=step, y_notation=notation, colors={k:v.lower() for k, v in colours.items()})


def load():
    try:
        obj = json.loads(_path().read_text(encoding="utf-8"))
        return validate(obj["x_step"], obj["y_notation"], obj["colors"])
    except (ValueError, KeyError, TypeError, OSError):
        return validate(None, "power", {})


def save(step, notation, colours):
    from .file_io import write_file
    options = validate(step, notation, colours)
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_file(path, (json.dumps(options, ensure_ascii=False, indent=2)+"\n").encode("utf-8"))
    return options


def palette(keys, defaults, overrides):
    return {key: overrides.get(key, defaults[i % len(defaults)]) for i, key in enumerate(keys)}

