"""Plain text interface catalogs. Building and reading a catalog never imports Qt."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from hashlib import sha256
import re

_language_override = ContextVar("ablate_language_override", default=None)

_EXTRA = {
    "Выделите несколько строк с Ctrl или Shift, чтобы назначить общий материал.": "Select multiple rows with Ctrl or Shift to assign the same material.",
    "Добавить спектры…": "Add spectra…",
    "Добавьте спектры образцов сравнения.": "Add comparison spectra.",
    "В дереве измерений выберите «Переместить в → Внешние стандарты».": "In the measurement tree choose Move to → External standards.",
    "Управление": "Manage",
    "Загрузить": "Load",
    "Редактировать копию…": "Edit a copy…",
    "Материал или изотоп": "Material or isotope",
    "Только каналы серии": "Measured channels only",
    "В эталоне": "Card key",
    "Выбрать материал": "Use material",
    "К выбору": "Back to list",
    "Выбрано спектров": "Selected spectra",
    "Нет совпадающих каналов": "No matching channels",
    "Нет значений": "No values",
    "В файле нет эталонов.": "No materials found in the file.",
    "Автопривязка проб только к образцам сравнения": "Auto-assign comparison samples only",
    "Ручные привязки сохраняются.": "Manual assignments are preserved.",
    "Рассчитать по эталонам…": "Calculate from standards…",
    "Выберите готовый состав из библиотеки или укажите содержание ВС и рассчитайте недостающие значения.": "Choose a library material or enter the IS concentration and calculate missing values.",
    "Авто · образцы сравнения": "Auto · comparison samples",
    "Расчёт состава по внешним эталонам": "Calculate from external standards",
    "Медиана по выделенным повторам. Заданные значения сохранены. Состав фиксируется на момент расчёта.": "Median of selected repeats. Given values are kept. This is a fixed composition.",
    "Задано": "Given",
    "Нет расчёта": "No result",
    "Сохранить в «Мои эталоны»": "Save to My materials",
    "Применить состав": "Apply composition",
    "Выделите образец сравнения.": "Select a comparison sample.",
    "Сначала задайте фон и сигнал у образцов сравнения.": "Mark background and signal on the comparison samples first.",
    "Выделите повторы одного материала и одного типа измерения.": "Select repeats of one material and acquisition type.",
    "Нужен независимый внешний стандарт того же типа.": "An independent external standard of the same acquisition type is required.",
    "Выберите канал на вкладке «Внутренние стандарты».": "Select a channel under Internal standards.",
    "У повторов разные заданные концентрации.": "The repeats have conflicting concentrations.",
    "Введите известное содержание ВС в таблице состава образца сравнения.": "Enter the known IS concentration in the comparison composition table.",
    "Нет новых концентраций. Проверьте состав эталона, ВС и чистые сигналы.": "No new concentrations. Check the standard composition, IS and net signals.",
    "Укажите новое название для рассчитанного состава.": "Enter a new name for the calculated composition.",
    "Выбросы сигнала": "Signal spikes",
    "Методика расчёта": "Calculation method",
    "Среднее Aᵢ / Iᵢ": "Mean Aᵢ / Iᵢ",
    "N отношений": "Ratio count",
    "Отношение по методике калибровки": "Ratio used by the calibration method",
    "Среднее отношений чистых сигналов по общим отсчётам с положительным сигналом ВС. Без единиц.":
        "Mean of paired net signal ratios for positive IS readings. Dimensionless.",
    "Как рассчитано": "How calculated",
    "Проверить выбросы фона": "Review background spikes",
    "Оставьте минимум два отсчёта фона.": "Keep at least two background readings.",
    "Чувствительность к выбросам": "Spike sensitivity",
    "Обычная": "Normal",
    "Повышенная": "High",
    "Только явные": "Strong only",
    "Проверить выбросы в заданных границах": "Review spikes in existing intervals",
    "Сначала выберите фон и сигнал.": "Select background and signal first.",
    "Снимите отметки с реальных пиков. Красным показан участок исключения для первого канала строки.":
        "Uncheck real peaks. Red marks the exclusion for the first channel in the row.",
    "Точки · до смены состава": "Spots · stop at composition change",
    "При совместном росте одних каналов и снижении других сократить сигнал точки. Профили сохраняются целиком.": "Shorten a spot when some channels rise while others fall. Profiles retain the full signal.",
    "Подозрительные участки": "Suspect ranges",
    "Исключено участков": "Ranges excluded",
    "Пик, CPS": "Peak, CPS",
    "Решение применяется ко всей выборке. Узкие пики профиля могут быть реальными. Исключения можно изменить или удалить.": "One choice for this selection. Narrow profile peaks can be real. Exclusions can be edited or removed.",
    "Запомнить выбор": "Remember choice",
    "Спрашивать каждый раз": "Ask each time",
    "Исключить во всех каналах": "Exclude in all channels",
    "Только в затронутых каналах": "Affected channels only",
    "Оставить без исключений": "Keep readings",
    "Образец сравнения": "Comparison sample",
    "Образцы сравнения": "Comparison samples",
    "Переместить в": "Move to",
    "Среднее исходного фона до фильтрации. Для бланка используется выбранный участок или вся запись.":
        "Mean raw background before filtering. Blanks use the selected interval or the entire acquisition.",
    "Откройте «Стандарты» и назначьте материал.": "Open Standards to assign the material.",
    "Для бланков рассчитана статистика фоновых отсчётов. Концентрации не назначаются.":
        "Blank statistics are based on background readings. Concentrations are not assigned.",
    "Устойчивого сигнала нет. Выберите фон и сигнал вручную. Границы сохранены.":
        "No sustained signal. Select background and signal manually. Boundaries were preserved.",
    "Введите границы в секундах.": "Enter bounds in seconds.",
    "Выберите границы внутри записи.": "Select bounds inside the record.",
    "Для холостой пробы нужно не меньше двух отсчётов.": "Select at least two blank readings.",
    "Стандарты…": "Standards…",
    "Обработка бланка…": "Edit blank…",
    "Обработка бланка": "Edit blank",
    "Для тренда фона": "Use for background trend",
    "Тренд фона": "Background trend",
    "Холостая проба": "Blank",
    "Холостые пробы": "Blanks",
    "Использовать в тренде фона серии": "Use in the series background trend",
    "В тренд включайте только приборный фон при выключенном лазере. Исключите переходы и загрязнения. Локальный фон проб не изменится.":
        "Only use a laser-off instrument blank for the series trend. Exclude transitions and contamination. Local sample backgrounds are unaffected.",
    "Вся запись": "Full record",
    "Лабораторный состав. В расчёте используются наравне с внешними стандартами.":
        "Laboratory values. Used for calibration just like external standards.",
    "Переводить интерфейс": "Translate the interface",
    "Языковой пакет может менять только текст интерфейса.": "Language packs can only change interface text.",
    "Русский язык интерфейса Ablate": "Russian language pack for Ablate",
    "Ссылка ↗": "Link ↗",
    "Панели": "Panels",
    "Канал и группа для тренда": "Trend channel and group",
    "Каналы": "Channels",
    "до": "up to",
}
_RUSSIAN = re.compile("[а-яёА-ЯЁ]")
_MARKUP = re.compile(r"<\s*(?:[!?/]|[a-zA-Z][^<>]*>)")
_code = "ru"
_current = None


def _key(source):
    return sha256(source.encode("utf-8")).hexdigest()[:16]


@lru_cache(maxsize=1)
def _strings():
    from .english_preferences import EN as preferences
    from .english_workbench import EN as shell
    from .english_io import EN as io
    from .english_science import EN as science
    from .english_review import EN as review
    from .english_stages import EN as stages
    from .english_protocol import EN as protocol
    from .english_results import EN as results
    from .english_limits import EN as limits
    from .english_reduction import EN as reduction
    from .english_method import EN as method
    from .english_qa import EN as qa
    from .english_paste import EN as paste
    from .english_masks import EN as masks
    from .english_required import EN as required
    from .english_language_builder import EN as builder
    from .english_contracts import EN as contracts
    from .english_overlap import EN as overlap
    from .english_periodic import EN as periodic
    from .english_groups import EN as groups
    from .english_inspection import EN as inspection
    from .english_plots import EN as plots
    from .english_plugins import EN as plugins
    from .english_coverage import EN as coverage
    from .english_workspace import EN as workspace
    from .english_georem import EN as georem
    result = {}
    for group in (preferences, science, io, shell, _EXTRA, review, stages, protocol, results,
                  limits, reduction, method, qa, paste, masks, required, builder, contracts, overlap, periodic,
                  groups, inspection, plots, workspace, plugins, coverage, georem):
        for raw, value in group.items():
            source, translated = raw.strip(), value.strip()
            if (_RUSSIAN.search(source) and translated and not _MARKUP.search(source)
                    and not _MARKUP.search(translated)):
                result[source] = translated
    return result


def catalog():
    """English strings for SDK translators. IDs are independent of display order."""
    return {_key(source): value for source, value in _strings().items()}


def russian_catalog():
    return {_key(source): source for source in _strings()}


@lru_cache(maxsize=1)
def _matcher():
    keys = sorted(_strings(), key=len, reverse=True)
    return re.compile(r"(?<![а-яёА-ЯЁ])(?:" + "|".join(map(re.escape, keys)) + r")(?![а-яёА-ЯЁ])")


def current():
    return _language_override.get() or _code


@contextmanager
def use_builtin(code):
    """Use the built-in translations for the duration of an isolated workflow."""
    token = _language_override.set(code)
    try:
        yield
    finally:
        _language_override.reset(token)


def tr(text, *, exact=False):
    """Translate UI literals and the static fragments in formatted labels."""
    override = _language_override.get()
    mapping = _current if override is None else _strings() if override == "en" else None
    if mapping is None or not text or not _RUSSIAN.search(text):
        return text
    if text in mapping:
        return mapping[text]
    if exact:
        return text
    return _matcher().sub(lambda m: mapping[m[0]], text)


def activate(code, translations=None):
    """Apply the shared dictionary without loading a toolkit."""
    global _code, _current
    translations = translations or {}
    _code = code
    # A newer Shell can add captions before the independent Russian pack updates.
    mapping = {s: translations.get(_key(s), s if code == "ru" else en) for s, en in _strings().items()}
    _current = None if all(k == v for k, v in mapping.items()) else mapping
