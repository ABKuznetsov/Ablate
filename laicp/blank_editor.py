"""Presentation values shared by the blank editors."""
from . import blanks
from .notation import isotope

_HINT = ("В тренд включайте только приборный фон при выключенном лазере. "
         "Исключите переходы и загрязнения. Локальный фон проб не изменится.")
_HINT_EN = ("Only use a laser-off instrument blank for the series trend. "
            "Exclude transitions and contamination. Local sample backgrounds are unaffected.")
_ANCHOR = "Использовать в тренде фона серии"


_CLEAR = "Снять все исключения фона"


def _values(a, i, start, end, clear=False):
    _, rows = blanks.inspect(a, i, start, end, clear_masks=clear)
    return [[isotope(key), str(n), *("—" if x is None else f"{x:.7g}" for x in values)]
            for key, n, *values in rows]


def _headers(channel, mean):
    return [channel, "N", mean + ", CPS", "SD, CPS", "2SE, CPS", "RSD, %"]
