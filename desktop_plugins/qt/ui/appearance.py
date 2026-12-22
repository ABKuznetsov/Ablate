"""User interface preferences, independent of the current application style."""
import os
from pathlib import Path

from PySide6.QtCore import QFile, QSettings as _QtSettings

from launcher.fast_start import sci_root
from laicp import folders


MIN_SCALE, MAX_SCALE, STEP = 80, 150, 5
_TEXT = "appearance/text"
_TABLES = "appearance/tables"
_BUTTONS = "appearance/buttons"
_LANGUAGE = "appearance/language"
_MIGRATED = "migration/nativeAppearanceV1"
_KEYS = {_TABLES, _TEXT, _BUTTONS, _LANGUAGE, "display/concentration",
         "graphs/grid", "graphs/line_width", "graphs/axis_scale", "graphs/sample_scale", "graphs/log",
         "export/format", "export/width", "export/dpi", "export/language"}


def _native_profile():
    # Ablate.exe explicitly exports ABLATE_SCI_ROOT even for a normal installation.
    root = os.environ.get("ABLATE_SCI_ROOT")
    default = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Sci"
    return not os.environ.get("ABLATE_LOCAL_DATA_DIR") and (not root or sci_root() == default)


def interface_dir() -> Path:
    override = os.environ.get("ABLATE_LOCAL_DATA_DIR")
    return Path(override).expanduser() if override else sci_root() / "apps" / "ablate"


def layout_file(name: str) -> Path:
    """Keep window geometry and navigation independent of drafts and recent folders."""
    if name not in ("windows.ini", "navigation.ini"):
        raise ValueError(name)
    target = interface_dir() / name
    if not target.exists():
        old = folders.local_dir() / name
        if _native_profile() and os.environ.get("LOCALAPPDATA"):
            old = Path(os.environ["LOCALAPPDATA"]) / "SCI" / "Ablate" / name
        if old != target and old.is_file() and not old.is_symlink():
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
            except OSError:
                return target
            # QFile.copy never replaces an existing destination, including in a launch race.
            QFile.copy(str(old), str(target))
    return target


def _legacy(organization, application):
    # Explicit roots represent portable or isolated profiles. Leave the host profile alone.
    if not _native_profile():
        return None
    return _QtSettings(organization, application)


class QSettings(_QtSettings):
    """INI-backed appearance store. Constructor arguments identify the old native store only."""
    def __init__(self, organization, application):
        super().__init__(str(interface_dir() / "appearance.ini"), _QtSettings.IniFormat)
        if self.contains(_MIGRATED) or self.status() != _QtSettings.Status.NoError:
            return
        old = _legacy(organization, application)
        if old is None:
            return
        old.setFallbacksEnabled(False)
        values = {k: old.value(k) for k in old.allKeys()
                  if k in _KEYS or k.startswith(("panels/v1/", "columns/v1/"))}
        if old.status() != _QtSettings.Status.NoError:
            return
        for key, value in values.items():
            if not self.contains(key):
                self.setValue(key, value)
        # A panel reset deliberately removes its key. Never restore that key on a later launch.
        self.setValue(_MIGRATED, True)
        self.sync()


def _scale(value):
    if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 3:
        value = int(value)
    if type(value) is int and MIN_SCALE <= value <= MAX_SCALE and value % STEP == 0:
        return value
    return 100


def scales() -> tuple[int, int]:
    settings = QSettings("SCI", "Ablate")
    return _scale(settings.value(_TEXT)), _scale(settings.value(_BUTTONS))


def table_scale():
    return _scale(QSettings("SCI", "Ablate").value(_TABLES))


def save_table_scale(value):
    if type(value) is not int or value != _scale(value):
        raise ValueError("Укажите масштаб от 80 до 150 % с шагом 5 %.")
    _store({_TABLES: value})


def concentration_unit():
    from laicp.units import UNITS
    value = QSettings("SCI", "Ablate").value("display/concentration", "ppm")
    return value if isinstance(value, str) and value in UNITS else "ppm"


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
