"""Rebuild the data-only Russian plugin using the same builder as third parties."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.5.0"


def main():
    sys.path.insert(0, str(ROOT))
    from examples.median_background.build import build
    from laicp.language import russian_catalog

    recipe = {"title": "Русский", "description": "Русский язык интерфейса Ablate",
              "language": "ru", "translations": russian_catalog()}
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "ablate_plugin_lang_ru.json").write_bytes(
            json.dumps(recipe, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8"))
        wheel = build(folder, identifier="lang-ru", version=VERSION, folder=folder)
        content = wheel.read_bytes()
        dest = ROOT / "Plugins/lang-ru"
        for path in (dest, ROOT / "installer/output"):
            path.mkdir(exist_ok=True, parents=True)
            (path / wheel.name).write_bytes(content)
        digest = sha256(content).hexdigest()
        (dest / "bundled.txt").write_bytes(f"{VERSION} {digest}\n".encode("ascii"))
        print(wheel.name, len(recipe["translations"]), digest)


if __name__ == "__main__":
    main()
