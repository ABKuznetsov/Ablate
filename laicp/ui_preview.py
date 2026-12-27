"""One replaceable Core preview per dialog, with GUI-thread delivery."""
from functools import partial

from scientific_core.tasks import LatestPreview
from .workload import Worker, shared_host


class PreviewQueue:
    """Deliver Core PreviewResult for read-only work or a Future for SDK commands."""
    def __init__(self, *, priority=None, worker=None):
        # Draft computations can publish private SDK commands. They need a
        # regular Core worker, as LatestPreview enforces prepare-only work.
        self.owned = priority is not None
        self.executor = Worker(priority) if self.owned else worker
        self.job = self.pending = None
        self.callback = self.worker = self.scope = None
        self.memory = 0
        self.disposed = False

    @property
    def busy(self):
        return self.pending is not None or self.job is not None or self.worker is not None

    def request(self, callback, fn, *args, **kwargs):
        if self.disposed:
            return
        work = partial(fn, *args, **kwargs)
        if self.executor:
            self.cancel()
            self.pending = work
            self.callback = callback
            self.arm()
            return
        if self.worker is None:
            host = shared_host()
            group = None
            if host is not None:
                from scientific_core.lifecycle import ResourceScope
                from scientific_core.resources import ResourceGroup
                self.scope = ResourceScope()
                group = ResourceGroup(host, self.scope, host.limits)
                self.memory = host.limits.memory_bytes // max(2, host.limits.slots)
            self.worker = LatestPreview(resource_group=group)
        self.worker.request(lambda context: work(), memory_bytes=self.memory)
        self.callback = callback
        self.arm()

    def processing(self, desktop, draft, done):
        """Only the current revision and measurement may receive a finished draft."""
        def deliver(result):
            if draft.original is desktop.session.analysis and draft.index == desktop.index:
                done(result)
        self.request(deliver, draft.compute)

    def cancel(self):
        self.callback = self.pending = None
        if self.job is not None:
            self.job.cancel()
        if self.worker is not None:
            self.worker.cancel()

    def poll(self):
        callback = self.callback
        if self.executor:
            if self.job is not None and not self.job.done():
                return
            if self.pending is not None:
                self.job = self.executor.submit(self.pending)
                self.pending = None
                return
            result, self.job = self.job, None
            self.close()
        else:
            result = self.worker.poll()
            if not self.worker.busy:
                self.close()
        if result is not None and callback is not None:
            callback(result)

    def close(self):
        self.callback = None
        if self.worker is not None:
            self.worker.close()
            self.worker = None
        if self.scope is not None:
            self.scope.close()
            self.scope = None
        if self.disposed and self.owned:
            self.executor.shutdown()

    def dispose(self):
        self.disposed = True
        self.cancel()
        if not self.busy:
            self.close()
