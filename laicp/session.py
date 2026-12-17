"""One local workbench session, independent of the GUI and file dialogs."""

from copy import deepcopy
from pathlib import Path

from .analysis import sparkline
from .adapter import CoreAnalysis, automatic, export_options, read_iolite, read_trace
from .archive import read_archive
from .history import History
from .series import demo_project, empty_project, new_project, require, validate, validate_raw


LOCKED_INTERVALS = ("Подтверждённые границы защищены. Снимите флажок «Защита принятых границ» "
                    "на вкладке «Интервалы» справа.")


def _analyze(raw: dict, settings: dict, *, raw_bytes: bytes, check_raw: bool = False) -> CoreAnalysis:
    try:
        if check_raw:
            validate_raw(raw)
        validate(raw, settings)
        return CoreAnalysis(raw, settings, _payload=raw_bytes)
    except (TypeError, KeyError, IndexError, AttributeError) as error:
        raise ValueError("Некорректная структура проекта.") from error


class Session:
    """Read results from analysis. Start each edit with a copy from history.settings."""

    def __init__(self, history: History | None = None):
        self.lock_intervals = False
        self.open(empty_project() if history is None else history)

    @classmethod
    def demo(cls):
        return cls(demo_project())

    def open(self, history: History) -> None:
        raw = history.raw
        analysis = _analyze(raw, history.settings, raw_bytes=history.raw_bytes, check_raw=True)
        plots = [sparkline(tr) for tr in raw["traces"]]
        self.raw = raw
        self.history = history
        self.plots = plots
        self.analysis = analysis

    def load(self, data: bytes) -> None:
        self.open(History.load(data))

    def import_iolite(self, path: Path, kind: str = "auto",
                      laser: float | None = None, speed: float | None = None) -> None:
        path = Path(path)
        files = {path.name: path.read_bytes()} if path.suffix.casefold() == ".pxp" else read_archive(path)
        result = read_iolite(files, path.stem, kind, laser, speed)
        self.open(History(result["raw"], result["settings"]))

    def import_files(self, files: list[tuple[str, bytes]], kind: str = "spot",
                     laser: float | None = None, speed: float | None = None, *, background="local") -> None:
        require(0 < len(files) <= 500, "Выберите до 500 файлов одной серии.")
        traces = []
        for name, data in files:
            try:
                traces.append(read_trace(name, data))
            except ValueError as exc:
                raise ValueError(f"{name} · {exc}") from exc
        self.open(new_project(traces, kind, laser, speed, background=background))

    def intervals_locked(self, index: int) -> bool:
        return self.lock_intervals and not self.analysis.items[index]["auto"]

    def edit(self, settings: dict, *, removed: int | None = None) -> None:
        analysis = _analyze(self.raw, deepcopy(settings), raw_bytes=self.history.raw_bytes)
        if self.lock_intervals:
            # Compare with the last committed snapshot. Only an explicit deletion
            # moves later indices, while new intervals are appended to the list.
            previous = self.history.settings["items"]
            if removed is not None:
                require(type(removed) is int and 0 <= removed < len(previous) and
                        len(analysis.items) == len(previous) - 1, LOCKED_INTERVALS)
                previous.pop(removed)
            require(len(analysis.items) >= len(previous), LOCKED_INTERVALS)
            for old, new in zip(previous, analysis.items):
                if not old["auto"]:
                    require(not new["auto"] and all(old[key] == new[key] for key in ("trace", "bg", "signal")),
                            LOCKED_INTERVALS)
        revision = self.history.revision
        self.history.commit(analysis.settings)
        # History compares the serialized settings (1 and 1.0 are distinct).
        if self.history.revision != revision or self.analysis.settings != analysis.settings:
            self.analysis = analysis

    def check_index(self, i: int) -> None:
        require(self.analysis.items, "В проекте нет измерений. Сначала импортируйте данные.")
        require(type(i) is int and 0 <= i < len(self.analysis.items), "Выберите анализ.")

    def auto(self, i: int) -> None:
        self.check_index(i)
        require(not self.intervals_locked(i), LOCKED_INTERVALS)
        settings = self.history.settings
        item = settings["items"][i]
        item["bg"], item["signal"] = automatic(self.analysis.trace(i))
        item["auto"] = True
        if item.get("periods"):
            self.analysis.fork(settings).profile(i, item["periods"])
        self.edit(settings)

    def _navigate(self, step, reverse) -> None:
        step()
        try:
            self.analysis = _analyze(self.raw, self.history.settings, raw_bytes=self.history.raw_bytes)
        except ValueError:
            # A restored checkpoint may have an invalid historical selection.
            reverse()
            raise

    def undo(self) -> None:
        if self.history.can_undo:
            self._navigate(self.history.undo, self.history.redo)

    def redo(self) -> None:
        if self.history.can_redo:
            self._navigate(self.history.redo, self.history.undo)

    def export(self, op: str, i: int, c: str, periods: int = 0, *, result_label=None, unit="ppm") -> bytes:
        a = self.analysis
        if op == "save":
            return self.history.dump()
        require(op in ("csv", "profile_csv", "fft_csv", "drift_csv", "pairs_csv", "xlsx", "iolite_xlsx"),
                "Неизвестный формат экспорта.")
        self.check_index(i)
        if op in ("xlsx","fft_csv"):
            require(c in a.trace(i)["channels"], "Укажите канал для выбранного анализа.")
        return a.batch(op, i, c, periods, **export_options(result_label, unit))[0]
