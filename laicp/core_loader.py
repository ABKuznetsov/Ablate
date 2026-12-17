"""Resolve immutable, hash-pinned SDK wheels without network access or Qt."""
import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / ("Scientific Core" if (ROOT / "launcher/programdata.flag").is_file() else "vendor")
_VERSION = re.compile(r"([0-9]{1,6})\.([0-9]{1,6})\.([0-9]{1,6})(?:(a|b|rc|\.post)([0-9]{1,5}))?")


def version_key(version):
    match = _VERSION.fullmatch(version) if type(version) is str else None
    if not match:
        raise ValueError("Некорректная версия Scientific Core.")
    major, minor, patch, tag, number = match.groups()
    rank = {"a": 0, "b": 1, "rc": 2, None: 3, ".post": 4}[tag]
    return int(major), int(minor), int(patch), rank, int(number or 0)


def wheel_name(version):
    version_key(version)
    return f"scientific_core-{version}-py3-none-any.whl"


@dataclass(frozen=True)
class Pin:
    version: str
    sha256: str

    def __post_init__(self):
        version_key(self.version)
        if not re.fullmatch("[0-9a-f]{64}", self.sha256):
            raise ValueError("Некорректный SHA-256 ядра.")

    def path(self, folder):
        return folder / wheel_name(self.version)

    def verify(self, folder):
        path = self.path(folder)
        if (path.is_symlink() or path.stat().st_size > 8 * 1024**2
                or sha256(path.read_bytes()).hexdigest() != self.sha256):
            raise ValueError(f"Контрольная сумма Scientific Core {self.version} не совпадает.")
        return path


def read_pins(path, maximum=1):
    if path.is_symlink() or path.stat().st_size > 512:
        raise ValueError("Недопустимый файл версии ядра.")
    rows = path.read_text(encoding="utf-8-sig").splitlines()
    if not 1 <= len(rows) <= maximum:
        raise ValueError("Повреждён список версий Scientific Core.")
    result = []
    for row in rows:
        parts = row.split()
        if len(parts) != 2:
            raise ValueError("Не удалось прочитать версию Scientific Core.")
        result.append(Pin(parts[0], parts[1].lower()))
    return result


@dataclass(frozen=True)
class Selection:
    bundled: Pin
    selected: Pin
    previous: Pin | None = None
    warning: str = ""


def select(folder=VENDOR):
    """The last working bundle remains usable after an interrupted or corrupt update."""
    bundled, = read_pins(folder / "core-bundled.txt")
    active = folder / "core-active.txt"
    warning = ""
    if active.exists():
        try:
            current, *rest = read_pins(active, 2)
            if version_key(current.version) < version_key(bundled.version):
                raise ValueError("Обновление старее комплектного ядра.")
            current.verify(folder)
            previous = rest[0] if rest else bundled
            if previous == current or version_key(previous.version) < version_key(bundled.version):
                previous = None
            if previous:
                try:
                    previous.verify(folder)
                except (OSError, ValueError):
                    previous = None
            return Selection(bundled, current, previous)
        except (OSError, ValueError) as exc:
            warning = f"{exc} Используется комплектное ядро."
    bundled.verify(folder)
    return Selection(bundled, bundled, warning=warning)
