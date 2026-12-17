"""Per-user, content-addressed scientific packages. A scan never runs a method."""
from pathlib import Path
import os
import re
from tempfile import NamedTemporaryFile

from . import sci_package as pkg
from .sci_package import require


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            f.close()
            os.replace(f.name, path)
        finally:
            f.close()
            Path(f.name).unlink(missing_ok=True)


class Store:
    def __init__(self, path):
        self.root = Path(path)

    def folder(self, name):
        require(pkg.valid_id(name))
        folder = self.root / name
        require(folder.resolve() == self.root.resolve() / name, "Проверьте папку плагина.")
        return folder

    def ids(self):
        return sorted(d.name for d in self.root.glob("*") if pkg.valid_id(d.name)
                      and (d / "active.json").is_file())

    def _index(self, name):
        path = self.folder(name) / "active.json"
        if not path.exists():
            return {}
        info = pkg.decode(pkg.read(path))
        require(type(info) is dict and info.keys() == {"signer", "current", "previous"}
                and all(type(v) is str and re.fullmatch("[0-9a-f]{64}", v)
                        for k, v in info.items() if k != "previous" or v != ""))
        return info

    def _read(self, name, pin, version):
        require(pin and pin[version], "Нет сохранённой версии плагина.")
        blob = pkg.read(self.folder(name) / (pin[version] + ".sciplugin"))
        require(pkg.digest(blob) == pin[version], "SHA-256 пакета изменился.")
        obj = pkg.parse(blob)
        require(obj.manifest["id"] == name and obj.fingerprint == pin["signer"], "Изменился ключ автора.")
        return obj, blob

    def current(self, name):
        return self._read(name, self._index(name), "current")[0]

    def export(self, name):
        return self._read(name, self._index(name), "current")[1]

    def install(self, blob, trusted):
        obj = pkg.parse(blob)
        name = obj.manifest["id"]
        require(obj.fingerprint == trusted, "Сверьте отпечаток ключа с автором.")
        folder = self.folder(name)
        index = self._index(name)
        require(not index or index["signer"] == trusted, "Обновление подписано другим ключом.")
        old = index.get("current", "")
        _write(folder / (obj.sha256 + ".sciplugin"), blob)
        if old != obj.sha256:
            _write(folder / "active.json", pkg.encode(dict(signer=trusted, current=obj.sha256, previous=old)))
        return obj

    def rollback(self, name):
        index = self._index(name)
        self._read(name, index, "previous")
        index["current"], index["previous"] = index["previous"], index["current"]
        _write(self.folder(name) / "active.json", pkg.encode(index))

    def remove(self, name):
        folder = self.folder(name)
        (folder / "active.json").unlink(missing_ok=True)
        for f in folder.iterdir():
            if re.fullmatch(r"[a-f0-9]{64}\.(?:sciplugin|parameters\.json|license)", f.name) and f.is_file():
                f.unlink()

    def parameters(self, obj, values=None):
        path = self.folder(obj.manifest["id"]) / (obj.sha256 + ".parameters.json")
        if values is not None:
            _write(path, pkg.encode(pkg.parameters(obj.parameters, values)))
        return pkg.parameters(obj.parameters, pkg.decode(pkg.read(path)) if path.exists() else None)

    def license(self, obj, blob=None):
        m = obj.manifest
        if not m["requires_license"]:
            return {}
        path = self.folder(m["id"]) / (obj.fingerprint + ".license")
        if blob is None and not path.exists():
            raise ValueError("Добавьте подписанную лицензию в паспорте метода.")
        fields = pkg.trust.check_license(pkg.read(path) if blob is None else blob, obj.public, m["id"], m["license"])
        if blob is not None:
            _write(path, blob)
        return fields
