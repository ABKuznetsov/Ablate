"""Scientific Plugin v1. Untrusted packages are read as bounded data, never imported."""
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import stat
from urllib.parse import urlsplit
from zipfile import ZipFile, ZipInfo, BadZipFile, ZIP_STORED, ZIP_DEFLATED
import zlib

if __package__:
    from . import sci_trust as trust, sci_contracts as contracts
else:
    import sci_trust as trust
    import sci_contracts as contracts

MAX_PACKAGE = 32 << 20
MAX_MESSAGE = 16 << 20
ENTRY = {"python": "runtime/main.py", "native": "runtime/main.exe", "remote": "runtime/service.json"}
FILES = ("manifest.json", "parameters.json", "ui.json", "validation/examples.json", "LICENSE", "README.md")
PASSPORT = {"author", "organization", "purpose", "inputs", "outputs", "units", "applicability",
            "limitations", "algorithm_version"}
TYPES = ("free", "academic", "commercial", "node-locked", "laboratory", "trial", "perpetual", "subscription")
IDENT = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}")


def require(ok, message="Недопустимый контракт .sciplugin."):
    if not ok:
        raise ValueError(message)


def valid_id(name):
    return (type(name) is str and 1 <= len(name) <= 48 and IDENT.fullmatch(name)
            and not re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", name))


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def _pairs(entries):
    data = dict(entries)
    require(len(entries) == len(data), "Повторяющийся ключ JSON.")
    return data


def decode(raw):
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_pairs)
        encode(data)  # No non-finite numbers or unpaired surrogates.
        return data
    except (ValueError, RecursionError, OverflowError) as exc:
        raise ValueError("Повреждён JSON научного пакета.") from exc


def number(x):
    return type(x) in (float, int) and abs(x) < 1e30


def text(s, limit=512):
    return type(s) is str and 0 < len(s) <= limit and s.isprintable() and s.strip() and "<" not in s


def validate_manifest(m):
    fields = {"format", "id", "version", "title", "method", "scope", "execution", "platform",
              "distribution", "license", "requires_license", "passport", "permissions"}
    require(type(m) is dict and m.keys() == fields and m["format"] == "ablate.scientific/1",
            "Нужен манифест ablate.scientific/1.")
    require(valid_id(m["id"]) and type(m["version"]) is str and VERSION.fullmatch(m["version"])
            and text(m["title"], 100), "Проверьте id, версию и название метода.")
    kind = m["execution"]
    require(type(kind) is str and kind in ENTRY and m["platform"] == ("https" if kind == "remote" else "win-x64"))
    require(m["distribution"] in {"python": ("open",), "native": ("compiled", "protected"),
                                  "remote": ("remote",)}[kind])
    require(type(m["requires_license"]) is bool and m["license"] in TYPES)
    if m["distribution"] == "protected" or m["license"] in ("subscription", "trial", "node-locked"):
        require(m["requires_license"], "Для этой модели требуется подписанная лицензия.")
    method = m["method"]
    require(type(method) is str)
    if method in contracts.CONTRACTS:
        require(m["scope"] == contracts.CONTRACTS[method][1] and kind != "remote",
                "Для многоканального метода требуется локальное исполнение и соответствующий доступ.")
    else:
        require(method in ("background", "despike") and m["scope"] in ("background", "trace")
                and (method == "background" or m["scope"] == "trace"))
    needed = {"method." + method, "data." + m["scope"]}
    if method == "background":
        needed.add("data.background")
    if kind == "remote":
        needed.add("network.send")
    rights = m["permissions"]
    require(type(rights) is list and all(type(r) is str for r in rights)
            and len(set(rights)) == len(rights) and needed <= set(rights)
            and set(rights) <= needed | {"project.apply", "export.csv", "ui.menu", "ui.button"},
            "Разрешения не соответствуют входам и типу исполнения.")
    if "ui.button" in rights:
        require("ui.menu" in rights, "Кнопка плагина требует разрешения на команду меню.")
    if method in contracts.CONTRACTS:
        require(set(rights) <= set(contracts.permissions(method)))
    p = m["passport"]
    require(type(p) is dict and PASSPORT <= p.keys() <= PASSPORT | {"publication"}
            and all(text(v, 1200) for v in p.values()) and len(p["algorithm_version"]) <= 64,
            "Нужен полный научный паспорт метода.")
    return m


def parameters(spec, supplied=None):
    require(type(spec) is dict and len(spec) <= 32)
    require(supplied is None or type(supplied) is dict and supplied.keys() == spec.keys())
    result = {}
    for key, s in spec.items():
        require(type(key) is str and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,39}", key)
                and type(s) is dict and "default" in s)
        v = s["default"] if supplied is None else supplied[key]
        if s.get("type") == "bool":
            require(s.keys() == {"type", "default"} and type(s["default"]) is type(v) is bool)
        elif s.get("type") == "choice":
            choices = s.get("choices")
            require(s.keys() == {"type", "default", "choices"} and type(choices) is list
                    and 2 <= len(choices) <= 64 and all(text(x, 90) for x in choices)
                    and len(choices) == len(set(choices)) and s["default"] in choices and v in choices)
        else:
            require(s.keys() == {"min", "max", "default"} and all(number(x) for x in s.values()))
            require(number(v) and s["min"] <= s["default"] <= s["max"] and s["min"] <= v <= s["max"],
                    "Проверьте диапазон параметра " + key)
        result[key] = v
    return result


def endpoint(data):
    service = decode(data)
    require(type(service) is dict and service.keys() == {"url"} and text(service["url"], 400))
    url = service["url"]
    require(re.fullmatch(r"https://[a-z0-9.-]+/[a-zA-Z0-9._~/-]*", url),
            "Нужен адрес HTTPS без пароля, параметров и переадресации.")
    host = urlsplit(url).hostname
    require(host and "." in host and len(host) <= 253 and not host.endswith(".local")
            and all(re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", s) for s in host.split(".")))
    return url


def validate_input(m, data, limit=1_000_000):
    if m["method"] in contracts.CONTRACTS:
        return contracts.validate_input(m["method"], data, limit)
    require(type(data) is dict and data.keys() == ({"time_s", "cps", "background"} if m["method"] == "background"
                                                  else {"time_s", "cps"}))
    t, y = data["time_s"], data["cps"]
    require(type(t) is list and type(y) is list and 2 <= len(t) == len(y) <= limit
            and all(number(v) for v in y) and all(number(v) for v in t)
            and all(a < b for a, b in zip(t, t[1:])), "Проверьте время и интенсивности входного сигнала.")
    if "background" in data:
        bg = data["background"]
        require(type(bg) is list and len(bg) == 2 and all(type(i) is int for i in bg)
                and 0 <= bg[0] < bg[1] < len(y) and (m["scope"] == "trace" or bg == [0, len(y)-1]))
    return len(y)


def result_values(m, result, n):
    if number(result):
        require(m["method"] == "background", "Для фильтра нужен массив CPS.")
        return [result] * n
    require(m["scope"] == "trace" and type(result) is list and len(result) == n
            and all(number(v) for v in result), "Плагин вернул некорректный результат или длину ряда.")
    return result


def validate_files(files):
    """Validate scientific sources and fixtures without loading their runtime."""
    require(set(FILES) <= files.keys(), "Неполный комплект файлов .sciplugin.")
    m = validate_manifest(decode(files["manifest.json"]))
    entry = ENTRY[m["execution"]]
    require(files.keys() == set(FILES) | {entry}, "Неизвестный или отсутствующий файл в пакете.")
    for name, blob in files.items():
        require(0 < len(blob) <= (MAX_PACKAGE if name == entry else 512 << 10))
    for name in ("README.md", "LICENSE"):
        require(files[name].decode("utf-8-sig").strip())
    spec, ui = decode(files["parameters.json"]), decode(files["ui.json"])
    parameters(spec)
    require(type(ui) is dict and ui.keys() == spec.keys() and all(text(v, 90) for v in ui.values()),
            "Для каждого параметра укажите подпись в ui.json.")
    examples = decode(files["validation/examples.json"])
    require(type(examples) is list and 1 <= len(examples) <= 8, "Нужен хотя бы один контрольный пример.")
    for case in examples:
        require(type(case) is dict and case.keys() == {"name", "input", "parameters", "expected", "atol"}
                and text(case["name"], 100) and number(case["atol"]) and case["atol"] >= 0)
        require(type(case["parameters"]) is dict)
        parameters(spec, case["parameters"])
        n = validate_input(m, case["input"], 4096)
        if m["method"] in contracts.CONTRACTS:
            contracts.validate_result(m["method"], case["expected"], case["input"])
        else:
            result_values(m, case["expected"], n)
    runtime = files[entry]
    if m["execution"] == "native":
        p = int.from_bytes(runtime[60:64], "little")
        require(runtime.startswith(b"MZ") and runtime[p:p+6] == b"PE\x00\x00\x64\x86",
                "Требуется самостоятельный исполняемый файл Windows x64.")
    elif m["execution"] == "python":
        require(runtime.decode("utf-8-sig").strip())
    else:
        endpoint(runtime)
    return m, spec, ui, examples, runtime


def digest(data):
    return sha256(data).hexdigest()


def signed_bytes(files):
    return encode({path: digest(data) for path, data in files.items()})


@dataclass(frozen=True)
class Package:
    manifest: dict
    parameters: dict
    ui: dict
    examples: list
    runtime: bytes
    public: str
    sha256: str

    @property
    def version(self):
        return self.manifest["version"]

    @property
    def fingerprint(self):
        return trust.fingerprint(self.public)

    @property
    def url(self):
        return endpoint(self.runtime) if self.manifest["execution"] == "remote" else ""


def parse(blob):
    require(type(blob) is bytes and 0 < len(blob) <= MAX_PACKAGE, "Размер пакета должен быть не более 32 МиБ.")
    files = {}
    try:
        with ZipFile(BytesIO(blob)) as archive:
            require(len(archive.infolist()) == len(FILES)+2)
            total = 0
            for z in archive.infolist():
                name = z.orig_filename
                total += z.file_size
                require(name == z.filename and name in (*FILES, *ENTRY.values(), "signature.sig")
                        and name not in files and total <= MAX_PACKAGE and not z.flag_bits & 1
                        and z.compress_type in (ZIP_STORED, ZIP_DEFLATED)
                        and stat.S_IFMT(z.external_attr >> 16) in (0, stat.S_IFREG),
                        "Недопустимое содержимое .sciplugin.")
                files[name] = archive.read(z)
    except (BadZipFile, OSError, EOFError, RuntimeError, NotImplementedError, zlib.error, OverflowError) as exc:
        raise ValueError("Не удалось прочитать пакет .sciplugin.") from exc
    sig = files.pop("signature.sig", b"")
    require(0 < len(sig) <= 4096, "Отсутствует подпись автора.")
    public = trust.verify(signed_bytes(files), sig)
    return Package(*validate_files(files), public, digest(blob))


def read(path):
    with Path(path).open("rb") as stream:
        return stream.read(MAX_PACKAGE + 1)


def build(folder, private_key, *, manifest=None):
    """Package only contract files and the declared runtime, never the source tree."""
    folder, private_key = Path(folder).resolve(), Path(private_key).resolve()
    require(not private_key.is_relative_to(folder), "Поместите закрытый ключ вне папки пакета.")
    m = validate_manifest(decode(read(folder / "manifest.json")) if manifest is None else manifest)
    files = {}
    for name in (*FILES, ENTRY[m["execution"]]):
        path = folder / name
        require(path.resolve() == path and path.is_file() and not path.samefile(private_key))
        files[name] = encode(m) if manifest is not None and name == "manifest.json" else read(path)
        require(sum(map(len, files.values())) <= MAX_PACKAGE)
    validate_files(files)
    files["signature.sig"] = trust.sign(signed_bytes(files), private_key)
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name, data in sorted(files.items()):
            entry = ZipInfo(name)
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)
    blob = buffer.getvalue()
    parse(blob)
    return blob
