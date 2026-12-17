"""User interface preferences, independent of the current application style."""
from PySide6.QtCore import QSettings


MIN_SCALE, MAX_SCALE, STEP = 80, 150, 5
_TEXT = "appearance/text"
_BUTTONS = "appearance/buttons"
_LANGUAGE = "appearance/language"


def _scale(value):
    if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 3:
        value = int(value)
    if type(value) is int and MIN_SCALE <= value <= MAX_SCALE and value % STEP == 0:
        return value
    return 100


def scales() -> tuple[int, int]:
    settings = QSettings("SCI", "Ablate")
    return _scale(settings.value(_TEXT)), _scale(settings.value(_BUTTONS))


def concentration_unit():
    from .units import UNITS
    value = QSettings("SCI", "Ablate").value("display/concentration", "ppm")
    return value if value in UNITS else "ppm"


def save_unit(unit):
    _store({"display/concentration": unit})


def _language_code(code):
    return (isinstance(code, str) and len(code) == 2 and code.isascii()
            and code.isalpha() and code.islower())


def language(available=None) -> str:
    """Resolve the saved preference against enabled language packs, when known."""
    code = QSettings("SCI", "Ablate").value(_LANGUAGE)
    if _language_code(code) and (available is None or code in available):
        return code
    return "ru" if available is None or "ru" in available else "en"


def _store(values):
    settings = QSettings("SCI", "Ablate")
    for key, value in values.items():
        settings.setValue(key, value)
    settings.sync()
    if settings.status() != QSettings.Status.NoError:
        raise OSError("Не удалось сохранить настройки интерфейса.")


def save_scales(text: int, buttons: int):
    if any(type(n) is not int or n != _scale(n) for n in (text, buttons)):
        raise ValueError("Укажите масштаб от 80 до 150 % с шагом 5 %.")
    _store({_TEXT: text, _BUTTONS: buttons})


def save_language(code: str):
    if not _language_code(code):
        raise ValueError("Укажите двухбуквенный код языка.")
    _store({_LANGUAGE: code})
