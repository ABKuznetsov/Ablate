"""Required analytes and calculation coverage."""
EN = {
    "Пропущено по фону": "Skipped at or below background",
    "Нет аналитических сигналов выше фона": "No analyte signals above background",
    "Исключить из расчёта": "Exclude from analysis",
    "Вернуть в расчёт": "Include in analysis",
    "Включено в расчёт": "Included in analysis",
    "Исключено из расчёта": "Excluded from analysis",
    "вне расчёта": "excluded from analysis",
    "Правый щелчок по пробе открывает меню расчёта.": "Right-click a sample for analysis options.",
    "Исключить пробу из расчёта": "Exclude sample from analysis",
    "Вся проба будет исключена из расчёта серии. Отмена Ctrl+Z.": "Exclude the entire sample from series results. Undo with Ctrl+Z.",
    "По умолчанию аналиты с сигналом на уровне фона или ниже пропускаются. "
    "Каналы из единого списка или с заданными пределами остаются обязательными.":
        "By default, analytes at or below background are skipped. "
        "Channels in the required list or with method limits remain mandatory.",
    "Рассчитано частично": "Partially calculated",
    "Рассчитано с замечаниями": "Calculated with warnings",
    "Нет каналов аналитов": "No analyte channels",
    "Канал выбран как ВС": "Channel selected as the IS",
    "Полнота расчёта": "Calculation status",
    "Требуемые аналиты": "Required analytes",
    "Без расчёта": "Missing results",
    "Нет результатов для требуемых аналитов. Проверьте список каналов, калибровку и содержание ВС.":
        "No required analytes have results. Check the channel list, calibration and IS concentrations.",
    "Замечания к расчёту": "Calculation warnings",
    "Проверить результаты": "Review results",
    "Аналиты": "Analytes",
    "Все аналиты каждой пробы": "All analytes of each sample",
    "Проб без полного расчёта": "Samples with missing results",
    "Проверьте названия и повторы в списке требуемых аналитов.":
        "Check required analyte names and remove duplicate channels.",
    "Список аналитов общий для всей серии. Выберите все измерения.":
        "The analyte list applies to the whole series. Select all measurements.",
    "Задать единый список для всех проб": "Use a common list for all samples",
    "По умолчанию для каждой пробы нужны все измеренные каналы, кроме её внутренних стандартов. "
    "В едином списке можно исключить диагностические каналы.":
        "By default each sample requires all measured channels except its internal standards. "
        "Use a common list to exclude diagnostic channels.",
    "Требуется": "Required",
    "Измерен в пробах": "Samples measured",
    "Назначен ВС": "Assigned as IS",
    "Выбрать аналиты": "Select analytes",
    "Снять выбор": "Clear selection",
    "Если требуемый канал отсутствует или назначен ВС, полного расчёта для этой пробы нет. "
    "Остальные каналы по-прежнему рассчитываются.":
        "A required channel that is absent or used as an IS prevents full coverage for that sample. "
        "Other channels are still calculated.",
    "Выберите хотя бы один требуемый аналит или отключите единый список.":
        "Select at least one required analyte or disable the common list.",
}
