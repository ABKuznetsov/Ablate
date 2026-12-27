"""A single LA-ICP-MS series and its processing history in Scientific Core."""

import json
import zlib
from struct import Struct

from scientific_core.identity import ObjectId, RevisionId, RevisionRef, SchemaRef
from scientific_core.project import ProjectChange
from scientific_core.revisions import ObjectRevision, Snapshot
from scientific_core.sdk import Application


_PROJECT = "la-icp-ms"
_RAW = RevisionRef(ObjectId("raw"), RevisionId("1"))
_SETTINGS = ObjectId("settings")


def _settings_ref(number: int) -> RevisionRef:
    return RevisionRef(_SETTINGS, RevisionId(str(number)))


def _check_json(value) -> None:
    # json.dumps silently turns integer keys into strings and tuples into lists.
    # Reject those before a round trip can lose data or change the experiment.
    if type(value) is dict:
        for key, item in value.items():
            if type(key) is not str:
                raise ValueError("Ключи JSON должны быть строками.")
            _check_json(item)
    elif type(value) is list:
        for item in value:
            _check_json(item)
    elif value is not None and type(value) not in (str, int, float, bool):
        raise ValueError("Недопустимый тип данных в проекте.")


def _encode(data: dict) -> bytes:
    if type(data) is not dict:
        raise ValueError("Ожидался JSON-объект.")
    _check_json(data)
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def _snapshot(ref: RevisionRef, payload: bytes, *parents: RevisionRef) -> ObjectRevision:
    schema = SchemaRef(f"laicp.{ref.object_id.value}", 1)
    return ObjectRevision(ref, Snapshot(schema, payload), parents)


# Internal only. Every eighth edit on a branch is an independent snapshot.
_DELTA = Struct(">cBQQ")


def _pack(previous, current, depth):
    if depth < 7:
        # Keep identical blocks at both ends even if the edit shifted offsets.
        left = right = 0
        limit = min(len(previous), len(current))
        for step in (65536, 1024, 32):
            while left + step <= limit and current.startswith(previous[left:left+step], left):
                left += step
            while right + step <= limit - left and current.endswith(
                    previous[-right-step:len(previous)-right], 0, len(current)-right):
                right += step
        if left + right >= len(current) // 2:
            return _DELTA.pack(b"D", depth + 1, left, right) + zlib.compress(current[left:len(current)-right], 1)
    packed = zlib.compress(current, 1)
    return packed if len(packed) < len(current) else current


def _settings_bytes(app, ref, cached=None):
    if cached is not None and cached[0] == ref:
        return cached[1]
    node = app.store.revisions.get(ref)
    payload = node.snapshot.payload
    if payload.startswith(b"D"):
        _, _, left, right = _DELTA.unpack_from(payload)
        base = _settings_bytes(app, node.parents[0], cached)
        return b"".join((memoryview(base)[:left], zlib.decompress(payload[_DELTA.size:]),
                         memoryview(base)[len(base)-right:]))
    return payload if payload.startswith(b"{") else zlib.decompress(payload)


def _read(app: Application, ref: RevisionRef) -> dict:
    # Each read returns independent containers. The actual snapshot stays immutable.
    return json.loads(app.store.revisions.get(ref).snapshot.payload)


def _changes(old, new, path=()):
    """Sparse replacements, preserving index order, JSON types and signed zero."""
    if type(old) is type(new):
        if isinstance(old, dict) and list(old) == list(new):
            for k in old:
                yield from _changes(old[k], new[k], (*path, k))
            return
        if isinstance(old, list) and len(old) == len(new):
            for i, (a, b) in enumerate(zip(old, new)):
                yield from _changes(a, b, (*path, i))
            return
        if not isinstance(old, (dict, list)) and old == new:
            if not isinstance(old, float) or repr(old) == repr(new):
                return
    yield [list(path), new]


class History:
    """Keep the original data selected through all edits, including Undo/Redo."""

    def __init__(self, raw: dict, settings: dict):
        source = _snapshot(_RAW, _encode(raw))
        initial = _snapshot(_settings_ref(1), _encode(settings), _RAW)
        self._app = Application()
        empty = self._app.store.create(_PROJECT)
        # Seed the store before the first command so Undo cannot remove the import.
        self._app.store.apply(ProjectChange(
            empty.revision, (_RAW, initial.ref), revisions=(source, initial)
        ))
        self._undo = self._redo = 0
        self._points = {1: ""}
        self._compressed = False
        self.draft = None
        self.columns = None

    @property
    def _state(self):
        return self._app.store.current(_PROJECT)

    @property
    def raw(self) -> dict:
        if self.columns is not None:
            return json.loads(self.columns.payload())
        return _read(self._app, _RAW)

    @property
    def raw_bytes(self) -> bytes:
        """Immutable measurement payload already owned by Scientific Core."""
        if self.columns is not None:
            return self.columns.payload()
        return self._app.store.revisions.get(_RAW).snapshot.payload

    @property
    def acquisition(self):
        return self.columns if self.columns is not None else self.raw_bytes

    def start_draft(self):
        """Only desktop imports opt into a temporary local journal."""
        from .draft import Draft
        if self.draft is None:
            self.draft = Draft(self._app)
        return self.draft

    def discard_draft(self):
        draft, self.draft = self.draft, None
        return draft is None or draft.close()

    def _record_draft(self):
        if self.draft is not None:
            self.draft.flush()

    @property
    def settings(self) -> dict:
        return self.settings_at(self.selected_settings)

    @property
    def revision(self) -> str:
        return str(self._state.revision.number)

    @property
    def selected_settings(self) -> int:
        """Undo/redo advance the event number but select an earlier settings revision."""
        return int(self._state.refs[1].revision_id.value)

    def settings_at(self, number: int) -> dict:
        if type(number) is not int or number < 1:
            raise ValueError("Нет такой версии обработки.")
        try:
            return json.loads(_settings_bytes(self._app, _settings_ref(number)))
        except KeyError:
            raise ValueError("Нет такой версии обработки.") from None

    def processing_points(self):
        """All stored edits, including previously undone branches and named snapshots."""
        return self._points.copy()

    @property
    def can_undo(self) -> bool:
        return self._undo > 0

    @property
    def can_redo(self) -> bool:
        return self._redo > 0

    def commit(self, settings: dict) -> None:
        payload = _encode(settings)
        parent = self._state.refs[1]
        previous = _settings_bytes(self._app, parent)
        if payload == previous:
            return
        if len(payload) >= 65536:
            stored = self._app.store.revisions.get(parent).snapshot.payload
            payload = _pack(previous, payload, stored[1] if stored.startswith(b"D") else 0)
            self._compressed |= not payload.startswith(b"{")
        self._append(payload, settings.get("inspection_checkpoint"))

    def _append(self, payload, mark=None):
        state = self._state
        parent = state.refs[1]
        number = state.revision.number + 1
        edit = _snapshot(_settings_ref(number), payload, parent)
        change = ProjectChange(state.revision, (edit.ref,), revisions=(edit,))
        self._app.commands.apply(f"edit-{number}", change)
        label = mark.get("name") if isinstance(mark, dict) and mark.get("revision") == number else ""
        self._points[number] = label if isinstance(label, str) and label.isprintable() and len(label) <= 120 else ""
        self._undo += 1
        self._redo = 0
        self._record_draft()

    def undo(self) -> None:
        if self.can_undo:
            self._app.commands.undo(f"undo-{self.revision}", self._state.revision)
            self._undo -= 1
            self._redo += 1
            self._record_draft()

    def redo(self) -> None:
        if self.can_redo:
            self._app.commands.redo(f"redo-{self.revision}", self._state.revision)
            self._undo += 1
            self._redo -= 1
            self._record_draft()

    def changes_since(self, revision):
        """Only new Core commands. Use the actual parent, including after Undo."""
        last_ref = last_settings = cached = None
        for event in self._app.commands.events()[revision - 1:]:
            number = event.after.number
            payload = b""
            if event.command_id.startswith("edit-"):
                ref = _settings_ref(number)
                source = self._app.store.revisions.get(ref).parents[0]
                parent = last_settings if source == last_ref else json.loads(_settings_bytes(self._app, source))
                cached = ref, _settings_bytes(self._app, ref, cached)
                last_ref, last_settings = ref, json.loads(cached[1])
                payload = _encode({"changes": list(_changes(parent, last_settings))})
                del parent
            yield number, event.command_id, payload

    def replay(self, number, command, payload):
        """Rebuild revisions through the SDK, never assign history state directly."""
        before = self._state.revision.number
        if number != before + 1:
            raise ValueError("Нарушен порядок ревизий.")
        if command == f"edit-{number}":
            settings = self.settings
            for path, value in json.loads(payload)["changes"]:
                if not path:
                    settings = value
                    continue
                target = settings
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
            self.commit(settings)
        elif command == f"undo-{before}" and not payload:
            self.undo()
        elif command == f"redo-{before}" and not payload:
            self.redo()
        if self._state.revision.number != number:
            raise ValueError("Некорректная команда истории.")

    def with_raw(self, raw):
        """Rebind only the immutable acquisition, preserving the entire Core command tree."""
        other = History(raw, self.settings_at(1))
        # A standalone checkpoint needs complete JSON snapshots, not the
        # sparse patches used when appending to an existing ACF.
        cached = None
        with other._app:
            for event in self._app.commands.events():
                if event.command_id.startswith("edit-"):
                    ref = _settings_ref(event.after.number)
                    cached = ref, _settings_bytes(self._app, ref, cached)
                    other._append(cached[1])
                elif event.command_id.startswith("undo-"):
                    other.undo()
                else:
                    other.redo()
            return other._app.checkpoint(compact=True)

    def dump(self) -> bytes:
        if self.columns is not None or self._compressed:
            return self.with_raw(self.raw)
        return self._app.checkpoint(compact=True)

    @classmethod
    def load(cls, data: bytes) -> "History":
        if type(data) is not bytes:
            raise ValueError("Ожидался файл проекта в виде байтов.")
        if data.startswith(b"SQLite format 3\0"):
            from .project_store import restore
            return restore(data)[0]
        try:
            # Core verifies hashes. Replaying only our commands also checks the
            # application schema and every past and future selection, including
            # settings on abandoned branches. Only publish a complete match.
            with Application.from_checkpoint(data) as saved:
                history = cls(_read(saved, _RAW), _read(saved, _settings_ref(1)))
                for event in saved.commands.events():
                    action = event.command_id.partition("-")[0]
                    if action == "edit":
                        history.commit(_read(saved, _settings_ref(event.after.number)))
                    elif action == "undo":
                        history.undo()
                    elif action == "redo":
                        history.redo()
                    else:
                        raise ValueError("Недопустимая команда.")
            if history.dump() != data:
                raise ValueError("Несовместимая история обработки.")
            return history
        except (ValueError, KeyError, TypeError, IndexError, AttributeError,
                OverflowError, RecursionError) as error:
            raise ValueError("Файл проекта повреждён или имеет неподдерживаемый формат.") from error
