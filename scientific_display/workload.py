"""Share Core's CPU, memory and interaction budget across the desktop.

Only the collector calls TaskManager. Core owns the compute threads, grants
and priorities. No GUI event loop is needed to return a finished grant.
"""
import atexit
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial
from threading import Event, Lock
from time import monotonic


_lock = Lock()
_host = _readings = None
_sample_time = 0.
_sample_lock = Lock()
_collector = ThreadPoolExecutor(1, thread_name_prefix="ablate-core-poll")
_wake = Event()
_incoming = deque()
_running = False


def shared_host():
    """Keep the original execution paths on API 1 hosts without machine budgets."""
    global _host, _readings
    with _lock:
        if _host is None:
            try:
                from scientific_core import resources
            except ImportError:
                return None
            if not hasattr(resources, "MachineBudget") or not hasattr(resources.ResourceGroup, "plan_batch"):
                return None
            from scientific_core.lifecycle import ResourceScope
            scope = ResourceScope()
            _readings = scope.enter(resources.LocalTelemetry())
            atexit.register(scope.close)
            policy = resources.Policy(mode="balanced")
            from dataclasses import replace
            limits = resources.MachineBudget.default().limits
            # Explicit, bounded temporary file allowance for sealed chart
            # columns and recording handles. CPU and RAM remain machine-wide.
            limits = replace(limits, files=128, disk_bytes=min(2 << 30, limits.memory_bytes // 4))
            host = resources.ResourceHost.local(limits, policy=policy)
            try:
                host.machine.usage()
            except resources.ResourceBusy:
                # A concurrent app holds the ledger. The queue will retry
                # admission through Core when the lock becomes available.
                pass
            except PermissionError:
                # A read-only user profile cannot open the per-user accounting
                # lock. Keep local admission, without running any job twice.
                host = resources.ResourceHost.local(host.limits, policy=policy, machine=None)
            _host = host
        return _host


def sample():
    """One local sampler, active only on new frames or while Core is working."""
    global _sample_time
    if monotonic() - _sample_time >= 1. and _sample_lock.acquire(False):
        try:
            if monotonic() - _sample_time >= 1.:
                _host.sample(_readings)
                _sample_time = monotonic()
        finally:
            _sample_lock.release()


def record_frame(timing):
    _readings.record_frame(timing)


class _Job(Future):
    report = None
    submitted = False
    admission_retries = 0

    def __init__(self, owner, work, memory):
        super().__init__()
        self.owner, self.work, self.memory = owner, work, memory

    def invoke(self, context):
        if self.set_running_or_notify_cancel():
            # Keep the original exception type for existing dialog handlers.
            try:
                return self.work()
            except Exception as error:
                self.failure = error
                raise
            finally:
                self.work = None
                _wake.set()


def _collect(host):
    from scientific_core.lifecycle import ResourceScope
    from scientific_core.resources import ResourceGroup
    from scientific_core.tasks import Status
    global _running
    active = {}
    try:
        with ResourceScope() as scope:
            _pump(ResourceGroup(host, scope, host.limits).queue(), active, Status)
    except BaseException as exc:
        # Never strand waiters if the SDK or OS rejects the queue itself.
        with _lock:
            failed = [job for _, job in active.values()] + list(_incoming)
            _incoming.clear()
            _running = False
        for job in failed:
            if not job.done():
                job.set_exception(exc)


def _pump(queue, active, status):
    global _running
    counter = 0
    while True:
        with _lock:
            if not active and not _incoming:
                _running = False
                return
            # Preserve serialization within a dialog's mutable draft/cache.
            # Independent dialogs can execute concurrently under Core.
            for _ in range(len(_incoming)):
                job = _incoming.popleft()
                if job.cancelled():
                    continue
                if job.owner in active:
                    _incoming.append(job)
                    continue
                counter += 1
                active[job.owner] = (str(counter), job)
            _wake.clear()
        sample()
        for key, job in tuple(active.values()):
            if not job.submitted:
                job.submitted = True
                queue.submit(key, job.invoke, workload=job.owner.priority,
                             memory_bytes=job.memory)
            elif job.cancelled() and queue.get(key).status is status.PENDING:
                queue.cancel(key)
        queue.poll()
        for owner, (key, job) in tuple(active.items()):
            task = queue.get(key)
            if task.status not in (status.SUCCEEDED, status.FAILED, status.CANCELLED):
                continue
            if task.status is not status.CANCELLED:
                job.report = queue.resource_report(key)
            # Windows can briefly deny access to the shared ledger during
            # replacement. Only resubmit an unstarted request, never work
            # that raised an exception or already produced a result.
            if (task.status is status.FAILED and job.report.status == "admission_failed"
                    and "PermissionError" in task.error and not job.running()
                    and not job.cancelled() and job.admission_retries < 2):
                job.admission_retries += 1
                job.submitted = False
                counter += 1
                active[owner] = (str(counter), job)
                continue
            del active[owner]
            if task.status is status.SUCCEEDED:
                value = queue.take_result(key)
                if not job.cancelled():
                    job.set_result(value)
            elif not job.cancelled():
                job.set_exception(getattr(job, "failure", RuntimeError(task.error)))
        if active:
            _wake.wait(.015)


def run_batch(work, input_bytes):
    """Keep synchronous calls on the caller's thread when immediately admitted."""
    host = shared_host()
    if host is None:
        return work()
    from scientific_core.runtime import current_execution
    from scientific_core.resources import MachineError, Resources, ResourceBusy, ResourceGroup
    from scientific_core.lifecycle import ResourceScope
    try:
        current_execution()
    except RuntimeError:
        pass
    else:
        # A dialog already owns its slot. Never queue behind ourselves.
        return work()
    sample()
    memory = max(_share(host), 3 * input_bytes + 3 * 65536)
    if memory > host.limits.memory_bytes:
        raise MemoryError("Request exceeds the Core working memory budget.")
    started = False

    def invoke(context):
        nonlocal started
        started = True
        return work()

    with ResourceScope() as scope:
        group = ResourceGroup(host, scope, host.limits)
        try:
            return group.run(invoke, request=Resources(slots=1, memory_bytes=memory), workload="batch")
        except ResourceBusy:
            if started:
                raise
        except MachineError as error:
            if started or not isinstance(error.__cause__, PermissionError):
                raise
    # Core's pending queue handles contention and retries, without busy waiting.
    return Worker("batch").request(work, memory).result()


def _share(host):
    return host.limits.memory_bytes // max(2, host.limits.slots)


class Worker:
    """A serial submission source, not a dedicated pool on current Core."""
    def __init__(self, priority="foreground"):
        self.priority = priority
        self._legacy = None

    def submit(self, fn, /, *args, **kwargs):
        return self.request(partial(fn, *args, **kwargs))

    def request(self, work, memory_bytes=None):
        global _running
        host = shared_host()
        if host is None:
            if self._legacy is None:
                self._legacy = ThreadPoolExecutor(1)
            return self._legacy.submit(work)
        # SDK checkpoint serialization must hold the encoded result and
        # streaming workspace together. A grant is a limit, not preallocation.
        if memory_bytes is None:
            memory_bytes = _share(host)
        if not 0 <= memory_bytes <= host.limits.memory_bytes:
            raise MemoryError("Request exceeds the Core working memory budget.")
        job = _Job(self, work, memory_bytes)
        with _lock:
            _incoming.append(job)
            if not _running:
                _collector.submit(_collect, host)
                _running = True
            _wake.set()
        return job

    def shutdown(self, *, wait=False, cancel_futures=True):
        if self._legacy:
            self._legacy.shutdown(wait=wait, cancel_futures=cancel_futures)
        if cancel_futures:
            with _lock:
                queued = [job for job in _incoming if job.owner is self]
            for job in queued:
                job.cancel()
