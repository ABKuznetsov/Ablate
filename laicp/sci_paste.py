"""Static preparation of an editable Python method. No import or execution of the source."""
import ast
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from textwrap import dedent

from . import sci_package as pkg


def templates():
    from . import sci_contracts
    choices = {
        "mean": dict(title="Средний фон", method="background", scope="background",
                     code="def calculate(cps):\n    return sum(cps) / len(cps)\n",
                     input=dict(time_s=[0, 1, 2], cps=[4, 5, 9], background=[0, 2]), expected=6),
        "median": dict(title="Медиана фона", method="background", scope="background",
                       code="from statistics import median\n\n\ndef calculate(cps):\n    return median(cps)\n",
                       input=dict(time_s=[0, 1, 2], cps=[4, 5, 9], background=[0, 2]), expected=5),
        "line": dict(title="Линейный фон по краям интервала", method="background", scope="trace",
                     code=("def calculate(cps, time_s, background):\n"
                           "    i, j = background\n"
                           "    slope = (cps[j] - cps[i]) / (time_s[j] - time_s[i])\n"
                           "    return [cps[i] + slope * (t - time_s[i]) for t in time_s]\n"),
                     input=dict(time_s=[0, 1, 2, 4], cps=[3, 5, 7, 94], background=[0, 2]),
                     expected=[3, 5, 7, 11]),
        "spikes": dict(title="Фильтр одиночных всплесков", method="despike", scope="trace",
                       code=("def calculate(cps, parameters):\n"
                             "    result = cps.copy()\n"
                             "    for i in range(1, len(cps) - 1):\n"
                             "        left, right = cps[i - 1], cps[i + 1]\n"
                             "        if cps[i] - max(left, right) > parameters['delta']:\n"
                             "            result[i] = (left + right) / 2\n"
                             "    return result\n"),
                       parameters={"delta": dict(label="Превышение, CPS", min=0, max=1e6, default=5)},
                       input=dict(time_s=[0, 1, 2, 3], cps=[2, 12, 4, 5]), expected=[2, 3, 4, 5]),
    }
    # Keep default units identical to the examples in the offline SDK.
    sdk = sci_contracts.starter_files()
    for method, (title, scope, shape) in sci_contracts.CONTRACTS.items():
        manifest = pkg.decode(sdk[f"contracts/{method}/manifest.json"].encode())
        choices[method] = dict(sci_contracts.example(method), title=title, method=method, scope=scope,
                               units=manifest["passport"]["units"], output=shape)
    return choices


def source(text):
    """Accept bare Python or a single fenced Python reply, never merge blocks."""
    pkg.require(isinstance(text, str) and len(text.encode("utf-8")) <= 128 * 1024,
                "Размер кода ограничен 128 КиБ.")
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    marks = [i for i, line in enumerate(lines) if line.strip().startswith("```")]
    if marks:
        pkg.require(len(marks) == 2 and lines[marks[0]].strip().lower()[3:].strip() in ("", "python", "py", "python3")
                    and lines[marks[1]].strip() == "```",
                    "Вставьте один блок Python или чистый код.")
        lines = lines[marks[0]+1:marks[1]]
    code = dedent("\n".join(lines)).strip("\n") + "\n"
    pkg.require(code.strip(), "Вставьте код Python.")
    for line in code.splitlines()[:2]:
        match = re.match(r"^\s*#.*?coding[:=]\s*([-\w.]+)", line)
        pkg.require(not match or match[1].lower().replace("-", "") == "utf8", "Используйте кодировку UTF-8.")
    return code


def runtime(text, method, standalone=False):
    code = source(text)
    try:
        tree = ast.parse(code, "main.py")
    except SyntaxError as exc:
        raise ValueError(f"Python · {exc.lineno or 1}:{exc.offset or 1} · {exc.msg}") from exc
    except (RecursionError, OverflowError) as exc:
        raise ValueError("Слишком сложное выражение Python.") from exc
    if standalone:
        return code.encode()
    funcs = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
    pkg.require(sum(f.name == "calculate" for f in funcs) <= 1, "Оставьте одну функцию calculate.")
    fn = next((node for node in funcs if node.name == "calculate"), funcs[0] if len(funcs) == 1 else None)
    pkg.require(fn is not None, "Добавьте функцию calculate или выберите готовый модуль с JSON.")
    pkg.require(all(isinstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.Assign, ast.AnnAssign))
                    or (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))
                    for node in tree.body), "Вне функции оставьте импорты и определения. Для сценария выберите режим JSON.")
    args = fn.args
    pkg.require(not (args.vararg or args.kwarg or args.kwonlyargs or fn.decorator_list)
                and (args.args or args.posonlyargs), "Для функции нужны обычные позиционные аргументы.")
    allowed = {"request": "_req", "data": "_req['input']", "parameters": "_req['parameters']"}
    if method in ("background", "despike"):
        allowed.update(cps="_req['input']['cps']", time_s="_req['input']['time_s']")
    if method == "background":
        allowed["background"] = "_req['input']['background']"
    names = [a.arg for a in (*args.posonlyargs, *args.args)]
    pkg.require(all(name in allowed for name in names), "Допустимые аргументы функции · " + ", ".join(allowed))
    call = fn.name + "(" + ", ".join(allowed[arg] for arg in names) + ")"
    wrapper = f"""
if __name__ == "__main__":
    import json as _json
    import sys as _sys
    _req = _json.loads(_sys.stdin.buffer.read())
    _value = {call}
    if not isinstance(_value, dict) or "status" not in _value:
        _value = dict(status="ok", result=_value, diagnostics=[],
                      algorithm_version=_req["algorithm_version"])
    _sys.stdout.buffer.write(_json.dumps(_value, allow_nan=False).encode("utf-8"))
"""
    return (code + wrapper).encode()


def permissions(template):
    from . import sci_contracts
    method = template["method"]
    if method in sci_contracts.CONTRACTS:
        return list(sci_contracts.permissions(method))
    rights = ["method." + method, "data." + template["scope"]]
    if method == "background" and template["scope"] == "trace":
        rights.append("data.background")
    return rights + ["ui.menu", "ui.button", "project.apply", "export.csv"]


def prepare(template, text, *, identifier, version, title, author, organization, purpose, limitations,
            license_type, license_text, definitions, controls, standalone=False, requires_license=False,
            units=None):
    """Return all unsigned archive members, validated by the host's own contract."""
    method = template["method"]
    entry = runtime(text, method, standalone)
    pkg.require(pkg.valid_id(identifier), "ID должен начинаться с латинской буквы. Допустимы a–z, цифры и дефис.")
    pkg.require(license_text.strip(), "Укажите условия лицензии.")
    pkg.require(author and purpose and limitations, "Укажите автора, назначение и ограничения метода.")
    pkg.require(type(definitions) is dict and all(type(v) is dict for v in definitions.values()),
                "В параметрах нужен объект JSON.")
    params = {k: {key: value for key, value in v.items() if key != "label"} for k, v in definitions.items()}
    ui = {k: v.get("label", k) for k, v in definitions.items()}
    defaults = pkg.parameters(params)
    examples = []
    for case in controls if isinstance(controls, list) else [controls]:
        pkg.require(isinstance(case, dict) and {"input", "expected"} <= case.keys(),
                    "Для контроля укажите input и expected.")
        examples.append(dict(dict(name=f"Test {len(examples)+1}", parameters=defaults, atol=1e-9), **case))
    first = examples[0] if examples else {}
    inputs = first.get("input")
    pkg.require(isinstance(inputs, dict), "Проверьте входные данные контрольного примера.")
    passport = dict(author=author, organization=organization or "—", purpose=purpose,
                    inputs=", ".join(inputs), outputs=template.get("output", method),
                    units=template.get("units", "CPS") if units is None else units,
                    applicability=template["scope"], limitations=limitations, algorithm_version=version)
    manifest = dict(format="ablate.scientific/1", id=identifier, title=title, version=version,
                    passport=passport, execution="python", distribution="open", platform="win-x64",
                    license=license_type, requires_license=requires_license,
                    method=method, scope=template["scope"], permissions=permissions(template))
    files = {"manifest.json": pkg.encode(manifest), "parameters.json": pkg.encode(params),
             "ui.json": pkg.encode(ui), "validation/examples.json": pkg.encode(examples),
             "LICENSE": license_text.encode(), "runtime/main.py": entry,
             "README.md": f"# {title}\n\n{purpose}\n\n{limitations}\n\n{author}\n".encode()}
    pkg._validate(files)
    return files


def sign_and_save(files, key, path):
    """Called only after the user has chosen a key and confirmed signing."""
    path = Path(path)
    pkg.require(path.suffix.lower() == ".sciplugin", "Укажите файл .sciplugin.")
    if path.exists() or path.is_symlink():
        raise FileExistsError(path)
    pkg._validate(files)
    with TemporaryDirectory(prefix="AblateMethod-") as root:
        for name, data in files.items():
            dest = Path(root) / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        blob = pkg.build(Path(root), key)
    obj = pkg.parse(blob)
    with path.open("xb") as stream:
        stream.write(blob)
    return obj
