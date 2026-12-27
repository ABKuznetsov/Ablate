"""Partial ACF reads, mixed number types, repeated blocks, corrupt layers."""
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from laicp.project_arrays import CHUNK, Columns, Vector, store_vector
from laicp.project_layers import _Blocks, _insert, _pack, MappedSeries
from laicp.project_store import database


def fresh():
    return Columns(path, dict(layout=1, digest="0"*64, raw={"traces":[]}, plots=[]))


with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / "range.acf"
    data = list(range(CHUNK)) * 18 + [1.25, 2**56 + 1, -0.0, 0]
    with database(path, create=True) as db:
        spec = store_vector(db, data)
        clock = store_vector(db, list(range(CHUNK * 2)))
        packed = _pack([1., None, 2.] * 35)
        _insert(db, "test", packed, [24]*35)
    owner = fresh()
    v = Vector(owner, spec)
    assert v[42:42] == [] and owner.reads == 0
    assert v[CHUNK-5:CHUNK+6] == data[CHUNK-5:CHUNK+6] and owner.reads == 1
    assert v.index(0, 1) == CHUNK and owner.reads == 1
    assert v.index(1.25, -4) == len(data) - 4
    assert v[:] == data and v == data and list(reversed(v)) == data[::-1]
    assert v[::921] == data[::921] and v[::-513] == data[::-513]
    assert list(map(type, v[-4:])) == list(map(type, data[-4:]))
    assert owner.reads == 2
    assert Vector(owner, clock, clock=True)[CHUNK-1:CHUNK+1] == [CHUNK-1, CHUNK]
    with database(path) as db:
        stream = _Blocks(db, "test", len(packed))
        assert stream.read(17) + stream.read() == packed
        stream.verify()
        stream = _Blocks(db, "test", len(packed))
        series = MappedSeries(stream, 105)
        stream.verify()
        assert list(series) == [1., None, 2.] * 35
    with database(path, update=True) as db:
        db.execute("UPDATE blocks SET payload=zeroblob(length(payload))")
    try:
        Vector(fresh(), spec)[:]
    except ValueError:
        pass
    else:
        raise AssertionError("corrupt acquisition accepted")
    with database(path) as db:
        stream = _Blocks(db, "test", len(packed))
        stream.read()
        try:
            stream.verify()
        except ValueError:
            pass
        else:
            raise AssertionError("corrupt display accepted")
print("ACF ranges and layers OK")
