"""English text for methods, comparison and Origin export."""
EN = {
    "Методика…": "Method…", "Методика": "Method", "Методика серии": "Series method",
    "Применить методику": "Apply method", "Контроль изменений": "Review changes",
    "Контрольные карты · QA/QC…": "QA/QC control charts…",
    "Эталоны": "Standards", "Пределы": "Limits", "Нормализация": "Normalization",
    "Отношение средних": "Ratio of means", "Среднее отношений": "Mean of ratios",
    "Медиана отношений": "Median of ratios", "Без изменений": "Keep current",
    "Протокол серии": "Series method",
    "Образцы · точки": "Samples · spots", "Эталоны · точки": "Standards · spots",
    "Образцы · профили": "Samples · profiles", "Эталоны · профили": "Standards · profiles",
    "Среднее и медиана отношений используют общие отсчёты с положительным ВС. Один способ для проб и эталонов.":
        "Mean and median of ratios use paired readings with positive net IS. The same method applies to samples and standards.",
    "Заменить пределы для всей серии": "Replace limits for the entire series",
    "Пределы методики": "Method limits", "Сравнение нормализации": "Compare normalization",
    "Нормализация и пределы общие для всей серии. Выберите все измерения.":
        "Normalization and limits are shared. Select the entire series.",
    "Неизвестный способ нормализации.": "Unknown normalization method.",
    "Проверьте группы интервалов.": "Check the interval groups.",
    "Проверьте материалы для каналов.": "Check channel reference materials.",
    "Протокол должен быть файлом JSON до 256 КиБ.": "Use a JSON method file up to 256 KiB.",
    "Задайте время в секундах от начала записи. Без отметки сохраняются индивидуальные границы.":
        "Use seconds from the start of the acquisition. Leave unchecked to preserve individual bounds.",
    "Изменённые границы требуют повторной проверки.": "Review changed bounds before accepting.",
    "Выберите материал для каждого аналита. Используются только эталоны, доступные пробе. Концентрации ВС берутся из проекта.":
        "Select a material per analyte. Only standards assigned to the sample are used. IS concentrations come from the project.",
    "Из привязок серии": "From assignments", "Очистить": "Clear",
    "Сначала выберите материалы в калибровке.": "Select reference materials in Calibration first.",
    "Каналов с однозначным материалом": "Channels with a single material",
    "Изменены индивидуальные настройки": "Measurements with changes", "Строк": "Rows",
    "Нет расчёта": "Not calculated", "Применено": "Applied", "Размах, ppm": "Range, ppm",
    "Среднее отношений, ppm": "Mean of ratios, ppm", "Медиана отношений, ppm": "Median of ratios, ppm",
    "Отношение средних, ppm": "Ratio of means, ppm",
    "Оценки сохранены со знаком. Лабораторные пределы задаются в методике. 3 SD фона приведены для диагностики.":
        "Signed estimates are retained. Enter lab limits in Method. The 3 SD blank level is diagnostic only.",
    "Те же интервалы и маски для пробы и эталонов. Размах рассчитан при наличии трёх оценок.":
        "Uses the same intervals and masks per sample and standard. Range requires three estimates.",
    "Для поотсчётной нормализации общая неопределённость не рассчитана.":
        "Combined uncertainty is unavailable for scan-wise normalization.",
    "OriginPro · данные и графики…": "OriginPro · data and plots…",
    "OPJU · книга через OrgLab": "OPJU · workbook via OrgLab",
    "Книга без запуска Origin. Нужна совместимая OrgLab. Рисунки сохраняются отдельно.":
        "Create a workbook without running Origin. Requires compatible OrgLab. Figures are separate files.",
    "Нужна OrgLab 9": "Requires OrgLab 9", "Нужен Origin": "Requires Origin",
    "Сводка с пропущенными листами и причинами появится на листе Skipped.":
        "If a sheet cannot be created during batch export, see Skipped for details.",
    "Экспорт в OriginPro": "Export to OriginPro", "Формат": "Format",
    "OPJ · для прежних версий Origin": "OPJ · older Origin versions",
    "OPJU · Origin 2018 и новее": "OPJU · Origin 2018 and later",
    "TXT · таблицы для импорта в Origin": "TXT · import into Origin",
    "Книга с данными через OrgLab. В старом формате возможны ограничения кодировки. Рисунки можно добавить отдельными файлами.":
        "Data workbook via OrgLab. Legacy character sets may limit text. Add figures as separate files.",
    "Для записи нужен Origin в Windows. Листы с кривыми получат редактируемые графики.":
        "Requires Origin on Windows. Curve sheets include editable plots.",
    "Для работы без Origin. Таблицы TXT в ZIP с названиями столбцов, единицами и комментариями.":
        "No Origin installation required. ZIP with tab-delimited data, column names, units and comments.",
    "Текущее измерение": "Current measurement", "Все измерения": "All measurements",
    "Видимые каналы": "Visible channels", "Все каналы": "All channels", "Выбрать всё": "Select all",
    "Ряд всей серии, CPS": "Full sequence, CPS", "Результаты серии": "Series results",
    "Концентрации в сигнале": "Signal concentrations", "Профиль по расстоянию": "Distance profile",
    "Построить рисунки": "Generate figures", "Текущий лист результатов": "Current results sheet",
    "Сигналы сохраняются со всеми отсчётами. Ряд и результаты относятся ко всей серии. Для профиля нужна скорость сканирования.":
        "Signals use the full sampling grid. The sequence and results cover the entire series. A distance profile requires scan speed.",
    "Экспорт…": "Export…", "Проект и рисунки сохранятся вместе в ZIP.": "Project and figures will be saved in a ZIP file.",
    "Подготовка данных для Origin…": "Preparing data for Origin…",
    "Можно выбрать TXT для импорта без Origin.": "You can choose TXT for import without Origin.",
    "В выбранных листах нет данных для рисунков.": "Selected sheets contain no plottable data.",
    "Отношение в эталоне": "Ratio in standard", "N пробы": "Sample N", "N эталона": "Standard N",
}
