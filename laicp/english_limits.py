"""English labels for laboratory limits and the method editor."""

EN = {
    "Пределы методики": "Method limits",
    "Проверьте пределы методики.": "Check the method limits.",
    "Проверьте название канала в пределах методики.": "Check the channel name in the method limits.",
    "Укажите хотя бы один предел.": "Enter at least one limit.",
    "Укажите источник пределов одной строкой до 512 символов.":
        "Enter the source of the limits on a single line of up to 512 characters.",
    "Предел должен быть положительным и не превышать 100 мас. %.":
        "Each limit must be positive and no greater than 100 wt. %.",
    "LOQ должен быть больше LOD.": "LOQ must exceed LOD.",
    "Ниже LOD": "Below LOD",
    "От LOD до LOQ": "At or above LOD, below LOQ",
    "Ниже LOQ": "Below LOQ",
    "Оценка ≤ 0": "Estimate ≤ 0",
    "Рассчитано": "Calculated",
    "Не рассчитано": "Not calculated",
    "Исключено": "Excluded",
    "Выдача": "Reporting",
    "Порог не задан": "No limit specified",
    "Ниже порога": "Below reporting limit",
    "Порог достигнут": "At or above reporting limit",
    "3 SD фона, CPS": "3 background SD, CPS",
    "LOD — предел обнаружения, LOQ — предел количественного определения. "
    "Порог выдачи задаётся отдельно. 3 SD фона служат только для диагностики.":
        "LOD is the limit of detection. LOQ is the limit of quantification. "
        "Set the reporting limit separately. Three background SD are for screening only.",
    "Оставьте неизвестные пределы пустыми. Для каждого заполненного канала укажите источник.":
        "Leave unknown limits blank. Provide a source for each channel with limits.",
    "Вставить": "Paste",
    "Вставить ячейки из таблицы. Одно значение заполнит выделенные ячейки.":
        "Paste cells from a spreadsheet. A single value fills all selected cells.",
    "Очистить выделенное": "Clear selection",
    "Выберите начальную ячейку. Вставляемый диапазон выходит за границы таблицы.":
        "Choose a starting cell. The pasted range extends beyond the table.",
}
for unit, english in (("ppm", "ppm"), ("ppb", "ppb"), ("мас. %", "wt. %"), ("г/т", "g/t")):
    for label, translated in (("Порог выдачи", "Reporting limit"), ("Оценка", "Estimate"),
                              ("LOD", "LOD"), ("LOQ", "LOQ")):
        EN[f"{label}, {unit}"] = f"{translated}, {english}"
