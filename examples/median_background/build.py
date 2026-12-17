"""Use the trusted recipe parser from the checkout. The SDK embeds it directly."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "laicp"))
try:
    from recipes import MAX_LANGUAGE_BYTES, parse
finally:
    sys.path.pop(0)

# SDK standalone builder
import argparse
from base64 import urlsafe_b64encode
from hashlib import sha256
from pathlib import Path
import re
from zipfile import ZipFile, ZipInfo


VERSION = "1.0.0"
PLUGIN_API = 1
STABLE = r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}"


def check_id(identifier, version):
    if (len(identifier) > 48 or not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", identifier)
            or re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", identifier)
            or not re.fullmatch(STABLE, version)):
        raise ValueError("Проверьте идентификатор и версию расширения.")


def build(out: Path, identifier="median-bg", version=VERSION, requires=(), folder=None) -> Path:
    """Write a new wheel in the requested output directory."""
    check_id(identifier, version)
    seen = {identifier}
    for spec in requires:
        dep, _, minimum = spec.partition(">=")
        check_id(dep, minimum)
        if dep in seen:
            raise ValueError("Повторная зависимость или ссылка на себя.")
        seen.add(dep)
    module = "ablate_plugin_" + identifier.replace("-", "_")
    source = (folder or Path(__file__).parent) / (module + ".json")
    if source.is_symlink() or not source.is_file() or source.stat().st_size > MAX_LANGUAGE_BYTES:
        raise ValueError("Нужен файл JSON до 16 КиБ для рецепта или до 1 МиБ для языка.")
    with source.open("rb") as stream:
        recipe = stream.read(MAX_LANGUAGE_BYTES + 1)
    document = parse(recipe)
    methods = "periodic" if "periodic" in document else ("language" if "language" in document else ",".join(document["methods"]))
    stem = f"{module}-{version}"
    info = stem + ".dist-info/"
    metadata = (f"Metadata-Version: 2.4\nName: {module.replace('_', '-')}\nVersion: {version}\n"
                "Requires-Python: >=3.15,<3.16\nX-Ablate-API: 1\n"
                f"X-Ablate-Plugin-API: {PLUGIN_API}\nX-Ablate-Operation: {methods}\n")
    metadata += "".join(f"X-Ablate-Requires-Plugin: {spec}\n" for spec in requires) + "\n"
    files = {
        source.name: recipe,
        info + "METADATA": metadata.encode("ascii"),
        info + "WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n\n",
    }
    rows = []
    for name, body in files.items():
        digest = urlsafe_b64encode(sha256(body).digest()).rstrip(b"=").decode("ascii")
        rows.append(f"{name},sha256={digest},{len(body)}\n")
    record = info + "RECORD"
    files[record] = ("".join(rows) + record + ",,\n").encode("ascii")

    out.mkdir(parents=True, exist_ok=True)
    target = out / (stem + "-py3-none-any.whl")
    with ZipFile(target, "x") as archive:
        for name, body in files.items():
            entry = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, body)
    return target


def main(default="median-bg", folder=None):
    parser = argparse.ArgumentParser(description="Собрать плагин Ablate из рецепта или словаря переводов JSON.")
    parser.add_argument("--id", default=default, help="Идентификатор рецепта")
    parser.add_argument("--version", default=VERSION, help="Версия X.Y.Z")
    parser.add_argument("--requires-plugin", action="append", default=[], help="Зависимость вида plugin-id>=1.2.3")
    parser.add_argument("--out", type=Path, required=True, help="Каталог для нового файла wheel")
    args = parser.parse_args()
    try:
        wheel = build(args.out, args.id, args.version, args.requires_plugin, folder)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(wheel)
    print("SHA-256", sha256(wheel.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
