"""Static inventory, including methods. Run from the repository root."""
import ast, csv, hashlib, zipfile, re
from collections import defaultdict, Counter
from pathlib import Path

version, digest = Path("vendor/core-bundled.txt").read_text().split()
wheel = Path(f"vendor/scientific_core-{version}-py3-none-any.whl")
assert hashlib.sha256(wheel.read_bytes()).hexdigest() == digest
out = Path("docs/core-audit")
out.mkdir(exist_ok=True)
types = (ast.FunctionDef, ast.AsyncFunctionDef)
def scan(path, data):
    tree = ast.parse(data, filename=path)
    calls = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("scientific_core"):
            calls.add(node.module)
        if isinstance(node, ast.Import):
            calls.update(i.name for i in node.names if i.name.startswith('scientific_core'))
    defs = []
    for node in ast.walk(tree):
        if not isinstance(node, types):
            continue
        body = node.body
        if ast.get_docstring(node) is not None:
            body = body[1:]
        text = ast.dump(ast.Module(body=body,type_ignores=[]))
        normalized = re.sub(r"(id|arg)='[^']+'", r"\1='_'", text)
        defs.append((path, node.lineno, node.name, node.end_lineno-node.lineno+1,
                     hashlib.sha256(text.encode()).digest(),hashlib.sha256(normalized.encode()).digest()))
    return defs,sorted(calls)

core = []
with zipfile.ZipFile(wheel) as z:
    for f in sorted(z.namelist()):
        if f.endswith(".py"):
            core.extend(scan(f, z.read(f))[0])
indexes = [defaultdict(list) for _ in range(3)]
for f,line,name,size,key,norm in core:
    for idx,val in zip(indexes,(key,norm,name)):
        idx[val].append(f"{f}:{line} {name}")
def inputs():
    for path in sorted(Path(".").rglob("*.py")):
        if path.parts[0] in ("dist","build","tests","vendor",".git","__pycache__") or path.name=="audit_core.py":
            continue
        yield str(path),path.read_bytes()
    for path in sorted(Path("desktop_plugins").rglob("*.sciplugin")):
        with zipfile.ZipFile(path) as plugin:
            for name in plugin.namelist():
                if name.endswith(".py"):
                    yield str(path)+"!"+name,plugin.read(name)

counts=Counter()
files=0
with (out/"functions.csv").open("w",encoding="utf-8-sig") as file, (out/"modules.csv").open("w",encoding="utf-8-sig") as modules:
    detail, summary=csv.writer(file),csv.writer(modules)
    detail.writerow(["Файл","Строка","Функция","Строк кода","Сходство","Кандидаты в Core"])
    summary.writerow(["Файл","Функций","Импорт Core","Сходные тела от 4 строк","Только имя"])
    for path,data in inputs():
        rows,imports=scan(path,data)
        files+=1
        stats=Counter()
        for f,line,name,size,key,norm in rows:
            mode,matches=next(((label,idx[val]) for label,idx,val in zip(("Тело","Структура","Имя"),indexes,(key,norm,name)) if val in idx),("Нет",[]))
            stats[mode]+=1
            if size>=4 and mode in ("Тело","Структура"): stats["long"]+=1
            detail.writerow([f,line,name,size,mode," | ".join(matches)])
        summary.writerow([path,len(rows),", ".join(imports),stats["long"],stats["Имя"]])
        counts.update(stats)
print(files,len(core),counts)
