"""Shared per-user view state. Raw project data and history are never modified."""
import json
from hashlib import sha256

from . import sci_store, shell_plugins


def _path(key):
    # Keys include the series fingerprint. Never interpret a user label as a path.
    return shell_plugins._profile() / "interface" / (sha256(key.encode()).hexdigest() + ".json")


def read(key, legacy=None):
    try:
        path = _path(key)
        if path.stat().st_size > 4 * 1024**2:
            return {}
        value = json.loads(path.read_bytes())
        return value if type(value) is dict else {}
    except FileNotFoundError:
        if legacy:
            value = legacy(key)
            if value:
                try:
                    write(key, value)
                except OSError:
                    pass
                return value
    except (ValueError, RecursionError, OSError):
        pass
    return {}


def write(key, value):
    sci_store._write(_path(key), json.dumps(value, ensure_ascii=False).encode("utf-8"))


def marks(digest, legacy=None):
    result = {}
    for key, record in read("marks/" + digest, legacy).items():
        if isinstance(record, dict):
            tags = record.get("tags")
            result[key] = dict(favorite=bool(record.get("favorite")),
                               tags=[s for s in tags if isinstance(s, str) and s] if isinstance(tags, list) else [],
                               sample=record["sample"] if isinstance(record.get("sample"), str) else "")
    return result


def mark(a, records, ids, field, value):
    for i in ids:
        key = str(a.items[i]["trace"])
        record = records.setdefault(key, {})
        if value:
            record[field] = value
        else:
            record.pop(field, None)
        if not any(record.values()):
            records.pop(key)
    write("marks/" + a.layers._raw_id, records)

