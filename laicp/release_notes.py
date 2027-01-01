"""Changes shipped with the installer and shown once per user profile."""

from . import components, ui_preferences


_KEY = "application/release-notes"
_NOTES = {
    "0.8.10": (
        (
            "В новых графиках и отчётах по умолчанию используется Carlito. Для оформления статьи можно выбрать Liberation Serif.",
            "Выберите шрифт при экспорте в PlotBook. Для точного отображения на другом компьютере оба шрифта должны быть доступны редактору.",
        ),
        (
            "Carlito is the default for new plots and reports. Choose Liberation Serif for a traditional journal style.",
            "Choose a font when exporting to PlotBook. The editor needs access to the selected font on each computer.",
        ),
    ),
    "0.8.9": (
        (
            "В отчёте PlotBook появились медианы с полосами разброса, диапазоны составов, корреляции и блокноты для наблюдений.",
            "В шаблоне «Геохимия» доступны нормированные спектры РЗЭ и профили со средним значением и полосой ±SD.",
            "В новых графиках и отчётах используется открытый шрифт DejaVu Sans. Он входит в установщик.",
        ),
        (
            "PlotBook reports now include median bands, concentration ranges, correlations and linked notebooks.",
            "The Geochemistry template adds CI-normalised REE patterns and profiles with mean ±SD bands.",
            "New plots and reports use the open DejaVu Sans typeface, included with the installer.",
        ),
    ),
    "0.8.8": (
        (
            "В меню «Экспорт» выберите «Отчёт PlotBook (.pbf)». В подробном отчёте есть результаты серии, сравнение образцов, калибровка и контроль качества.",
            "Доступны краткая сводка и подробный отчёт с профилями концентраций. Каждый экспорт создаёт отдельную версию файла.",
        ),
        (
            "Choose Export → PlotBook report (.pbf) to save results, sample comparisons, calibration and quality control.",
            "You can also select a short summary or include concentration profiles. Each export creates a new file.",
        ),
    ),
    "0.8.7": (
        (
            "В меню «Экспорт» выберите «Проект PlotBook (.pbf)», чтобы сохранить серию с таблицами и редактируемыми графиками.",
            "Для текущего графика выберите «Видимые ряды · PlotBook». Повторная выгрузка создаёт отдельную версию файла.",
        ),
        (
            "Choose Export → PlotBook project (.pbf) to save the series with editable charts and worksheets.",
            "Use Visible series · PlotBook for the current graph. Each export keeps previous editions intact.",
        ),
    ),
    "0.8.6": (
        (
            "На Mac сведите или разведите два пальца на трекпаде, чтобы изменить масштаб по оси X. Точка под указателем останется на месте.",
            "Проведите двумя пальцами вверх или вниз, чтобы изменить масштаб, и влево или вправо, чтобы сдвинуть увеличенный график.",
        ),
        (
            "On Mac, pinch or spread two fingers on the trackpad to zoom along the X axis around the pointer.",
            "Scroll vertically with two fingers to zoom or horizontally to pan a zoomed plot.",
        ),
    ),
    "0.8.5": (
        (
            "Ablate использует совместимое окружение Sci и PySide6, если они уже установлены.",
            "Сводка серии встроена в Tk и Qt. Она доступна в меню «Вид» и на панели инструментов.",
            "Центр плагинов позволяет удалить комплектный плагин из профиля и вернуть его из поставки.",
            "Параметры измерений, интегрирование, исключения и другие операции доступны через общий контракт.",
        ),
        (
            "Ablate reuses compatible Sci and PySide6 installations.",
            "Series summary is built into Tk and Qt, on the toolbar and in the View menu.",
            "Plugin Center can remove included plugins from your profile and restore them from the installer.",
            "Measurement settings, integration, exclusions and other operations use the shared application contract.",
        ),
    ),
}


def current(language, *, unseen=False):
    version = components.APP["version"]
    notes = _NOTES.get(version)
    if notes is None or unseen and ui_preferences.read(_KEY).get("version") == version:
        return None
    title = f"Что нового в Ablate {version}" if language == "ru" else f"What’s new in Ablate {version}"
    return title, notes[language != "ru"]


def remember():
    if components.INSTALLED:
        ui_preferences.write(_KEY, {"version": components.APP["version"]})
