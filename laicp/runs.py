"""Publish a reproducible index of an export without changing the open project.

The run records fingerprinting of the supplied files. It does not claim that
Scientific Core computed their contents. The original, editable data and all
settings revisions live once in project.acf.
"""

import json
import re
from hashlib import sha256
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from scientific_core.identity import ObjectId, RevisionId, RevisionRef, SchemaRef
from scientific_core.project import ProjectChange
from scientific_core.provenance import Binding, MethodIdentity, ProvenanceRecord
from scientific_core.revisions import ObjectRevision, Snapshot
from scientific_core.sdk import API_VERSION, Application

from .filenames import reserved
from .history import History


_PROJECT = "project.acf"
_CHECKPOINT = "provenance.json"
_MANIFEST = "manifest.json"
_METHOD = MethodIdentity("laicp.export.fingerprints", "laicp.runs.package", "1")


def _json(value, *, indent=None):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=indent).encode()


def _index(artifacts):
    if type(artifacts) is not dict or not artifacts:
        raise ValueError("Добавьте хотя бы один файл результатов.")
    names = {_PROJECT, "project.ablate", _CHECKPOINT, _MANIFEST}
    files = {}
    for name, data in artifacts.items():
        if (type(name) is not str or not name or name.casefold() in names
                or name.endswith((".", " ")) or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
                or reserved(name)):
            raise ValueError("Используйте уникальные имена файлов без путей и служебных символов.")
        if type(data) is not bytes:
            raise ValueError("Содержимое файла должно быть передано в виде байтов.")
        names.add(name.casefold())
        files[name] = {"sha256": sha256(data).hexdigest(), "bytes": len(data)}
    return files


def _link(key, description, parents=()):
    ref = RevisionRef(ObjectId(key), RevisionId("1"))
    snapshot = Snapshot(SchemaRef("laicp.export.link", 1), _json(description))
    return ObjectRevision(ref, snapshot, parents)


def _inputs(project, digest):
    # Read the selected refs from the actual checkpoint. After Undo a settings
    # revision can differ from the current project revision.
    with Application.from_checkpoint(project) as app:
        state = app.store.current("la-icp-ms")
        inputs = {}
        for ref in state.refs:
            snapshot = app.store.revisions.get(ref).snapshot
            inputs[ref.object_id.value] = dict(
                project=_PROJECT, project_sha256=digest, object=ref.object_id.value,
                revision=ref.revision_id.value, sha256=snapshot.fingerprint.sha256,
                bytes=len(snapshot.payload))
        return str(state.revision.number), inputs


def package(history: History, artifacts: dict[str, bytes], params: dict) -> bytes:
    """Return a ZIP with a Core checkpoint, project, manifest and named export files."""
    files = _index(artifacts)
    try:
        parameters = Snapshot(SchemaRef("laicp.export.parameters", 1), _json(params))
        if type(params) is not dict or json.loads(parameters.payload) != params:
            raise ValueError
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError("Параметры экспорта должны быть словарём JSON.") from error

    project = history.dump()
    project_sha = sha256(project).hexdigest()
    revision, inputs = _inputs(project, project_sha)
    raw = _link("source.raw", inputs["raw"])
    settings = _link("source.settings", inputs["settings"], (raw.ref,))
    parents = (raw.ref, settings.ref)
    outputs = tuple(_link(f"file.{i}", dict(name=name, **files[name]), parents)
                    for i, name in enumerate(sorted(files), 1))
    run_id = "export-" + sha256(_json([project_sha, files, params])).hexdigest()
    run = ProvenanceRecord(run_id, _METHOD,
                           (Binding("raw", raw.ref), Binding("settings", settings.ref)),
                           tuple(Binding("artifact", o.ref) for o in outputs), parameters)
    with Application() as app:
        initial = app.store.create("laicp-export")
        entries = (raw, settings, *outputs)
        change = ProjectChange(initial.revision, tuple(e.ref for e in entries), revisions=entries, run=run)
        app.commands.apply("index", change)
        checkpoint = app.checkpoint(compact=True)

    files[_PROJECT] = dict(sha256=project_sha, bytes=len(project))
    files[_CHECKPOINT] = dict(sha256=sha256(checkpoint).hexdigest(), bytes=len(checkpoint))
    manifest = dict(format="ablate-export-v1", project=_PROJECT, revision=revision, parameters=params,
                    files=files, inputs=inputs, outputs=sorted(artifacts),
                    run=dict(id=run_id, method=_METHOD.method_id, version=_METHOD.version,
                             checkpoint=_CHECKPOINT, sdk_api=API_VERSION))
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        # ZipInfo's fixed timestamp keeps identical inputs byte-for-byte reproducible.
        for name, data in [(_MANIFEST, _json(manifest, indent=2)), (_PROJECT, project),
                           (_CHECKPOINT, checkpoint), *sorted(artifacts.items())]:
            archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED, compresslevel=3)
    return buffer.getvalue()
