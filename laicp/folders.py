"""Per-user file dialog locations. Store only directories, never selected file names."""
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from launcher.fast_start import sci_root


_KINDS = {"project", "import", "export", "standards", "plugins", "figures"}


def local_dir() -> Path:
    override = os.environ.get("ABLATE_LOCAL_DATA_DIR")
    if override:
        return Path(override).expanduser()
    if os.environ.get("ABLATE_SCI_ROOT") or sys.platform != "win32":
        return sci_root() / "apps" / "ablate"
    base = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    return Path(base) / "SCI" / "Ablate"


def _location(kind):
    if kind not in _KINDS:
        raise ValueError
    return local_dir() / "folders" / (kind + ".txt")


def last(kind, fallback=None) -> Path:
    """Return a still accessible directory, falling back to the supplied path or home."""
    try:
        folder = Path(_location(kind).read_text(encoding="utf-8"))
        if folder.is_absolute() and folder.is_dir():
            return folder
    except (OSError, ValueError, TypeError, RuntimeError):
        pass
    return Path(fallback) if fallback is not None else Path.home()


def remember(kind, chosen_file) -> None:
    """Replace one group's setting atomically without interfering with other dialogs."""
    if not chosen_file:
        return
    temporary = None
    try:
        path = _location(kind)
        chosen = Path(chosen_file)
        folder = chosen.absolute().parent
        if not chosen.name or not folder.is_dir() or chosen.is_dir():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(str(folder).encode("utf-8"))
        temporary.replace(path)
    except (OSError, ValueError, TypeError, RuntimeError):
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
