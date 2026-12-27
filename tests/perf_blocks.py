"""Count actual SQLite connections and block queries for a cold ACF range."""
import json
import sqlite3
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from laicp.project_arrays import CHUNK, Columns, Vector, store_vector
from laicp import project_store

with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / "blocks.acf"
    data = [i * .125 for i in range(64 * CHUNK + 23)]
    with project_store.database(path, create=True) as db:
        spec = store_vector(db, data)
    owner = Columns(path, dict(layout=1, digest="0"*64, raw={"traces":[]}, plots=[]))
    vec = Vector(owner, spec)
    queries = []
    connect = sqlite3.connect
    def open_db(*args, **kwargs):
        db = connect(*args, **kwargs)
        db.set_trace_callback(lambda sql: queries.append(sql) if "FROM blocks" in sql else None)
        return db

    with patch.object(sqlite3, "connect", side_effect=open_db) as connections:
        start = perf_counter()
        values = vec[CHUNK+7:64*CHUNK+9]
        elapsed = perf_counter() - start
        assert values == data[CHUNK+7:64*CHUNK+9]
        assert owner.reads == 64
        assert vec[CHUNK+7:64*CHUNK+9] == values
        print(json.dumps(dict(ms=round(1000*elapsed, 2), reads=owner.reads,
                              queries=len(queries), connections=connections.call_count)))
