"""Shared shortcuts and measurement navigation. Portable single-key names."""
from . import ui_preferences
from .language import tr


KEY = "shortcuts/v1"
ACTIONS = {
    "prev": ("Предыдущее измерение", "Up"),
    "next": ("Следующее измерение", "Down"),
    "accept": ("Принять и далее", "Return"),
    "bg": ("Выбрать фон", "B"),
    "signal": ("Выбрать сигнал", "S"),
    "mask": ("Исключить участок", "X"),
    "auto": ("Подобрать интервалы", "A"),
    "fit": ("Вписать график", "F"),
    "log": ("Логарифмическая шкала", "L"),
    "heat": ("Тепловая карта", "H"),
    "warning": ("Следующее предупреждение", "N"),
    "copy": ("Скопировать интервалы", "Ctrl+C"),
    "paste": ("Вставить интервалы", "Ctrl+V"),
}
DEFAULTS = {action: spec[1] for action, spec in ACTIONS.items()}
# Keep file, processing and view actions, dialog navigation and standard editing shortcuts available.
_RESERVED = frozenset("""
Esc F1 F2 Tab Backtab Shift+Tab Ctrl+, Ctrl+0 Alt+F4 Ctrl+A Ctrl+X Ctrl+W Ctrl+N Ctrl+O Ctrl+S Ctrl+Shift+S Ctrl+Shift+L
Ctrl+I Ctrl+Q Ctrl+B Ctrl+Z Ctrl+Y Ctrl+Shift+Z Ctrl+M Ctrl+Shift+O Ctrl+J Ctrl+F Ctrl+D Ctrl+G
Ctrl+Shift+F Alt+Left Alt+Right Ctrl+Shift+K Ctrl+Shift+A Ctrl+K Ctrl+H Ctrl+L Ctrl+R Ctrl+T Ctrl+E Ctrl+Shift+P Ctrl+P
""".split())


def validate(mapping, portable=None):
    if set(mapping) != set(DEFAULTS):
        raise ValueError(tr("Недопустимое сочетание клавиш."))
    seen = {}
    for action, value in mapping.items():
        if not isinstance(value, str) or len(value) > 80:
            raise ValueError(tr("Недопустимое сочетание клавиш."))
        if not value:
            continue
        if (not value.isprintable() or ", " in value or value.strip() != value
                or (portable is not None and not portable(value))):
            raise ValueError(tr("Нужно одно сочетание клавиш."))
        key = value.removeprefix("Num+").replace("Enter", "Return")
        if key in _RESERVED or key in ("Ctrl+C", "Ctrl+V") and key != DEFAULTS[action]:
            raise ValueError(key + " · " + tr("Эта комбинация занята основной командой."))
        if key in seen:
            raise ValueError(key + " · " + tr(ACTIONS[seen[key]][0]) + " / " + tr(ACTIONS[action][0]))
        seen[key] = action
    return mapping


def bindings(legacy=None, portable=None):
    overrides = ui_preferences.read(KEY, legacy)
    try:
        return validate({k: overrides.get(k, v) for k, v in DEFAULTS.items()}, portable)
    except ValueError:
        return DEFAULTS.copy()


def save(values):
    ui_preferences.write(KEY, validate(values))


def step(visible, current, action, states, flagged=()):
    keys = list(visible)
    if action == "prev":
        keys.reverse()
    if current in keys:
        pos = keys.index(current)
        keys = keys[pos+1:] + keys[:pos]
    if action == "warning":
        keys = [i for i in keys if states[i] in ("attention", "stale", "error", "unchecked",
                                                "partial", "qc_warning", "not_calculated", "unmarked")
                or i in flagged]
    return keys[0] if keys else None


def copy_intervals(a, index):
    time = a.trace(index)["time"]
    return {key: [time[j] for j in a.items[index][key]] for key in ("bg", "signal")}

