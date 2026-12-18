"""A disposable Scientific Core journal for one unsaved desktop project."""
from os.path import samestat
from pathlib import Path
import re
import stat
import tempfile
from weakref import finalize

from .folders import local_dir


_SEGMENT = re.compile(r"[a-f0-9]{32}\.(?:base|[1-9][0-9]*\.delta)")


def _remove(path: Path, identity) -> bool:
    """Only unlink Core files in the exact directory allocated for this document."""
    try:
        # lstat also exposes Windows junctions on Python 3.11, before Path.is_junction().
        current = path.lstat()
        junction = getattr(current, "st_reparse_tag", 0) == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", None)
        if stat.S_ISLNK(current.st_mode) or junction or not samestat(current, identity):
            return False
        for f in path.iterdir():
            if f.name in ("HEAD", ".sc-journal.lock") or _SEGMENT.fullmatch(f.name):
                f.unlink(missing_ok=True)
        # Never recursively remove a user file, even if saved inside this folder.
        if not any(path.iterdir()):
            path.rmdir()
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False


class Draft:
    """Store the measurements once. Only accepted commands append to the journal."""

    def __init__(self, app):
        self.path = None
        self.error = ""
        self._cleanup = None
        self._journal = None
        try:
            root = local_dir() / "Drafts"
            root.mkdir(parents=True, exist_ok=True)
            self.path = Path(tempfile.mkdtemp(prefix="project-", dir=root))
            self._cleanup = finalize(self, _remove, self.path, self.path.stat())
            self._journal = app.create_journal(self.path)
        except (OSError, ValueError, RuntimeError, AttributeError) as exc:
            self.error = str(exc) or type(exc).__name__

    def flush(self):
        if self._journal is not None and not self.error:
            try:
                self._journal.flush()
            except (OSError, ValueError, RuntimeError) as exc:
                # The in-memory Core edit has already succeeded. Preserve it for
                # Save As even when the local volume fills up or disappears.
                self.error = str(exc) or type(exc).__name__

    def close(self):
        self._journal = None
        return self._cleanup is None or self._cleanup() is not False
