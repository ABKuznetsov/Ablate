"""Synchronous, in-memory bridge between trusted host functions and SDK v1."""

import json
import marshal
import sys
from collections.abc import Callable
from contextlib import closing
from hashlib import sha256
from types import CodeType
from uuid import uuid4

from scientific_core import ObjectId, ObjectRevision, RevisionId, RevisionRef, SchemaRef, Snapshot
from scientific_core.contracts import OperationContract, Port
from scientific_core.identity import ContentFingerprint
from scientific_core.plugins import Extension
from scientific_core.project import ProjectChange
from scientific_core.provenance import Binding, ExecutionDetails, MethodIdentity
from scientific_core.registry import Capability
from scientific_core.release import Release
from scientific_core.runtime import ExecutionOutcome
from scientific_core.schema import SchemaDescriptor
from scientific_core.sdk import Application
from scientific_core.tasks import Status
from scientific_core.workflow.scientific import ScientificStep, compose_scientific


_PROJECT = "laicp.execution"
_INPUT = SchemaRef("laicp.source", 1)
_PARAMS = SchemaRef("laicp.parameters", 1)
_OUTPUT = SchemaRef("laicp.result", 1)
_SOURCE = RevisionRef(ObjectId("source"), RevisionId("1"))
_RESULT = RevisionRef(ObjectId("result"), RevisionId("1"))


def _validated_parameters(params):
    try:
        encoded = json.dumps(params, sort_keys=True, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode()
        decoded = json.loads(encoded)
        if type(params) is dict and decoded == params:
            return Snapshot(_PARAMS, encoded), decoded
    except (TypeError, ValueError, RecursionError):
        pass
    raise ValueError("Параметры расчёта должны быть словарём JSON со строковыми ключами и конечными числами.")


def _parameters(params):
    return _validated_parameters(params)[0]


def _fingerprint(data):
    return ContentFingerprint("raw-bytes-v1", sha256(data).hexdigest())


def _install(app, contract, compute, *, incremental=False, validated=None):
    def handler(inputs, parameters):
        (_, source), = inputs
        nonlocal validated
        # A one-shot execution owns the detached, canonical JSON tree.
        # Incremental operations and different snapshots always decode afresh.
        if validated is not None and parameters.payload == validated[0].payload:
            params = validated[1]
            validated = None
        else:
            params = json.loads(parameters.payload)
        data = compute(source.snapshot.payload, params)
        if type(data) is not bytes:
            raise ValueError("Операция должна вернуть результат в виде bytes.")
        ref = RevisionRef(ObjectId("result"), RevisionId(uuid4().hex)) if incremental else _RESULT
        result = ObjectRevision(ref, Snapshot(_OUTPUT, data), (source.ref,))
        details = ExecutionDetails(backend=sys.implementation.name, backend_version=sys.version.split()[0])
        return ExecutionOutcome((("result", result),), parameters, details)

    # Hash only locally supplied code, never deserialize it. Closures and imported
    # dependencies are not captured. Variable inputs belong in payload or params.
    code = getattr(compute, "__code__", None)
    if not isinstance(code, CodeType):
        code = getattr(type(compute).__call__, "__code__", None)
    # Marshal v2 encodes values directly, without refcount-dependent backreferences.
    digest = _fingerprint(marshal.dumps(code, 2)) if code is not None else None
    name = contract.operation_id
    artifact = marshal.dumps((name, handler.__code__, code), 2)
    release = Release("laicp.local", "1", _fingerprint(artifact))
    capability = Capability(release.provider_id, MethodIdentity(name, "python", "1", digest), contract.ref)
    app.plugins.install(Extension(release, ((capability, handler),)), artifact)
    app.permissions.grant(release, "read", _SOURCE)
    app.permissions.grant(release, "execute", contract.ref)
    return app.plugins.select(capability)


def prepare_operation(app, name, payload, compute, *, incremental=False, validated=None):
    contract = OperationContract(name, 1, (Port("source", _INPUT),),
                                 (Port("result", _OUTPUT),), parameters=_PARAMS)
    for schema in (_INPUT, _OUTPUT):
        app.schemas.register(SchemaDescriptor(schema, schema.type_id, "binary"))
        app.schemas.register_validator(schema, lambda s: type(s) is Snapshot)
    app.schemas.register(SchemaDescriptor(_PARAMS, "Operation parameters", "json"))
    known = validated[0].payload if validated is not None else None
    app.schemas.register_validator(_PARAMS, lambda s: (known is not None and s.payload == known)
                                   or type(json.loads(s.payload)) is dict)
    app.contracts.register(contract)
    state = app.store.create(_PROJECT)
    source = ObjectRevision(_SOURCE, Snapshot(_INPUT, payload))
    app.store.apply(ProjectChange(state.revision, (_SOURCE,), revisions=(source,)))
    return _install(app, contract, compute, incremental=incremental, validated=validated)


def execute(name: str, payload: bytes, params: dict,
            compute: Callable[[bytes, dict], bytes]) -> tuple[bytes, bytes]:
    """Run a local operation once, returning committed bytes and its SDK checkpoint.

    The operation ID is a Core identifier. The caller owns the payload formats.
    Each invocation has an independent store, grants and task history.
    """
    if type(payload) is not bytes or not callable(compute):
        raise ValueError("Нужны входные данные в виде bytes и функция расчёта.")
    parameters, decoded = _validated_parameters(params)
    with Application() as app:
        selection = prepare_operation(app, name, payload, compute, validated=(parameters, decoded))
        del decoded
        step = ScientificStep(uuid4().hex, selection, (Binding("source", _SOURCE),),
                              parameters, select_outputs=True)
        # SDK workflow calls runtime.prepare and commands.apply on the owner
        # thread. A failed task cannot publish a result revision.
        workflow = compose_scientific(app, _PROJECT, (step,))
        with closing(workflow.tasks) as tasks:
            workflow.run()
            task = tasks.get(step.run_id)
            if task.status is not Status.SUCCEEDED:
                raise ValueError(task.error or "Расчёт не завершён.")
            result = app.store.revisions.get(_RESULT).snapshot.payload
            return result, app.checkpoint(tasks=tasks, compact=True)
