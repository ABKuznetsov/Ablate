"""English captions for series protocols, comparison and laser log synchronization."""

EN = {
    # protocol.py
    "Проверьте структуру и версию протокола.": "Check the protocol structure and version.",
    "Протокол серии": "Series protocol",
    "Фон плагина заменяет модель. Оставьте модель серии без изменений.":
        "A plugin background overrides the model. Leave the series model unchanged.",
    "Протокол должен быть файлом JSON до 16 КиБ.": "The protocol must be a JSON file of up to 16 KiB.",
    "Проверьте выбор измерений.": "Check the measurement selection.",
    "Нет установленного плагина протокола — ": "Protocol plugin not installed — ",
    "Версия или SHA-256 плагина не совпадает с протоколом — ":
        "Plugin version or SHA-256 does not match the protocol — ",
    "Для поправки нужны две разные записи материала того же типа — ":
        "Correction requires two separate traces of the same type for this material — ",
    "Подтвердите совпадение контрольного материала в этой серии.":
        "Confirm that the control material matches this series.",
    "Модель фона и чувствительность относятся ко всей серии. Для выбора оставьте их без изменений.":
        "The background model and sensitivity apply to the entire series. Leave them unchanged for a subset.",
    "Выберите включённые образцы или стандарты.": "Select included samples or standards.",
    "При смене фильтра задайте заново фон ранее применённого плагина.":
        "When changing the filter, specify the background again to replace the previous plugin result.",
    "Плагин изменился во время расчёта.": "The plugin changed during processing.",
    "Проект изменился. Обновите предпросмотр протокола.": "The project changed. Refresh the protocol preview.",

    # protocol_dialog.py
    "Без изменений": "Keep current",
    "Локальный фон": "Local background",
    "Линейный по окну": "Linear window fit",
    "Между окнами одного типа": "Between windows of the same type",
    "Устойчивый по серии": "Robust series model",
    "Редкий счёт": "Low counts",
    "Измерение": "Measurement",
    "Канал": "Channel",
    "Фон, CPS": "Background, CPS",
    "Чистый, CPS": "Net, CPS",
    "Замены": "Replacements",
    "Проверка": "Review",
    "Зависимое": "Dependent",
    "Интервалы не подтверждены": "Intervals unconfirmed",
    "Все включённые": "All included",
    "Выбранные измерения": "Selected measurements",
    "Протокол": "Protocol",
    "Загрузить JSON…": "Load JSON…",
    "Сохранить JSON…": "Save JSON…",
    "1   Обработка каналов": "1   Channel processing",
    "Без фильтра": "No filter",
    "Хампель": "Hampel",
    "Среднее": "Mean",
    "Медиана": "Median",
    "Вся серия": "Entire series",
    "Выбросы": "Outliers",
    "Порог Хампеля": "Hampel threshold",
    "Фон в окне": "Window background",
    "Модель серии": "Series model",
    "Окон счёта": "Counting windows",
    "2   Чувствительность по повторам": "2   Sensitivity from replicates",
    "Точки": "Spots",
    "Профили": "Profiles",
    "Отключить": "Disable",
    "Подтверждаю соответствие материалов": "I confirm the materials match",
    "Модель серии и поправка чувствительности общие. Плагин фона задаёт постоянный уровень вместо модели.":
        "The series model and sensitivity correction apply to the whole series. A background plugin overrides the model with a constant level.",
    "3   Контроль изменений": "3   Review changes",
    "До → после. Одно число означает, что значение не меняется. При изменении эталона возможен пересчёт других проб.":
        "Before → after. A single number indicates an unchanged value. Changing a standard can affect other samples.",
    "Интервалы и калибровка сохраняются. Расчёт ppm использует текущие привязки. Проверка контрольного материала выполняется отдельно.":
        "Intervals and calibration are retained. The current assignments are used for ppm. Control materials are checked separately.",
    "Связанные шаги": "Related steps",
    "Интервалы…": "Intervals…",
    "Калибровка…": "Calibration…",
    "Привязка…": "Assignments…",
    "Дрейф…": "Drift…",
    "Закрыть протокол без применения и перейти к этому шагу.":
        "Close the protocol without applying it and continue to this step.",
    "Рассчитать предпросмотр": "Calculate preview",
    "Применить протокол": "Apply protocol",
    "Отмена": "Cancel",
    "Недоступен": "Unavailable",
    "Нет повторов": "No replicates",
    "Измерений": "Measurements",
    "Каналов по всем записям": "Channels across traces",
    "Не подтверждено": "Unconfirmed",
    "Холостые и исключённые записи пропускаются. Вызовов плагинов":
        "Blanks and excluded traces are skipped. Plugin calls",
    "Проб со всеми эталонами по умолчанию": "Samples using all standards by default",
    "Заданные этапы заменят прежние методы на всех каналах. При смене границ численные снимки плагинов перестают действовать.":
        "The specified stages replace previous methods on every channel. Moving interval boundaries deactivates saved plugin results.",
    "Подготовка предпросмотра. Проект не меняется.": "Preparing the preview. The project is unchanged.",
    "Проверьте значения. Применение создаёт одну правку, отмена через Ctrl+Z.":
        "Review the values. Applying creates a single edit. Press Ctrl+Z to undo.",
    "Загрузить протокол": "Load protocol",
    "Сохранить протокол": "Save protocol",
    "Протокол сохранён без исходных данных и привязок измерений.":
        "Protocol saved without measurements or assignments.",

    # compare_dialog.py
    "Нет канала": "Missing channel",
    "У холостой пробы нет окна сигнала.": "A blank has no signal window.",
    "Нет положительного максимума.": "No positive maximum.",
    "Другой ВС или нет привязки.": "Different IS or no assignment.",
    "Нет допустимых отношений.": "No valid ratios.",
    "Слишком много разных шкал времени. Сократите выбор.":
        "Too many distinct time grids. Select fewer measurements.",
    "Сравнение измерений": "Compare measurements",
    "Исходный сигнал, CPS": "Raw signal, CPS",
    "Относительная интенсивность, %": "Relative intensity, %",
    "Отношение к ВС": "Ratio to IS",
    "Совместить начало сигнала": "Align signal starts",
    "Исходное время": "Original time",
    "Закрыть": "Close",
    "Расчёт отношений к ВС…": "Calculating ratios to IS…",
    "Время от начала сигнала, с": "Time from signal start, s",
    "Время, с": "Time, s",
    "Интенсивность, CPS": "Intensity, CPS",
    "Показаны исходные отсчёты, включая исключённые участки.": "Raw readings are shown, including excluded regions.",
    "100 % — максимум исходных CPS в окне сигнала каждой записи без исключённых отсчётов.":
        "100% is the peak raw CPS within each signal window, excluding masked readings.",
    "Отношение чистых сигналов после поправок. ВС должен быть положительным.":
        "Ratio of corrected net signals. The IS must be positive.",
    "Между отсчётами линии интерполированы только для отображения.":
        "Lines are interpolated between readings for display only.",

    # laser_dialog.py
    "Журнал должен быть не больше 4 МиБ.": "The log must be no larger than 4 MiB.",
    "Проверьте заголовок журнала. Обязательны name, start_s и end_s.":
        "Check the header. Required fields are name, start_s and end_s.",
    "Число столбцов в строке журнала не совпадает с заголовком.": "The row length does not match the header.",
    "Допускается до 5000 строк журнала.": "The log may contain up to 5000 rows.",
    "Заполните журнал лазера.": "Fill in the laser log.",
    "Нужен журнал CSV или TSV в кодировке UTF-8.": "Choose a UTF-8 CSV or TSV file.",
    "Нужно конечное число.": "A finite number is required.",
    "Проверьте числовые поля журнала.": "Check the numeric fields in the log.",
    "Нет совпадения имени.": "No matching name.",
    "Имя неоднозначно.": "Ambiguous name.",
    "Холостая или исключённая запись.": "Blank or excluded measurement.",
    "Проверьте порядок и пределы времени записи.": "Check the order and time range of the trace.",
    "В окне меньше двух отсчётов.": "The window has fewer than two readings.",
    "Пересечение с фоном.": "Overlaps the background.",
    "Частота должна быть положительной.": "Frequency must be positive.",
    "Скорость применима только к профилям.": "Speed applies only to profiles.",
    "Скорость должна быть положительной.": "Speed must be positive.",
    "Без изменений.": "No changes.",
    "Синхронизация с журналом лазера": "Synchronize with laser log",
    "Журнал лазера": "Laser log",
    "Сохранить шаблон…": "Save template…",
    "Открыть CSV или TSV…": "Open CSV or TSV…",
    "Имя измерения и две границы сигнала в секундах по оси отдельной записи. Частота в Гц и скорость профиля в мкм/с необязательны. Разделитель — запятая, точка с запятой или табуляция.":
        "Measurement name and two signal boundaries in seconds on the individual trace axis. Frequency in Hz and profile speed in µm/s are optional. Use commas, semicolons or tabs as separators.",
    "Имя": "Name",
    "Было, с": "Previous, s",
    "Журнал, с": "Log, s",
    "По отсчётам, с": "Snapped, s",
    "Гц": "Hz",
    "мкм/с": "µm/s",
    "Совпадение по имени без учёта регистра. Фон сохраняется. Границы привязываются к ближайшим отсчётам без смещения времени. Изменённые окна требуют проверки, прежние снимки плагинов перестают действовать.":
        "Names are matched without regard to case. The background is retained. Times snap to the nearest reading without any offset. Changed windows need review and previous plugin results become inactive.",
    "Откройте журнал для проверки совпадений.": "Open a log to check matches.",
    "Применить совпадения": "Apply matches",
    "Будет применено": "Will apply",
    "Будет изменено": "Will change",
    "Пропущено": "Skipped",
    "Шаблон журнала лазера": "Laser log template",
    "Проект изменился. Откройте журнал заново.": "The project changed. Reopen the log.",

    # series.py
    "Протоколу нужна серия измерений.": "A series of measurements is required to apply the protocol.",

    # pipeline.py
    "Канал содержит маску сигнала. Для запуска плагина снимите маску.":
        "Remove the signal mask from this channel before running a plugin.",

    # shortcut_dialog.py
    "Команды меню": "Menu commands",
    "Сочетание клавиш": "Shortcut",
    "Найти команду или сочетание клавиш": "Find command or shortcut",
    "Горячие клавиши": "Keyboard shortcuts",
    "Горячие клавиши…": "Keyboard shortcuts…",
    "Команды обработки": "Processing commands",
    "Выберите поле и нажмите сочетание клавиш. Очистите поле, чтобы отключить команду.":
        "Select a field and press a key combination. Clear the field to disable the shortcut.",
    "Предыдущее измерение": "Previous measurement",
    "Следующее измерение": "Next measurement",
    "Принять и далее": "Accept and advance",
    "Выбрать фон": "Select background",
    "Выбрать сигнал": "Select signal",
    "Исключить участок": "Exclude range",
    "Подобрать интервалы": "Detect intervals",
    "Вписать график": "Fit chart",
    "Логарифмическая шкала": "Log scale",
    "Тепловая карта": "Heatmap",
    "Следующее предупреждение": "Next warning",
    "Скопировать интервалы": "Copy intervals",
    "Вставить интервалы": "Paste intervals",
    "Сохранить": "Save",
    "По умолчанию": "Restore defaults",
    "Недопустимое сочетание клавиш.": "Invalid shortcut.",
    "Нужно одно сочетание клавиш.": "Use a single key combination.",
    "Эта комбинация занята основной командой.": "This shortcut is reserved for a main command.",
    "Конфликт клавиш": "Shortcut conflict",
    "Изменения действуют после сохранения.": "Changes take effect when saved.",
    "Не удалось сохранить горячие клавиши.": "Unable to save shortcuts.",
}
