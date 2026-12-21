"""Uniform, contiguous instrument packets. Persist before exposing a trace."""
from array import array
import math
from pathlib import Path
import re

from scientific_display.workload import shared_host


class Recording:
    """Context manager for a new or interrupted acquisition, in seconds and CPS."""
    def __init__(self, directory, channels, *, step, start=0., create=False):
        self.directory = Path(directory)
        self.channels = tuple(channels)
        if (not self.channels or len(set(self.channels)) != len(self.channels)
                or any(not re.fullmatch(r"[A-Z][a-z]?[0-9]{0,3}", c) for c in self.channels)
                or not math.isfinite(step) or step <= 0 or not math.isfinite(start)):
            raise ValueError("Проверьте каналы, начало и шаг записи.")
        self.step, self.start, self.create = float(step), float(start), create
        self.stream = self.scope = None

    def __enter__(self):
        from scientific_core.lifecycle import ResourceScope
        from scientific_core.resources import ResourceGroup
        host = shared_host()
        if host is None or not hasattr(ResourceGroup, "recording"):
            raise ValueError("Обновите Scientific Core для потоковой записи.")
        if self.scope is not None:
            raise RuntimeError("Запись уже открыта.")
        self.scope = ResourceScope()
        try:
            group = ResourceGroup(host, self.scope, host.limits)
            self.stream = group.recording(self.directory, "ablate.cps", self.channels, 8192,
                                          create=self.create, format="d", step=self.step, start=self.start,
                                          segment_bytes=8 << 20, max_batch=4096, max_bytes=8 << 30)
        except BaseException:
            self.close()
            raise
        return self

    @property
    def position(self):
        return self.stream.usage().registered

    def append(self, first, channels):
        if set(channels) != set(self.channels) or first != self.position:
            raise ValueError("Нарушена последовательность отсчётов или изменился набор каналов.")
        data = {k: array("d", channels[k]) for k in self.channels}
        n = len(data[self.channels[0]])
        if (not 1 <= n <= 4096 or any(len(row) != n or not all(abs(v) < 1e30 for v in row)
                                     for row in data.values())):
            raise ValueError("Нужно от 1 до 4096 конечных значений на каждом канале.")
        return self.stream.offer(data, first=first)

    def trace(self, name):
        """Freeze only complete packets up to this call. Never interpolate a lost sample."""
        end = self.position
        if end < 4:
            raise ValueError("Нужно хотя бы четыре отсчёта.")
        times, data = [], {k: [] for k in self.channels}
        while len(times) < end:
            packet = self.stream.read(len(times))
            if not hasattr(packet, "channels") or packet.breaks or packet.first != len(times):
                raise ValueError("В записи есть пропуск. Разделите её на непрерывные измерения.")
            times.extend(packet.times)
            for k in self.channels:
                data[k].extend(array("d", packet.channels[k]))
        return dict(name=name, source=self.directory.name, time=times, channels=data)

    def close(self):
        if self.scope is not None:
            self.scope.close()
            self.scope = self.stream = None

    def __exit__(self, *_):
        self.close()


def capture(lines, directory, output, *, step, name, resume=False):
    """JSON Lines input from a trusted instrument adapter. Never overwrite an ACF."""
    import json
    from .session import Session
    if Path(output).exists():
        raise FileExistsError(output)
    records = (json.loads(row) for row in lines if row.strip())
    header = next(records, None)
    if not isinstance(header, dict) or not isinstance(header.get("channels"), list):
        raise ValueError("В первой строке укажите список channels.")
    with Recording(directory, header["channels"], step=step, start=header.get("start", 0.),
                   create=not resume) as recording:
        for packet in records:
            if not isinstance(packet, dict) or not isinstance(packet.get("channels"), dict):
                raise ValueError("В пакете нужны номер первого отсчёта и значения каналов.")
            recording.append(packet.get("first"), packet["channels"])
            recording.stream.poll()
        session = Session()
        session.import_recording(recording, name)
        payload = session.export("save", 0, "")
    with Path(output).open("xb") as target:
        target.write(payload)
    return session
