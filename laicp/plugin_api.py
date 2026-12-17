"""Ablate Plugin API 1. A recipe contains data, never Python code."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import laicp
from . import components
from .public import encode
from .recipes import MAX_REQUEST_BYTES


API_VERSION = 1
# Only the trusted host and its hash-pinned Shell are on the application path.
# In particular, never put the plugin wheel or its directory on sys.path.
_WORKER = """
import runpy, sys
sys.path.insert(0, sys.argv[1])
runpy.run_module("laicp.recipes", run_name="__main__")
"""


def _number(value):
    return type(value) in (int, float) and abs(value) < 1e30


def _invoke(payload, timeout):
    root = Path(laicp.__file__).resolve().parents[1]
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        exe = exe.with_name("python.exe")
    command = [str(exe), "-I", "-B", "-S", "-c", _WORKER, str(root)]
    try:
        with tempfile.TemporaryDirectory(prefix="AblateRecipe-") as work:
            process = subprocess.run(command, cwd=work, input=payload, capture_output=True,
                                     timeout=timeout, check=True,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            result = json.loads(process.stdout)
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"Расчёт рецепта не завершился за {timeout} с.") from exc
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError) as exc:
        raise ValueError("Не удалось выполнить числовой рецепт.") from exc
    request = json.loads(payload)
    if request["method"] == "background":
        valid = _number(result)
    else:
        valid = (isinstance(result, list) and len(result) == len(request["values"])
                 and all(_number(value) for value in result))
    if not valid:
        raise ValueError("Результат не соответствует выбранному этапу обработки.")
    return encode(result)


def _calculate(key, version, digest, recipe, method, values, timeout):
    from .execution import execute
    if type(method) is not str or method not in recipe.get("methods", {}):
        raise ValueError("Этот этап не заявлен в числовом рецепте.")
    if type(timeout) is not int or not 1 <= timeout <= 120:
        raise ValueError("Укажите время расчёта от 1 до 120 с.")
    if type(values) is not list or not values or not all(_number(x) for x in values):
        raise ValueError("Для расчёта нужен непустой список конечных чисел CPS.")
    request = encode(dict(recipe=recipe, method=method, values=values))
    if len(request) > MAX_REQUEST_BYTES:
        raise ValueError("Передано слишком много отсчётов для одного расчёта.")
    params = dict(plugin=key[7:], version=version, sha256=digest, api=API_VERSION)
    output, checkpoint = execute("laicp.plugin." + method, request, params,
                                 lambda data, options: _invoke(data, timeout))
    return json.loads(output), checkpoint


def _selected(key, expected):
    pin = components.state(key).selected
    if pin != expected:
        raise ValueError("Сменилась версия плагина. Проверьте разрешения.")
    return pin


def stage(key, method, values, timeout, expected):
    """Run one authorized stage on an already limited, single-channel CPS list."""
    pin = _selected(key, expected)
    path = components.folder(key) / components.filename(key, pin.version)
    recipe = components.recipe(key, path, pin.sha256)
    return _calculate(key, pin.version, pin.sha256, recipe, method, values, timeout)


def probe_plugin(path, digest):
    """A static compatibility check. No operation runs at installation time."""
    components.recipe(components.plugin_key(path), path, digest)


def snapshot(analysis, index, channel):
    """Host-side data for a comparison table. This snapshot never goes to the worker."""
    from .masks import with_gaps
    trace = analysis.trace(index)
    item = analysis.items[index]
    if item.get("unmarked"):
        raise ValueError("Сначала задайте фон и сигнал.")
    return encode(dict(api=API_VERSION, operation="background", channel=channel,
                       time_s=trace["time"], cps=with_gaps(item, channel, trace["channels"][channel]),
                       background=item["bg"], signal=item["signal"]))


def evaluate(path, digest, payload, timeout=30):
    """Expand a scalar background in the host, retaining only the window in provenance."""
    key = components.plugin_key(path)
    recipe = components.recipe(key, path, digest)
    version = path.name.removeprefix(components.module_name(key) + "-").removesuffix("-py3-none-any.whl")
    try:
        data = json.loads(payload)
        first, last = data["background"]
        raw = data["cps"]
        if (data["api"] != API_VERSION or data["operation"] != "background"
                or type(raw) is not list or len(raw) != len(data["time_s"])
                or type(first) is not int or type(last) is not int or not 0 <= first <= last < len(raw)):
            raise ValueError
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        raise ValueError("Проверьте канал и интервал фона.") from exc
    level, checkpoint = _calculate(key, version, digest, recipe, "background", raw[first:last + 1], timeout)
    return encode({"background_cps": [level] * len(raw)}), checkpoint


def compare(key, payload, baseline, timeout=30, expected=None):
    pin = components.state(key).selected if expected is None else _selected(key, expected)
    path = components.folder(key) / components.filename(key, pin.version)
    result, checkpoint = evaluate(path, pin.sha256, payload, timeout)
    bg = json.loads(result)["background_cps"]
    data = json.loads(payload)
    lo, hi = data["signal"]
    raw = data["cps"]
    rows = [(t, x, standard if x is not None else None, x - fitted if x is not None else None, fitted)
            for t, x, standard, fitted
            in zip(data["time_s"], raw, baseline, bg, strict=True)]
    return dict(rows=rows, checkpoint=checkpoint, version=pin.version, sha256=pin.sha256,
                channel=data["channel"], signal=(lo, hi))
