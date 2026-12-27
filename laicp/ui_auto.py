"""Shared options and measurement scope for automatic interval processing."""
from dataclasses import dataclass

from . import auto_spikes
from .auto_intervals import validate_margins


TITLE = ("Авторазметка", "Automatic intervals")
OPERATIONS = {
    "mark": ("Подобрать фон и сигнал", "Find background and signal"),
    "review": ("Проверить выбросы в заданных границах", "Review spikes in existing intervals"),
}
SCOPES = {
    "current": ("Текущее измерение", "Current measurement"),
    "selected": ("Выделенные в дереве", "Selected measurements"),
    "unmarked": ("Без заданных границ", "Without intervals"),
    "all": ("Вся серия", "Entire series"),
}
LABELS = {
    "operation": ("Операция", "Operation"),
    "scope": ("Измерения", "Measurements"),
    "windows": ("Границы", "Intervals"),
    "spikes": ("Выбросы", "Spikes"),
    "protect": ("Защита принятых границ", "Lock confirmed intervals"),
    "limit": ("Останавливать сигнал точек при смене состава", "Stop spot signals at composition change"),
    "margins": ("Отступы внутрь окон, с", "Inward margins, s"),
    "background": ("Фон", "Background"),
    "signal": ("Сигнал", "Signal"),
    "leading": ("С начала", "From start"),
    "trailing": ("С конца", "From end"),
    "search_spikes": ("Искать выбросы при авторазметке", "Detect spikes during automatic marking"),
    "level": ("Чувствительность", "Sensitivity"),
    "policy": ("При обнаружении выбросов", "When spikes are found"),
    "save": ("Сохранить настройки", "Save settings"),
    "run": ("Выполнить", "Run"),
    "cancel": ("Отмена", "Cancel"),
}
NOTES = {
    "review": ("Проверка сохраняет границы и предлагает просмотреть найденные выбросы.",
               "Review keeps the intervals and asks you to inspect detected spikes."),
    "batch": ("При авторазметке серии для холостых проб проверяются выбросы фона.",
              "In batch marking, instrument blanks are checked for background spikes."),
    "plugin": ("Подключённый плагин размечает текущее измерение по собственным настройкам.",
               "The active plugin marks the current measurement with its own settings."),
}


def apply_request(owner, lock_changed, request, current):
    if lock_changed:
        owner.refresh()
    if request is not None:
        operation, scope, indices = request
        if operation == "review":
            owner.review_spikes(indices)
        elif scope == "current":
            current()
        else:
            owner.auto_batch(indices)


def run_batch(owner, indices, *, review, notify, text):
    """Apply one validated result on the UI thread, ignoring cancelled jobs."""
    try:
        result = owner.contract.auto_intervals(indices, ask_spikes=owner.ask_spikes, review=review,
                                               run_job=owner._run_job)
    except (ValueError, OSError) as exc:
        return owner.error(exc)
    if result is None:
        return
    added = result["exclusions"]
    if review:
        fields = [(text("Подозрительные участки", "Suspect ranges"), result["candidates"])]
    else:
        fields = [(text("Предложены интервалы", "Suggested intervals"), len(result["applied"])),
                  (text("Пропущено", "Skipped"), len(result["skipped"]))]
    if review or added:
        fields.append((text("Исключено участков", "Ranges excluded"), added))
    status = "   ·   ".join(f"{label} · {value}" for label, value in fields)
    if added or result.get("applied"):
        owner.refresh()
        status += "   ·   " + text("Отмена", "Undo") + " Ctrl+Z"
    notify(status)


def unmarked(items):
    return [i for i, item in enumerate(items) if item.get("unmarked") and not item["bg"] and not item["signal"]]


def scope_keys(operation):
    return tuple(key for key in SCOPES if key != "unmarked" or operation == "mark")


def parse_margins(texts):
    try:
        margins = tuple(tuple(float(value.replace(",", ".")) for value in pair) for pair in texts)
    except ValueError as exc:
        raise ValueError("Укажите четыре неотрицательных отступа в секундах.") from exc
    return validate_margins(margins)


@dataclass(frozen=True)
class Scope:
    indices: tuple[int, ...]
    eligible: int


@dataclass(frozen=True)
class IntervalState:
    level: bool
    policy: bool
    note: tuple | None
    status: tuple
    enabled: bool


class AutoIntervals:
    def __init__(self, contract, current, selected, *, plugin=False):
        self.contract = contract
        self.current = current
        self.selected = tuple(dict.fromkeys(selected))
        self.plugin = plugin

    def state(self, operation, scope, protect, search):
        selection = self.scope(operation, scope, protect, search)
        active = search and not self.plugin
        counts = selection.eligible, len(selection.indices)
        return IntervalState(operation == "review" or active, operation == "mark" and active,
                             self.note(operation, scope, search),
                             ("Подходит {0} из {1}".format(*counts), "{0} of {1} eligible".format(*counts)),
                             bool(selection.eligible))

    def submit(self, operation, scope, execute, protect, search, level, policy, limit, margins):
        selection = self.scope(operation, scope, protect, search) if execute else None
        if selection is not None and not selection.eligible:
            return None
        changed = self.save(level, policy, protect, limit, search_spikes=search, margins=parse_margins(margins))
        return changed, (operation, scope, selection.indices) if execute else None

    def initial_operation(self, scope):
        item = self.contract.snapshot().changes["measurement"]
        return "review" if scope == "current" and item and item["role"] == "blank" else "mark"

    def scope(self, operation, scope, protect, search_spikes=True):
        items = self.contract.dispatch("list_regions")
        if scope == "current":
            indices = (self.current,) if 0 <= self.current < len(items) else ()
        elif scope == "selected":
            indices = tuple(i for i in self.selected if 0 <= i < len(items))
        elif scope == "unmarked":
            indices = tuple(i for i, row in enumerate(items)
                            if not row["marked"] and not any(row["bounds"].values()))
        else:
            indices = tuple(range(len(items)))
        if operation == "review":
            eligible = sum(bool(items[i].get("role") == "blank" or (items[i]["bg"] and items[i]["signal"]))
                           for i in indices)
        elif self.plugin and scope != "current":
            eligible = 0
        else:
            eligible = sum(scope != "current" and search_spikes if items[i].get("role") == "blank"
                           else not protect or items[i]["auto"] for i in indices)
        return Scope(indices, eligible)

    def note(self, operation, scope, search_spikes=True):
        if operation == "review":
            return NOTES["review"]
        if self.plugin:
            return NOTES["plugin"]
        return NOTES["batch"] if scope != "current" and search_spikes else None

    def save(self, level, policy, protect, limit, *, search_spikes=None, margins=None):
        auto_spikes.configure(level, policy, search_spikes=search_spikes, margins=margins)
        changed = self.contract.snapshot().changes["interval_policy"]["protect"] != protect
        self.contract.dispatch("set_interval_policy", protect=protect, limit_spots=limit)
        return changed

