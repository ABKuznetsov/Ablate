"""English descriptions for masked signals combined with saved plugin output."""

EN = {
    "Без вычитания": "No subtraction",
    "Без вычитания фона": "No background subtraction",
    "без вычитания фона": "no background subtraction",
    "Без вычитания фона. Наблюдаемый фон показан для проверки.":
        "Background subtraction is off. The observed background is shown for review.",
    "Без вычитания фона неопределённость концентрации не оценивается.":
        "Concentration uncertainty is unavailable without background subtraction.",
    "Без вычитания фона порог и неопределённость не оцениваются.":
        "Threshold and uncertainty estimates are unavailable without background subtraction.",
    "Для запуска плагина нужен центр плагинов.": "The Plugin Center is required to run the plugin.",
    "Фильтр плагина не учитывает маску сигнала. "
    "Отключите фильтр плагина или выберите встроенный фильтр Хампеля.":
        "The plugin filter does not support signal masks. Disable the filter or use the built-in Hampel filter.",
    "Маска исключает отсчёты из сигнала. Фон плагина остаётся фиксированным.":
        "The mask excludes signal readings. The plugin background remains fixed.",
    "Модель фона по всей записи не учитывает маску сигнала. "
    "Выберите плагин, который использует только интервал фона.":
        "The whole-trace background model does not support signal masks. "
        "Select a plugin that uses only the background interval.",
}
