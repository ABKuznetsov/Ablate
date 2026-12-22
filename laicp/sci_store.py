"""Per-user, content-addressed scientific packages. A scan never runs a method."""
from pathlib import Path
import os
import re
from tempfile import NamedTemporaryFile

from . import sci_package as pkg
from .sci_package import require


_OVERLAP = "isotope-overlap"
_OVERLAP_SHA256 = "d9396a2d49acaaa8e4f9d9d718b5c03c3d558dcfa4c7aab72388ec907578d2c5"
_OVERLAP_SIGNER = "e39215960e5b225448e1428a46e57d8d884a0d4fc3627da551c1b58594449c7c"


def _version(obj):
    return tuple(map(int, obj.version.split(".")))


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
    def __init__(self, path, *, bundled_root=None):
        self.root = Path(path)
        self.bundled = None
        if bundled_root is not None:
            root = Path(bundled_root).resolve()
            source = root / "desktop_plugins/isotope-overlap"
            base = source if source.is_dir() else root / "Plugins/scientific"
            self.bundled = base / "isotope-overlap-1.0.0.sciplugin"

    def _reserved(self, name):
        return self.bundled is not None and name == _OVERLAP

    def _has_base(self, name):
        # A Shell update does not add files to a 0.6 installation. Keep
        # the publisher pin there, but do not invent an installed revision.
        return self._reserved(name) and self.bundled.is_file()

    def _check_base(self, name, obj):
        if self._reserved(name):
            require(obj.fingerprint == _OVERLAP_SIGNER, "Обновление подписано другим ключом.")
            require(_version(obj) >= (1, 0, 0), "Обновление старее комплектной версии.")
            if obj.version == "1.0.0":
                require(obj.sha256 == _OVERLAP_SHA256, "SHA-256 пакета изменился.")

    def folder(self, name):
        require(pkg.valid_id(name))
        folder = self.root / name
        require(folder.resolve() == self.root.resolve() / name, "Проверьте папку плагина.")
        return folder

    def bundled_ids(self):
        return {_OVERLAP} if self._has_base(_OVERLAP) else set()

    def ids(self):
        names = {d.name for d in self.root.glob("*") if pkg.valid_id(d.name) and (d / "active.json").is_file()}
        return sorted(names | self.bundled_ids())

    def _index(self, name):
        path = self.folder(name) / "active.json"
        if not path.exists():
            if self._has_base(name):
                # The read-only base revision needs no per-user files or policy changes.
                return dict(signer=_OVERLAP_SIGNER, current=_OVERLAP_SHA256, previous="")
            return {}
        info = pkg.decode(pkg.read(path))
        require(type(info) is dict and info.keys() == {"signer", "current", "previous"}
                and all(type(v) is str and re.fullmatch("[0-9a-f]{64}", v)
                        for k, v in info.items() if k != "previous" or v != ""))
        if self._reserved(name):
            require(info["signer"] == _OVERLAP_SIGNER, "Обновление подписано другим ключом.")
        return info

    def _read(self, name, pin, version):
        require(pin and pin[version], "Нет сохранённой версии плагина.")
        if self._has_base(name) and pin[version] == _OVERLAP_SHA256:
            path = self.bundled
            require(path.resolve() == path and path.is_file(), "Проверьте встроенный пакет «Наложения изотопов».")
        else:
            path = self.folder(name) / (pin[version] + ".sciplugin")
        blob = pkg.read(path)
        require(pkg.digest(blob) == pin[version], "SHA-256 пакета изменился.")
        obj = pkg.parse(blob)
        require(obj.manifest["id"] == name and obj.fingerprint == pin["signer"], "Изменился ключ автора.")
        self._check_base(name, obj)
        return obj, blob

    def current(self, name):
        return self._read(name, self._index(name), "current")[0]

    def export(self, name):
        return self._read(name, self._index(name), "current")[1]

    def install(self, blob, trusted):
        obj = pkg.parse(blob)
        name = obj.manifest["id"]
        require(obj.fingerprint == trusted, "Сверьте отпечаток ключа с автором.")
        self._check_base(name, obj)
        folder = self.folder(name)
        index = self._index(name)
        require(not index or index["signer"] == trusted, "Обновление подписано другим ключом.")
        old = index.get("current", "")
        if old:
            current, _ = self._read(name, index, "current")
            require(obj.version != current.version, "Эта версия плагина уже установлена.")
            require(_version(obj) > _version(current),
                    "Установлена более новая версия плагина. Для возврата используйте откат.")
        _write(folder / (obj.sha256 + ".sciplugin"), blob)
        _write(folder / "active.json", pkg.encode(dict(signer=trusted, current=obj.sha256, previous=old)))
        return obj

    def rollback(self, name):
        index = self._index(name)
        self._read(name, index, "previous")
        index["current"], index["previous"] = index["previous"], index["current"]
        _write(self.folder(name) / "active.json", pkg.encode(index))

    def remove(self, name):
        require(not self._has_base(name), "Встроенный плагин можно отключить в Центре плагинов.")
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
