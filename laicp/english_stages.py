"""English labels for signal stages and calibration views."""

EN = {
    "Исходный сигнал, CPS": "Raw signal, CPS",
    "После удаления выбросов": "After spike removal",
    "После вычитания фона": "After background subtraction",
    "После коррекции чувствительности": "After sensitivity correction",
    "Концентрации, ppm": "Concentrations, ppm",
    "Исходный сигнал − фон, CPS": "Raw signal − background, CPS",
    "После фильтра, CPS": "Filtered signal, CPS",
    "Без фона, CPS": "Background-subtracted CPS",
    "Исходный − фон, CPS": "Raw − background, CPS",
    "Для расчёта отношения недоступна поправка чувствительности.":
        "Sensitivity correction is unavailable for this ratio.",
    "На вкладках «Дрейф» и «Привязка» показаны сохранённые настройки. "
    "При переходе к их редактированию изменения стандартов применятся.":
        "Drift and Assignments show saved settings. Opening either editor applies your changes to the standards.",
    "Сохранённые настройки дрейфа": "Saved drift settings",
    "Модель фона": "Background model",
    "Число фоновых окон": "Background windows",
    "Чувствительность · точки": "Sensitivity · spots",
    "Чувствительность · профили": "Sensitivity · profiles",
    "Выравнивание точек": "Spot leveling",
    "К началу окна": "To the start of the window",
    "Отключено": "Off",
    "Для поправки чувствительности используют повторные измерения одного материала. "
    "Проверьте результаты по каналам в окне коррекции дрейфа.":
        "Sensitivity correction uses repeat measurements of one material. Check each channel in Drift Correction.",
    "Применить и открыть коррекцию дрейфа…": "Apply and open drift correction…",
    "Привязка": "Assignments",
    "Сохранённые привязки образцов": "Saved sample assignments",
    "В режиме «Авто» используются все стандарты из соответствующей вкладки. "
    "Подтверждение всех внешних эталонов сохраняет ручные привязки.":
        "Auto uses all standards from the corresponding tab. Confirming all external standards keeps manual assignments.",
    "Внешние": "External",
    "№ эталонов": "Standard IDs",
    "Внутренние": "Internal",
    "Каналы ВС": "IS channels",
    "Вручную": "Manual",
    "В сохранённой калибровке нет проб для привязки.": "The saved calibration has no samples to assign.",
    "Применить и подтвердить все внешние эталоны": "Apply and confirm all external standards",
    "Применить и открыть привязку…": "Apply and open assignments…",
    "Ожидается список исключений сигнала.": "Expected a list of signal exclusions.",
    "У холостой пробы нет сигнала для исключения.": "A blank has no signal window for exclusions.",
    "Проверьте границы и описание исключения сигнала.": "Check the signal exclusion bounds and description.",
    "Проверьте список каналов маски сигнала.": "Check the signal mask channel list.",
    " · Оставьте минимум два отсчёта сигнала после исключений.":
        " · Leave at least two signal readings after exclusions.",
    " · Перед исключением отсчётов отключите расчёт плагином.":
        " · Disable plugin processing before excluding readings.",
    "БПФ недоступно для окна с исключёнными отсчётами. Выберите непрерывный участок.":
        "FFT is unavailable for a window with excluded readings. Select a continuous segment.",
    "В эталоне меньше двух общих отсчётов аналита и ВС.":
        "The standard has fewer than two common analyte and IS readings.",
    "В пробе меньше двух общих отсчётов аналита и ВС.":
        "The sample has fewer than two common analyte and IS readings.",
    "Меньше двух общих отсчётов аналита и ВС.": "Fewer than two common analyte and IS readings.",
    "Исключения": "Exclusions",
    "В каждой паре усредняются только общие отсчёты аналита и ВС, минимум два.":
        "Pair means use only matching analyte and IS readings, with at least two per pair.",
    "По каналам": "By channel",
    "Поиск устойчивого участка требует непрерывного сигнала. Выберите каналы или окно без исключённых отсчётов.":
        "The stability search needs a continuous signal. Select channels or a window with no excluded readings.",
    "Канал содержит маску сигнала. Для запуска плагина снимите маску.":
        "This channel has a signal mask. Remove the mask to run the plugin.",
    "Для каждого аналита выберите подмножество эталонов, назначенных пробе вручную.":
        "For each analyte select from the external standards manually assigned to the sample.",
    "Эталоны по аналитам": "Standards by analyte",
    "Внешние эталоны для отдельных каналов": "External standards for individual channels",
    "Все выбранные пробы с ручной привязкой": "All selected samples with manual assignments",
    "Для проб без ручной привязки сначала выберите внешние эталоны "
    "в окне «Привязка эталонов». Такие пробы здесь пропущены.":
        "First assign external standards manually in Assign Standards. Samples without manual assignments are skipped.",
    "Отметьте эталоны в строке аналита. Пустая строка использует общую привязку пробы. "
    "Заданные концентрации внутренних стандартов не меняются.":
        "Check standards for each analyte. An empty row uses the sample's assignments. Internal standard values stay unchanged.",
    "Каналы и внешние эталоны": "Channels and external standards",
    "Аналит": "Analyte",
    "Как у пробы": "Use sample settings",
    "Разные": "Mixed",
    "Канал не измерен или не задано содержание в эталоне.":
        "This channel was not measured or its concentration in the standard is missing.",
    "Выберите образцы с ручной привязкой внешних эталонов.":
        "Select samples with manually assigned external standards.",
    "Нет общих аналитов или эталонов. Выберите отдельную пробу.":
        "No shared analytes or standards. Select an individual sample.",
    "Показаны только общие каналы и эталоны. Изменение строки заменит её привязку "
    "для всех выбранных проб. Остальные строки сохранятся.":
        "Only shared channels and standards are shown. Editing a row replaces its assignments for every selected sample.",
    "Прочерк означает, что канал не измерен или содержание в эталоне не задано.":
        "A dash indicates a missing measurement or an unspecified concentration in the standard.",
    "Серия изменилась. Откройте настройки заново.": "The series has changed. Reopen the settings.",
    "Изменить поэлементные привязки?": "Change analyte assignments?",
    "Часть поэлементных привязок будет потеряна. Каналы без назначенных эталонов "
    "вернутся к общей привязке образца.":
        "Some analyte assignments will be lost. Channels left without standards will use the sample's assignments.",
    "Часть поэлементных привязок будет потеряна. Каналы без назначенных эталонов "
    "вернутся к общей привязке образца. Продолжить?":
        "Some analyte assignments will be lost. Channels left without standards will use the sample's assignments. Continue?",
    "Удалить эти привязки и применить изменения?": "Remove these assignments and apply changes?",
    "Источник значения": "Value source",
    "Источник значения…": "Value source…",
    "Статус значения": "Value status",
    "Дата редакции": "Revision date",
    "ГГГГ-ММ-ДД": "YYYY-MM-DD",
    "Коэффициент охвата k": "Coverage factor k",
    "Только если указан в источнике": "Only if specified in the source",
    "Статус можно только понизить. Изменение содержания или данных сертификата "
    "снимает статус Certified. Исходная неопределённость не пересчитывается.":
        "You can only downgrade a status. Editing the concentration or certificate information "
        "removes Certified status. The source uncertainty is not converted.",
    "Источник должен содержать не более 4096 символов.": "The source cannot exceed 4,096 characters.",
    "Коэффициент охвата k должен быть положительным числом.": "Coverage factor k must be positive.",
    "Дважды щёлкните, чтобы посмотреть источник значения": "Double-click to view the source of a value",
    "Сначала укажите элемент и положительное содержание в ppm.":
        "First enter an element and a positive concentration in ppm.",
    "Проверьте сведения об источнике значения ": "Check the source details for ",
    " · Для k нужны исходная неопределённость и положительный коэффициент охвата.":
        " · A coverage factor must be positive and accompanied by the source uncertainty.",
    "Сведения об источнике должны относиться к элементам карточки.":
        "Source details must refer to elements in this record.",
    "Неизвестный статус значения «": "Unknown value status “",
    "Дата редакции должна быть в формате ГГГГ-ММ-ДД или ДД.ММ.ГГГГ.":
        "Enter the revision date as YYYY-MM-DD or DD.MM.YYYY.",
    " исключён из-за различий в источниках или свойствах значения.":
        " was excluded because the sources or value metadata differ.",
}
