"""English interface strings for session control charts and Origin data checks."""
EN = {
    "Контрольные карты · QA/QC": "QA/QC control charts",
    "Контрольные карты…": "Control charts…",
    "Контрольные карты": "Control charts",
    "Измеренный фон, CPS": "Observed background, CPS",
    "Фон под сигналом, CPS": "Applied background, CPS",
    "Чистый сигнал ВС, CPS": "Net IS signal, CPS",
    "Чувствительность до коррекции, CPS/ppm": "Sensitivity before correction, CPS/ppm",
    "Извлечение (Recovery), %": "Recovery, %",
    "Среднее исходного фона до фильтрации. Для холостой пробы взята вся запись.":
        "Mean raw background before filtering. Blanks use the entire acquisition.",
    "Среднее значение вычтенного фона на участке сигнала.":
        "Mean background subtracted over the signal interval.",
    "Средний чистый сигнал с применёнными поправками.": "Mean net signal after applied corrections.",
    "Каждый назначенный внутренний стандарт (ВС) показан отдельно.":
        "Each assigned internal standard (IS) is shown separately.",
    "Чистый сигнал эталона до поправки чувствительности делится на заданную концентрацию в ppm.":
        "The reference net signal before gain correction is divided by its assigned concentration in ppm.",
    "Recovery = 100 × измеренная концентрация / значение в карточке. Выбирайте повторы одного материала.":
        "Recovery = 100 × measured concentration / reference value. Select replicates of one material.",
    "Назначьте внутренний стандарт в калибровке.": "Assign an internal standard in Calibration.",
    "В калибровке укажите концентрацию для измеренного канала внешнего эталона.":
        "Assign the concentration of a measured external standard channel in Calibration.",
    "Выберите отложенные измерения и проверочную карточку.":
        "Select held-out acquisitions and their control material record.",
    "Нет значений для графика": "No values to plot",
    "№ исходной записи": "Source acquisition number",
    "Ориентиры лаборатории": "Lab guides",
    "Нижний предел": "Lower limit",
    "Верхний предел": "Upper limit",
    "Пунктир — среднее": "Dashed line = mean",
    "Только для этой карты до закрытия окна. Пределы не влияют на расчёты.":
        "Guides apply to this chart until the window closes. They do not affect calculations.",
    "Щелчок по точке или двойной щелчок по строке откроет измерение.":
        "Click a point or double-click a row to open the measurement.",
    "Время серии условное. По оси X показан номер исходной записи.":
        "No reliable series timestamps. The X axis shows source acquisition numbers.",
    "Для статистики интервалы одной записи усреднены.":
        "Windows of the same acquisition are averaged for summary statistics.",
    "Разброс разных образцов не характеризует повторяемость.":
        "Variation between different samples does not measure repeatability.",
    "Для SD нужны хотя бы две записи.": "SD requires at least two acquisitions.",
    "Проверьте пределы": "Check the limits",
    "Холостые пробы": "Blanks",
    "Эталоны": "References",
    "Нет включённых измерений.": "No included measurements.",
    "Записей": "Acquisitions",
    "Число интервалов": "Intervals",
    "Для названия листа Origin используйте латинские буквы и цифры, начиная с буквы.":
        "Use letters A–Z and digits for the Origin worksheet name, starting with a letter.",
    "Нет результатов для выбранных каналов.": "No results for the selected channels.",
    "Выберите единицы концентрации.": "Select concentration units.",
    "Выберите каналы для экспорта.": "Select channels to export.",
    "Выберите таблицы для Origin.": "Select worksheets for Origin.",
    "Проверьте число столбцов в таблице Origin.": "Check the number of columns in the Origin worksheet.",
    "Нет отношений к ВС. Проверьте выбор ВС и положительный сигнал.":
        "No IS ratios available. Check the internal standard and its positive signal.",
    "Для холостой пробы выберите исходный сигнал.": "Select the raw signal for a blank.",
    "Недопустимое значение в таблице Origin.": "Invalid value in the Origin worksheet.",
    "Для профиля по расстоянию укажите скорость сканирования линии.":
        "Set the line scan speed to plot a profile against distance.",
    "Выберите область экспорта.": "Select an export scope.",
    "Кривые концентраций рассчитываются только для образцов.":
        "Concentration curves are available for samples only.",
    "Профиль по расстоянию доступен только для линий.":
        "Distance profiles are available for line scans only.",
    "Нет внешнего эталона для расчёта концентраций.":
        "An external reference is required to calculate concentrations.",
}
