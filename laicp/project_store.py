"""Transactional storage for one desktop ACF. Scientific Core owns revision semantics."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import sqlite3

from .history import History


_HEADER = b"SQLite format 3\0"
_LEGACY = (
    "CREATE TABLE base (checkpoint BLOB NOT NULL)",
    "CREATE TABLE head (revision INTEGER NOT NULL, digest BLOB NOT NULL)",
    "CREATE TABLE changes (revision INTEGER PRIMARY KEY, command TEXT NOT NULL, payload BLOB NOT NULL)",
    "CREATE TABLE layers (name TEXT UNIQUE NOT NULL, size INTEGER NOT NULL, digest BLOB NOT NULL, parts BLOB NOT NULL)",
    "CREATE TABLE blocks (digest BLOB UNIQUE NOT NULL, payload BLOB NOT NULL)",
)

_TABLES = _LEGACY + (
    "CREATE TABLE results (name TEXT PRIMARY KEY, digest BLOB NOT NULL, payload BLOB NOT NULL)",
    "CREATE TABLE extrema (name TEXT PRIMARY KEY, digest BLOB NOT NULL, payload BLOB NOT NULL)",
)


@contextmanager
def database(source, *, create=False, update=False, compact=False):
    """Use short lived handles. The default rollback journal disappears on commit."""
    try:
        if isinstance(source, bytes):
            db = sqlite3.connect(":memory:")
        else:
            # SQLite needs write access to roll back an interrupted transaction.
            recover = Path(str(source) + "-journal").is_file()
            mode = "rwc" if create else "rw" if update or recover else "ro"
            db = sqlite3.connect(source.resolve().as_uri() + "?mode=" + mode, uri=True)
        with closing(db):
            if isinstance(source, bytes):
                db.deserialize(source)
            db.execute("PRAGMA trusted_schema=OFF")
            if create:
                for sql in _TABLES:
                    db.execute(sql)
            if create or update:
                if db.execute("PRAGMA journal_mode").fetchone() != ("delete",):
                    raise ValueError("Неподдерживаемый режим записи ACF.")
                db.execute("PRAGMA synchronous=FULL")
                db.execute("BEGIN IMMEDIATE")
            else:
                db.execute("PRAGMA query_only=ON")
                db.execute("BEGIN")
            # Accept only our plain tables and their automatically created indexes.
            schema = db.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY rowid")
            if tuple(row[0] for row in schema) not in (_TABLES, _LEGACY):
                raise ValueError("Неизвестный формат ACF.")
            yield db
            if create or update:
                db.commit()
                if compact:
                    db.execute("VACUUM")
    except sqlite3.Error as error:
        raise ValueError(f"Ошибка файла ACF. {error}") from error


def read_blocks(db, keys, limit):
    """Fetch one bounded batch, including repeated digests only once."""
    marks = ",".join("?" for _ in keys)
    rows = db.execute(f"SELECT digest, payload FROM blocks WHERE digest IN ({marks}) "
                      "AND length(payload)<=?", (*keys, limit))
    return dict(rows)


def _digest(previous, revision, command, payload):
    return sha256(previous + str(revision).encode() + b":" + command.encode() + b"\0" + payload).digest()


def _head(db):
    rows = db.execute("SELECT revision, digest FROM head LIMIT 2").fetchall()
    if len(rows) != 1:
        raise ValueError("Нет однозначной последней ревизии.")
    return rows[0]


@dataclass(frozen=True)
class StoredProject:
    source: Path | bytes
    revision: int
    digest: bytes
    indexed: bool = True

    @staticmethod
    def create(db, checkpoint, revision):
        db.execute("INSERT INTO base VALUES (?)", (checkpoint,))
        db.execute("INSERT INTO head VALUES (?,?)", (revision, sha256(checkpoint).digest()))

    @classmethod
    def bind(cls, path):
        with database(path) as db:
            return cls(path, *_head(db))

    def append(self, db, history):
        """Called under BEGIN IMMEDIATE so two open sessions cannot lose edits."""
        if _head(db) != (self.revision, self.digest):
            raise ValueError("Проект изменён в другом окне. Сохраните свою версию под другим именем.")
        revision, digest = self.revision, self.digest
        for number, command, payload in history.changes_since(revision):
            if number != revision + 1:
                raise ValueError("Пропущена ревизия Core.")
            db.execute("INSERT INTO changes VALUES (?,?,?)", (number, command, payload))
            revision, digest = number, _digest(digest, number, command, payload)
        if revision != int(history.revision):
            raise ValueError("Неверная ревизия проекта.")
        if revision != self.revision:
            db.execute("UPDATE head SET revision=?, digest=?", (revision, digest))
        return StoredProject(self.source, revision, digest)


def restore(source):
    """Check all scientific history before publishing it. Display layers stay on disk."""
    if isinstance(source, bytes):
        signature = source[:len(_HEADER)]
    else:
        with source.open("rb") as f:
            signature = f.read(len(_HEADER))
    if signature != _HEADER:
        return History.load(source if isinstance(source, bytes) else source.read_bytes()), None
    try:
        with database(source) as db:
            [(checkpoint,)] = db.execute("SELECT checkpoint FROM base LIMIT 2").fetchall()
            if not checkpoint.startswith(b"{"):
                raise ValueError("Неизвестный снимок Core.")
            history = History.load(checkpoint)
            digest = sha256(checkpoint).digest()
            for number, command, payload in db.execute(
                    "SELECT revision, command, payload FROM changes ORDER BY revision"):
                digest = _digest(digest, number, command, payload)
                history.replay(number, command, payload)
            revision = int(history.revision)
            if (revision, digest) != _head(db):
                raise ValueError("Контрольная сумма истории не совпадает.")
            indexed = bool(db.execute("SELECT 1 FROM sqlite_master WHERE name='results'").fetchone())
            if indexed:
                from .project_arrays import Columns
                history.columns = Columns(source, history.raw)
            return history, StoredProject(source, revision, digest, indexed)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError, RecursionError) as exc:
        raise ValueError(f"Не удалось открыть проект Ablate. {exc}") from exc
