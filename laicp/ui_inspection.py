"""Presentation data and common actions for the series check."""
from math import isfinite

from .inspection import inspect_series
from .notation import isotope


TITLE = ("Проверка серии", "Series check")
FIELDS = {
    "channel": ("Канал", "Channel"),
    "calibration": ("Проверять калибровку", "Check calibration"),
    "min_count": ("Мин. N", "Minimum N"),
    "rsd_limit": ("RSD выше, %", "RSD above, %"),
    "saturation": ("Порог CPS", "CPS threshold"),
}
ACTIONS = {
    "check": ("Проверить", "Check"),
    "filter": ("Показать в списке", "Show in list"),
    "jump": ("К сигналу", "Go to signal"),
    "close": ("Закрыть", "Close"),
}
HEADERS = (("№", "#"), ("Измерение", "Measurement"), ("Канал", "Channel"), ("Замечания", "Issues"))
HINT = ("Пороги служат для просмотра исходных CPS. Неоднородность материала и редкий счёт могут повышать RSD. "
        "Проверка не исключает данные.", "Thresholds help review raw CPS. Heterogeneity and low counts can raise RSD. "
        "The check preserves all data.")
STALE = ("Нажмите «Проверить» для обновления.", "Choose Check to refresh.")


def result(a, states, options):
    n, rsd, cps = (options[key] for key in ("min_count", "rsd_limit", "saturation"))
    if (type(n) is not int or not 2 <= n <= 1_000_000 or
            not (isfinite(rsd) and 0 <= rsd <= 100_000 and isfinite(cps) and 0 <= cps <= 1e14)):
        raise ValueError("Проверьте пределы N, RSD и CPS.")
    rows = list(inspect_series(a, states, **options))
    total = sum(item.get("included", True) and item.get("role") != "blank" for item in a.items)
    flagged = {i for i, _, _ in rows}
    return rows, total, flagged


def display_row(a, row):
    index, channel, warning = row
    return str(index+1), a.items[index]["name"], isotope(channel) if channel else "—", warning

