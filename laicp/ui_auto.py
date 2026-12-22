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


class AutoIntervals:
    def __init__(self, contract, current, selected, *, plugin=False):
        self.contract = contract
        self.current = current
        self.selected = tuple(dict.fromkeys(selected))
        self.plugin = plugin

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

