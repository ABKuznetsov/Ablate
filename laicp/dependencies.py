"""Local runtime and package information for the About page. No Qt imports."""
from importlib import metadata
from pathlib import Path, PurePosixPath
from platform import python_version
import re
import sys
import sysconfig

from . import CORE_VERSION
from .core_loader import ROOT


def _python_license():
    for folder in (sys.base_prefix, sysconfig.get_path("stdlib")):
        try:
            return (Path(folder) / "LICENSE.txt").read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            continue
    return ""


def _license_text(dist, files):
    texts = []
    for name in files or ("LICENSE", "LICENSE.txt", "COPYING"):
        # License-File is relative to .dist-info/licenses under PEP 639.
        # Qt wheels can ship only a commercial notice alongside a free license expression.
        if (not name or PurePosixPath(name).is_absolute() or ".." in PurePosixPath(name).parts
                or "\\" in name or ":" in name or "licenseref-qt-commercial" in name.lower()):
            continue
        try:
            text = dist.read_text("licenses/" + name) or dist.read_text(name)
        except (OSError, UnicodeError, ValueError):
            continue
        if text and text not in texts:
            texts.append(text)
    return "\n\n".join(texts)


def _package(package, name=None, version=""):
    row = dict(name=name or package, version=version, license="", text="",
               url=f"https://pypi.org/project/{package}/")
    try:
        dist = metadata.distribution(package)
        if version and version != dist.version:
            return row  # Never attribute another SDK installation's license to the running wheel.
        row["version"] = dist.version or ""
        info = dist.metadata
        value = (info.get("License-Expression") or info.get("License") or "").strip()
        if "\n" in value:
            row["text"] = value
        elif value.upper() != "UNKNOWN":
            row["license"] = value
        row["text"] = _license_text(dist, info.get_all("License-File")) or row["text"]
    except (metadata.PackageNotFoundError, OSError, UnicodeError, ValueError):
        pass
    return row


def libraries() -> list[dict]:
    """Report loaded runtimes and direct pinned packages, never the entire environment."""
    qt_version = getattr(sys.modules.get("PySide6.QtCore"), "qVersion", None)
    rows = [
        dict(name="CPython", version=python_version(), license="PSF-2.0", text=_python_license(),
             url="https://docs.python.org/3/license.html"),
        dict(name="Qt Runtime", version=qt_version() if callable(qt_version) else "", license="", text="",
             url="https://doc.qt.io/qt-6/licensing.html"),
        _package("scientific-core", "Scientific Core", CORE_VERSION),
    ]
    try:
        pins = (ROOT / "requirements.txt").read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return rows
    names = re.findall(r"^([a-zA-Z0-9][a-zA-Z0-9._-]*)\s*==", pins, re.MULTILINE)
    rows.extend(_package(name) for name in dict.fromkeys(names))
    return rows
