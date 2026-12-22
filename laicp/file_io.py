"""Atomic writes used by local documents and exports."""
from pathlib import Path
from tempfile import NamedTemporaryFile


def write_file(path, data):
    path = Path(path)
    stream = NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            if callable(data):
                data(stream)
            else:
                stream.write(data)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)

