"""Classify paths and stage a project before replacing the active session."""
from dataclasses import dataclass
from pathlib import Path
import re

from .session import Session


PROJECTS = frozenset((".acf", ".ablate"))
IOLITE = frozenset((".pxp", ".rar", ".zip"))
TABLES = frozenset((".csv", ".tsv", ".txt"))


def _natural(path):
    return [int(part) if part.isdecimal() else part for part in re.split(r"(\d+)", str(path).casefold())]


@dataclass(frozen=True)
class ProjectInput:
    kind: str
    paths: tuple[Path, ...]

    @property
    def project_path(self):
        return self.paths[0] if self.kind == "project" else None

    def load(self, *, kind="auto", laser=None, speed=None, background="local", auto_mark=False, gases=None,
             progress=None, checkpoint=None):
        session = Session()
        if self.kind == "project":
            session.load_path(self.project_path)
        elif self.kind == "iolite":
            session.import_iolite(self.paths[0], kind, laser, speed, auto_mark=auto_mark, gases=gases)
        elif self.kind == "tables":
            recordings = ((path.name, path.read_bytes()) for path in self.paths)
            session.import_files(recordings, kind, laser, speed, background=background,
                                 auto_mark=auto_mark, gases=gases, progress=progress, checkpoint=checkpoint)
        return session


class BatchJob:
    """Stage results off the GUI thread. The dialog owns cancellation."""
    title = ("Пакетная обработка", "Batch processing")
    finishing = ("Подготовка результатов…", "Preparing results…")

    def __init__(self, total, work, *args, **options):
        from threading import Event
        from .workload import Worker
        self.total = total
        self.completed = 0
        self._stop = Event()
        self._worker = Worker("batch")
        self.future = self._worker.submit(work, *args, progress=self._progress,
                                          checkpoint=self._checkpoint, **options)

    def _checkpoint(self):
        if self._stop.is_set():
            from concurrent.futures import CancelledError
            raise CancelledError()

    def _progress(self, count):
        self.completed = count

    def progress(self):
        done = self.future.done()
        n = self.completed
        label = self.finishing if n == self.total else (f"{n} / {self.total}",) * 2
        return n, label, done

    def present(self, dialog):
        """Always stop remaining work when the desktop closes its progress dialog."""
        try:
            return dialog(self)
        finally:
            self.close()

    def close(self):
        self._stop.set()
        self.future.cancel()
        self._worker.shutdown()


class TableImport(BatchJob):
    title = ("Загрузка таблиц", "Loading tables")
    finishing = ("Подготовка проекта…", "Preparing project…")

    def __init__(self, contract, request, **options):
        super().__init__(len(request.paths), contract.stage_project, request, **options)


def project_input(paths):
    paths = tuple(map(Path, paths))
    if not paths:
        return ProjectInput("empty", ())
    if len(paths) == 1 and paths[0].is_dir():
        paths = tuple(path for path in paths[0].iterdir()
                      if path.is_file() and path.suffix.casefold() == ".csv")
        if not paths:
            raise ValueError("В папке нет таблиц CSV.")
    suffixes = {path.suffix.casefold() for path in paths}
    if suffixes & PROJECTS:
        if len(paths) != 1:
            raise ValueError("Откройте один проект Ablate.")
        return ProjectInput("project", paths)
    if suffixes & IOLITE:
        if len(paths) != 1:
            raise ValueError("Откройте один архив или проект Iolite.")
        return ProjectInput("iolite", paths)
    if suffixes - TABLES:
        raise ValueError("Выберите проект Ablate, эксперимент Iolite или таблицы CSV, TSV и TXT.")
    return ProjectInput("tables", tuple(sorted(paths, key=_natural)))

