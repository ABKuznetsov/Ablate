"""Atomic writes used by local documents and exports."""
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile


def export_stem(name, demo=False):
    clean = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", name).strip(" .") or "Ablate"
    return "DEMO-" + clean if demo else clean


def write_file(path, data):
    path = Path(path)
    if isinstance(data, bytes):
        # The source checkout also supports running without an installed SDK.
        try:
            from scientific_core.persistence.storage import write_atomic
        except ModuleNotFoundError as error:
            if error.name not in {"scientific_core", "scientific_core.persistence", "scientific_core.persistence.storage"}:
                raise
        else:
            return write_atomic(path, data)
    stream = NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            if callable(data):
                data(stream)
            else:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)

