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

    def load(self, *, kind="auto", laser=None, speed=None, background="local", auto_mark=False, gases=None):
        session = Session()
        if self.kind == "project":
            session.load_path(self.project_path)
        elif self.kind == "iolite":
            session.import_iolite(self.paths[0], kind, laser, speed, auto_mark=auto_mark, gases=gases)
        elif self.kind == "tables":
            recordings = [(path.name, path.read_bytes()) for path in self.paths]
            session.import_files(recordings, kind, laser, speed, background=background,
                                 auto_mark=auto_mark, gases=gases)
        return session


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
    if len(paths) > 500 or suffixes - TABLES:
        raise ValueError("Выберите проект Ablate, эксперимент Iolite или до 500 таблиц CSV, TSV и TXT.")
    return ProjectInput("tables", tuple(sorted(paths, key=_natural)))

