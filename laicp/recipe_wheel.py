"""Reproducible API 1 data packs. Retain the SDK header for byte-identical published wheels."""
from base64 import urlsafe_b64encode
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo

from . import components, recipes


def build(key, version, raw):
    recipe = recipes.parse(raw)
    recipes.validate_shell_id(key.removeprefix("plugin:"), recipe)
    operation = next((kind for kind in ("shell", "layout", "guide", "periodic", "language") if kind in recipe), None)
    if operation is None:
        operation = ",".join(recipe["methods"])
    name = components.filename(key, version)
    module = components.module_name(key)
    info = f"{module}-{version}.dist-info/"
    metadata = (f"Metadata-Version: 2.4\nName: {module.replace('_', '-')}\nVersion: {version}\n"
                "Requires-Python: >=3.15,<3.16\nX-Ablate-API: 1\nX-Ablate-Plugin-API: 1\n"
                f"X-Ablate-Operation: {operation}\n\n")
    members = {module + ".json": raw, info + "METADATA": metadata.encode("ascii"),
               info + "WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n\n"}
    record = info + "RECORD"
    lines = []
    for path, data in members.items():
        digest = urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode()
        lines.append(f"{path},sha256={digest},{len(data)}\n")
    members[record] = ("".join(lines) + record + ",,\n").encode()
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for path, data in members.items():
            entry = ZipInfo(path)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)
    blob = output.getvalue()
    digest = sha256(blob).hexdigest()
    with TemporaryDirectory(prefix="AblateRecipe-") as root:
        path = Path(root) / name
        path.write_bytes(blob)
        if components.recipe(key, path, digest) != recipe:
            raise ValueError("Проверка пакета данных не пройдена.")
    return name, blob, digest
