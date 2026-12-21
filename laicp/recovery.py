"""Resume a large, pure CSV decode by reselecting identical files in order."""
from hashlib import sha256
import json
from time import sleep

from launcher.fast_start import sci_root
from scientific_display.workload import sample

MIN_BYTES = 16 << 20


def _identity(files, blocks):
    from . import CORE_VERSION, public
    rows = [(name, sha256(data).hexdigest()) for name, data in files]
    return sha256(json.dumps(["csv.v1", CORE_VERSION, public.API_VERSION, rows, blocks]).encode()).hexdigest()


def _clean(root):
    # The stream is closed. Remove only files belonging to this journal.
    try:
        for name in ("stream.sqlite", "stream.sqlite-wal", "stream.sqlite-shm",
                     "stream.sqlite-journal", "owner.lock"):
            (root / name).unlink(missing_ok=True)
        root.rmdir()
    except OSError:
        pass


def decode(group, files, blocks, parse, memory):
    """Retain unacknowledged receipts across interruptions. Return None for RAM fallback."""
    from scientific_core.tasks import Status
    if (sum(len(data) for _, data in files) < MIN_BYTES or not hasattr(group, "create_task_stream")
            or memory * len(blocks) > group.limits.memory_bytes // 2):
        return None
    key = _identity(files, blocks)
    root = sci_root() / "apps" / "ablate" / "Recovery" / key
    operation = "ablate.csv." + key
    count = len(blocks)
    items = [(f"block.{i}", str(i).encode()) for i in range(count)]

    def work(context, name, payload):
        i = int(payload)
        if not 0 <= i < count or items[i] != (name, payload):
            raise ValueError("CSV block mismatch")
        data = b"[" + b",".join(row for _, row in parse(i, context)) + b"]"
        return sha256(key.encode() + payload + data).digest() + data

    clean = False
    try:
        root.parent.mkdir(parents=True, exist_ok=True)
        if root.exists():
            stream = group.open_task_stream(root, operation, work)
        else:
            stream = group.create_task_stream(root, operation, work, capacity=count,
                                              batch_size=count, receipt_bytes=memory)
        try:
            stream.submit_many(items, seal=True, memory_bytes=memory, workload="batch")
            for entry in stream.interrupted():
                # Read-only parser with no externally visible writes.
                stream.retry(entry.key, entry.attempt, replay_safe=True)
            while not stream.done:
                sample()
                batch = stream.poll()
                if not batch:
                    sleep(.003)
                    continue
                clean = True
                if len(batch) != count:
                    return None
                traces = [None] * len(files)
                for row in batch:
                    if row.status is not Status.SUCCEEDED:
                        return None
                    name, payload = items[row.index]
                    tag, data = row.receipt[:32], row.receipt[32:]
                    if row.key != name or sha256(key.encode() + payload + data).digest() != tag:
                        return None
                    for i, trace in zip(blocks[row.index], json.loads(data), strict=True):
                        traces[i] = trace
                if None in traces:
                    return None
                stream.acknowledge(batch)
                return traces
            clean = True
        finally:
            stream.close()
            if clean:
                _clean(root)
    except (OSError, ValueError, RuntimeError, KeyError, IndexError, MemoryError):
        # A concurrent importer may own the journal. Never edit its files.
        return None
    return None
