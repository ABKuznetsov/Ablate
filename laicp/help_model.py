"""Shared Ablate handbook and context-help vocabulary. No frontend imports."""
from copy import deepcopy
from re import findall


def _article(key, ru, en, about, why, how, en_about, en_why, en_how, *related):
    return key, dict(
        ru=(ru, about, why, how), en=(en, en_about, en_why, en_how), related=related,
    )


_ARTICLES = dict((
    _article("start", "Первый проект", "First project",
             "Рабочий процесс LA-ICP-MS от импорта до проверяемого результата.",
             "Концентрация зависит от границ интегрирования, содержаний стандартов и методики.",
             "Откройте демонстрацию в меню «Справка» или импортируйте записи. Откройте «Интервалы», проверьте фон и сигнал, затем задайте стандарты. Перейдите к итоговой таблице, проверьте предупреждения и сохраните проект ACF.",
             "A LA-ICP-MS workflow from import to a traceable result.",
             "Concentrations depend on the integration windows, reference values and method.",
             "Open the demo from Help or import acquisitions. Review the background and signal in Intervals, assign standards, check warnings in Series results, and save the ACF project.",
             "import", "intervals", "standards", "results"),
    _article("project", "Проекты ACF и история", "ACF projects and history",
             "ACF хранит записи, области измерений, настройки и результаты работы над серией.",
             "Проект позволяет повторно открыть обработанную серию и проверить исходные данные с её параметрами.",
             "Сохраняйте проект после разметки. Для сравнения вариантов используйте «Сохранить как…». Изменения в текущем сеансе можно отменить и повторить. Для передачи отдельных таблиц используйте экспорт.",
             "ACF stores acquisitions, integration regions and the settings used for the series.",
             "Reopening an ACF lets you examine the original readings with their processing settings.",
             "Save after reviewing integration. Use Save As to branch a project, Undo or Redo to revisit current-session edits, and Export to share individual tables.",
             "import", "export", "trace"),
    _article("import", "Импорт записей и Iolite", "Import acquisitions and Iolite",
             "Загрузка временных рядов с каналами в CPS и проектов Iolite.",
             "Исходная сетка времени и названия каналов используются при интегрировании и сопоставлении эталонов.",
             "Через «Импорт» выберите исходные файлы. Для архива или проекта Iolite воспользуйтесь отдельной командой в меню «Файл». Проверьте имена каналов, время, тип измерения и автоматически предложенные интервалы.",
             "Load acquisition time series in CPS and supported Iolite projects.",
             "Integration and reference matching rely on the native time grid and channel names.",
             "Select acquisitions using Import, or use the Iolite command in File. Check channel names, times, acquisition types and the proposed integration windows.",
             "project", "intervals", "plot"),
    _article("intervals", "Разметка фона и сигнала", "Background and signal windows",
             "Два интервала задают отсчёты фона и отсчёты абляции, входящие в интеграл.",
             "Переходные участки на границах меняют фон, среднее, разброс и концентрацию.",
             "На графике выберите измерение. Используйте «Выбрать фон» и «Выбрать сигнал», перетащите границы или введите секунды в панели. Проверьте количество отсчётов. После приёмки можно включить защиту границ и перейти «Далее».",
             "The two windows select the background and ablation readings used in integration.",
             "Transient readings at the edges change the background, mean, spread and concentration.",
             "Select a measurement. Set Background and Signal on the plot, drag the boundaries or enter seconds in the panel. Check the reading counts. Protect accepted boundaries if needed and proceed with Next.",
             "auto_intervals", "masks", "blank", "processing", "signal"),
    _article("auto_intervals", "Авторазметка и проверка выбросов", "Automatic intervals and spike review",
             "В окне «Авто» можно подобрать границы фона и сигнала или проверить выбросы в заданных интервалах.",
             "Область запуска задаёт измерения для обработки. Защита пропускает принятые границы при новой разметке.",
             "Выберите операцию и измерения. Укажите отступы с начала и конца фона и сигнала в секундах. Нулевые отступы сохраняют автоматически найденные границы. Поиск выбросов можно выключить для авторазметки. Проверка в заданных границах запускается отдельно.",
             "The Auto dialog finds background and signal windows or reviews spikes within existing intervals.",
             "Scope selects the measurements to process. Locking confirmed windows protects them when marking again.",
             "Choose the operation and measurements. Enter inward margins at the start and end of each window in seconds. Zero margins keep the detected boundaries. You can turn off spike detection during automatic marking and still run spike review separately.",
             "intervals", "masks", "blank"),
    _article("masks", "Исключённые участки и выбросы", "Excluded ranges and spikes",
             "Маски исключают отсчёты из расчёта. Фильтр выбросов может заменять отдельные значения.",
             "Каналы могут иметь разные маски. При нормировании используются только подходящие синхронные пары отсчётов.",
             "Выберите «Исключить участок» и проверьте область, канал и основание исключения. В «Обработке» проверьте включённый фильтр. В объяснении числа откройте «Исходные отсчёты» и сопоставьте исходный сигнал, значения после фильтра и признак использования.",
             "Masks exclude readings. Spike filters can replace individual values.",
             "Masks may differ by channel. Normalization uses only simultaneous readings satisfying the estimator's selection rule.",
             "Use Exclude range and review its bounds, channel and reason. Check the filter under Processing. In a calculation explanation, use Source readings to compare the original reading, its filtered value and the inclusion flag.",
             "intervals", "processing", "ratio", "trace"),
    _article("blank", "Холостые пробы", "Instrument blanks",
             "Холостая проба — запись фона прибора с собственным диапазоном и масками.",
             "Её среднее и разброс характеризуют фон. При включении в тренд она даёт дополнительную опорную точку.",
             "Назначьте роль холостой пробы в параметрах измерения. Проверьте диапазон и выбросы. Для числа из её таблицы откройте объяснение и проверьте, какие отсчёты вошли в среднее и SD.",
             "An instrument blank observes the background with its own range and masks.",
             "Its mean and spread characterize background. When selected as an anchor it also supports the background trend.",
             "Set the instrument blank role in Measurement properties and check its bounds and outliers. Inspect a value to see the readings used for the mean and SD.",
             "processing", "drift", "limits"),
    _article("plot", "Графики, каналы и масштаб", "Plots, channels and scales",
             "«Серия» показывает записи вместе, «Сигнал» — выбранное измерение, «Тренд» — изменение во времени.",
             "Логарифмическая шкала, фильтр каналов, тепловая карта и усреднение меняют вид графика.",
             "В «Виде» откройте настройки осей и линий. Укажите шаг X в единицах графика, формат Y и цвет канала. В «Анализе по элементам» можно выводить массовые числа вместо названий, настроить шаг подписей и включить интервалы ошибок и RSD.",
             "Series shows acquisitions together, Signal shows the selection, and Trend shows changes over time.",
             "Log scale, channel selection, heatmaps and averaging change the plot presentation.",
             "Open Axes and lines in View to set the X tick interval, Y format and channel colour. In Element plots you can show mass numbers, change the X label interval, and add error bars and RSD labels.",
             "intervals", "signal", "trace"),
    _article("processing", "Поправки и фон", "Processing and background",
             "Вычитание фона, фильтрация выбросов и поправки формируют чистый сигнал.",
             "Среднее зарегистрированного сигнала, уровень фона и среднее после поправок описывают разные величины.",
             "Откройте «Обработка сигнала». Проверьте модель фона, фильтр и маски для выбранного канала. Сравните значения до и после поправок. Из ячейки «Чистый» откройте отсчёты, чтобы увидеть применённый фон в момент каждого измерения.",
             "Background subtraction, spike filters and corrections produce the net signal.",
             "The recorded mean, applied background and corrected mean each describe a different quantity.",
             "Open Signal processing and check the background model, filter and masks. Compare before and after correction. Inspect a net-signal cell and view the background applied at each reading time.",
             "masks", "drift", "signal", "trace"),
    _article("drift", "Дрейф фона и чувствительности", "Background and sensitivity drift",
             "Коррекция использует временное положение измерений, опорные точки и настройки серии.",
             "Опорные измерения задают применимость модели. При нехватке опор или за их пределами проверьте предупреждения.",
             "Откройте «Коррекция дрейфа» и проверьте группы, стандарты и выбранный фон. Сравните тренды до и после. В объяснении чистого сигнала видны применённый фон, множитель чувствительности и наклон поправки, если они использовались.",
             "Drift correction uses measurement times, anchors and series settings.",
             "The reference acquisitions determine where a model can be applied. Review warnings for missing or out-of-range controls.",
             "Open Drift correction and check the groups, controls and background model. Compare trends before and after. The net-signal explanation shows the applied background, gain and slope if used.",
             "blank", "processing", "quality", "signal", "downhole"),
    _article("downhole", "Фракционирование по глубине · Downhole", "Downhole fractionation",
             "Линейная поправка на изменение отношения аналит/ВС с временем абляции в одной точке.",
             "Форма тренда берётся из назначенного эталона. Так можно отделить воспроизводимый тренд абляции от изменения концентрации.",
             "Включите Downhole в окне коррекции дрейфа. Используйте эталон и образец с сопоставимой матрицей и одинаковыми условиями абляции. Согласуйте начало окон сигнала. В объяснении ppm проверьте коэффициенты модели, границы её времени и исправленные отсчёты. Источники и расхождения между парами видны в деталях.",
             "A linear correction for changes in the analyte/IS ratio over time during a spot ablation.",
             "The assigned reference supplies the trend shape, separating a reproducible ablation trend from a concentration change.",
             "Enable Downhole in Drift correction. Use a matrix-matched reference and identical ablation conditions with aligned signal starts. Inspect ppm for the model coefficients, time coverage and corrected readings.",
             "drift", "ratio", "concentration", "trace"),
    _article("standards", "Эталоны и внутренний стандарт", "References and internal standard",
             "Известные содержания эталонов и содержание ВС в пробе задают масштаб концентраций.",
             "Для разных аналитов могут быть выбраны разные пары внешнего эталона и ВС.",
             "В «Библиотеке эталонов» проверьте материалы и единицы. В «Стандартах» назначьте измерения эталонов и задайте ВС. В «Привязке эталонов» проверьте автоматический или ручной выбор для канала и измерения.",
             "Known reference concentrations and the internal-standard content of a sample set the concentration scale.",
             "Different analytes can be assigned to different external-reference and internal-standard pairs.",
             "Check reference materials and units in the library. Assign reference acquisitions and internal standards in Standards. Check automatic or manual channel assignments in Assign standards.",
             "concentration", "ratio", "results", "limits"),
    _article("signal", "Чистый сигнал, SD, RSD и 2SE", "Net signal, SD, RSD and 2SE",
             "Статистики рассчитаны по выбранным отсчётам сигнала с учётом обработки.",
             "SD описывает разброс отсчётов, RSD — разброс относительно положительного среднего, 2SE — оценку ошибки среднего по отсчётам.",
             "В результатах измерения проверьте фон, среднее, чистый сигнал, SD и N. Формула 2SE = 2 × SD / √N. Откройте объяснение числа для точных входов и единиц.",
             "Signal statistics use the selected readings and active corrections.",
             "SD describes reading spread, RSD is relative to the positive mean, and 2SE describes the standard error of the mean scaled by two.",
             "Check background, mean, net signal, SD and N. The formula is 2SE = 2 × SD / √N. Inspect the cell for exact inputs and units.",
             "intervals", "processing", "ratio", "trace"),
    _article("ratio", "Отношение к ВС", "Internal-standard ratios",
             "Ablate рассчитывает отношение средних или применяет выбранный поотсчётный способ.",
             "Среднее Aᵢ/Iᵢ при Iᵢ > 0 может отличаться от отношения средних A и I. При разных масках состав общих отсчётов меняется.",
             "В методике проверьте выбранное отношение для калибровки. Лист «Нормированные» показывает поотсчётное нормирование. В объяснении ячейки проверьте формулу, ВС, N и общие пары Aᵢ, Iᵢ.",
             "Ablate supports the ratio of means and pointwise estimators.",
             "The mean of Aᵢ/Iᵢ when Iᵢ > 0 can differ from the ratio of means. Different masks change the common reading set.",
             "Check the calibration estimator in Method. The Normalized sheet shows pointwise normalization. Inspect the cell to see the formula, IS, N and contributing pairs Aᵢ, Iᵢ.",
             "standards", "masks", "concentration", "trace"),
    _article("concentration", "Концентрации по Longerich", "Longerich concentrations",
             "Для пригодной пары концентрация образца равна отношению в образце, умноженному на коэффициент калибровки.",
             "Коэффициент использует известные содержания и отношение в эталоне. При нескольких пригодных парах результат измерения может быть медианой.",
             "В итоговой таблице выберите нужную пару. В «Результатах измерения» проверьте сводное значение. В объяснении числа доступны условия отбора пар, фактические входы, коэффициент, единицы и отсчёты пробы и эталона.",
             "For a usable pair, sample concentration is its sample ratio multiplied by the calibration factor.",
             "The factor uses assigned contents and the reference ratio. The measurement result can be the median of several usable estimates.",
             "Select the desired pair in Series Results and compare its value with the measurement result. Inspect the cell to see the pair selection, inputs, factor, units and readings from the sample and reference.",
             "results", "standards", "ratio", "uncertainty", "trace"),
    _article("uncertainty", "Неопределённость концентрации", "Concentration uncertainty",
             "u и 2u выводятся для тех пар и моделей, для которых доступен бюджет неопределённости.",
             "SD и 2SE сигнала, статистический разброс оценок и бюджет неопределённости концентрации имеют разные источники.",
             "Добавьте u или 2u на листе концентраций либо откройте диагностику Longerich. Проверьте состав вкладов и статус бюджета. Для медианы нескольких пар отдельный бюджет не рассчитывается.",
             "u and 2u are reported for supported pairs and models with an available uncertainty budget.",
             "Signal SD and 2SE, variation between pairs and the concentration budget describe different sources of uncertainty.",
             "Add u or 2u on the concentration sheet or open Longerich diagnostics. Review the available contributions and budget status. The median of multiple pairs has no pooled budget.",
             "concentration", "signal", "limits"),
    _article("limits", "Порог 3SD, LOD, LOQ и RL", "3SD threshold, LOD, LOQ and RL",
             "3SD оценивает порог по шуму фона. LOD, LOQ и RL могут быть заданы лабораторной методикой.",
             "Порог отдельного отсчёта и предел выдачи результата описывают разные критерии. Для оценки в концентрации нужна пригодная пара стандартов.",
             "Откройте пределы обнаружения и проверьте источник. Для установленных методикой значений заполните пределы и происхождение в «Методике». В отчёте учитывайте единицы, модель фона и условия применимости оценки.",
             "3SD estimates a threshold from background variation. The laboratory method can provide LOD, LOQ and RL.",
             "A single-reading threshold and a reporting limit represent different criteria. Conversion to concentration requires a usable calibration pair.",
             "Check the source in Detection limits. Record laboratory limits and their provenance in Method. Review units, the background model and threshold applicability when reporting.",
             "blank", "quality", "standards", "uncertainty"),
    _article("results", "Таблицы результатов", "Result tables",
             "Результаты измерения и итоговые таблицы собирают статистики каналов и концентрации.",
             "Один канал может занимать несколько столбцов с разными показателями, а в разрезе пар могут быть несколько строк измерения.",
             "Уточните лист, единицы и пару. Кликните прямо по числу в режиме «Справка по клику» или выделите ячейку и нажмите «Как рассчитано…». Для пустой ячейки посмотрите статус и предупреждения.",
             "Measurement and series tables show channel statistics and concentrations.",
             "A channel can span several metric columns, and a measurement can have several standard-pair rows.",
             "Check the sheet, units and pair. Click the value in Click for help mode, or select it and use How was this calculated? Review the status and warnings for a missing value.",
             "trace", "signal", "concentration", "quality"),
    _article("series_summary", "Сводка серии", "Series summary",
             "Сводка показывает по одному измерению в строке. В ней видны тип, каналы, длительность интервалов, отсчёты сигнала, исключения и состояние.",
             "Таблица помогает сравнить разметку по всей серии и найти измерения, которые требуют проверки.",
             "Откройте сводку с панели или из меню «Вид». Используйте поиск, чтобы отобрать строки. Двойной клик по строке выбирает измерение.",
             "The summary shows one measurement per row, with its type, channels, window durations, signal readings, exclusions and status.",
             "Use the table to compare integration windows across the series and find measurements that need review.",
             "Open the summary from the toolbar or View menu. Search to filter rows. Double-click a row to select its measurement.",
             "intervals", "results", "quality"),
    _article("trace", "Как рассчитано число", "How a value was calculated",
             "Объяснение относится к ячейке и текущей ревизии проекта. Оно показывает формулу, фактические входные величины и участвующие записи.",
             "Так можно проверить, какая пара, какой фон и какие отсчёты использовались для полученного числа.",
             "Включите «Справка по клику» через Shift+F1, затем нажмите по ячейке таблицы. В объяснении откройте «Исходные отсчёты» и выберите фон, сигнал или эталон. Перелистывайте страницы по 200 строк. Esc выключает режим.",
             "An explanation is tied to a cell and project revision. It lists the formula, actual inputs and acquisitions involved.",
             "This lets you check the selected pair, background and readings behind the result.",
             "Use Shift+F1 and click a table cell. Open Source readings and choose the background, signal or reference. Browse readings in pages of 200. Press Esc to exit the mode.",
             "results", "masks", "signal", "concentration"),
    _article("quality", "Контроль качества и готовность", "Quality control and readiness",
             "Матрица качества и контрольные карты сводят предупреждения, статус привязок и поведение контрольных материалов.",
             "Проверка интервалов и контрольных измерений помогает понять, подходит ли результат для отчёта.",
             "Проверьте предупреждения на итоговой таблице и в QA/QC. Уточните отклонения по каналам и опорным измерениям. При необходимости вернитесь к интервалам, маскам и привязкам. Проверьте статус после пересчёта.",
             "The quality matrix and control charts collect warnings, assignment status and control material behaviour.",
             "Reviewing integration and control measurements helps determine suitability for reporting.",
             "Review warnings in Series results and QA/QC. Check deviations by channel and reference. Revisit windows, masks and assignments as needed and verify the status after recalculation.",
             "results", "standards", "drift", "limits"),
    _article("export", "Экспорт результатов и графиков", "Export results and figures",
             "Экспорт разделяет сводные таблицы, диагностические данные, профили и рисунки.",
             "Таблица с результатами удобна для отчёта. ACF сохраняет также исходные данные и параметры для повторной проверки.",
             "Выберите нужные единицы и запустите «Экспорт». Excel подходит для серии, CSV для отдельных таблиц, «Рисунок для статьи» для графика. Перед отправкой проверьте имена листов, единицы и предупреждения.",
             "Export supports summary tables, diagnostics, profiles and figures.",
             "A result table is suitable for reporting. ACF also preserves the original measurements and settings for further review.",
             "Choose units in the workspace and use Export. Select Excel for the series, CSV for individual tables, or Publication figure for a plot. Check sheet names, units and warnings before delivery.",
             "project", "results", "quality"),
    _article("plugins", "Плагины и оболочки", "Plugins and frontends",
             "Центр плагинов управляет расширениями методов, ресурсов и оболочек.",
             "Qt, Tk и другие клиенты могут пользоваться общими командами, справкой и структурированными данными Ablate.",
             "Откройте «Плагины» и проверьте источник, версию и требования расширения. Для собственного расширения откройте мастер создания и выберите нужные возможности. Справку по действиям используйте в любой поддерживающей её оболочке.",
             "Plugin Center manages method, resource and frontend extensions.",
             "Qt, Tk and other clients share Ablate actions, help and structured data.",
             "Open Plugin Center to check the source, version and requirements. Use the plugin builder to select features for your own extension. Use context help in a frontend that supports it.",
             "help", "start"),
    _article("methods", "Методика расчёта и формулы", "Calculation method and formulas",
             "Подробное описание обработки LA-ICP-MS в Ablate.",
             "Общие формулы помогают проверить, как связаны результаты и параметры проекта.",
             "Используйте справочные формулы вместе с объяснениями отдельных чисел. В них приведены фактические значения текущей ревизии.",
             "A detailed description of LA-ICP-MS processing in Ablate.",
             "The general formulas explain how results and project settings relate.",
             "Use the formulas alongside individual result explanations, which provide the inputs from the current revision.",
             "signal", "ratio", "concentration", "uncertainty", "limits"),
    _article("help", "Справка по клику и поиск", "Click for help and search",
             "Кнопка «Справка» на панели и Shift+F1 включают выбор элемента. F1 открывает справочник.",
             "Режим позволяет изучить элементы управления и числа в таблицах без выполнения команд кликом.",
             "Щёлкните по кнопке, вкладке, меню или ячейке. Ablate обведёт элемент и покажет карточку рядом с ним. Щёлкайте дальше для просмотра других тем. Esc завершает режим.",
             "Use the Help button or Shift+F1 to choose a control for help. F1 opens the handbook.",
             "Explore controls and table values without triggering commands by clicking them.",
             "Click a button, tab, menu item or cell. Ablate outlines the target and displays a card beside it. Continue clicking to explore more topics, and press Esc to finish.",
             "start", "results", "trace"),
))

_LOCATIONS = {
    "start": "demo guide", "project": "new open save save_as optimize_project undo redo history about",
    "import": "import import_iolite", "intervals": "intervals regions integrate_series measurement",
    "auto_intervals": "auto_intervals",
    "processing": "processing", "drift": "drift", "plot": "series trend comparison profile fft toggle_sidebar periodic",
    "standards": "standards_read calibration bind_standards", "concentration": "longerich",
    "limits": "detection protocol", "quality": "quality overview stability", "results": "results series_results",
    "series_summary": "report.layout-series.summary",
    "export": "export xlsx csv origin iolite_xlsx figure profile_csv drift_csv pairs_csv fft_csv",
    "plugins": "plugins updates", "help": "help shortcuts search settings panels help_catalog help_topic",
    "trace": "explain_result result_readings", "downhole": "set_downhole",
}
_ACTION_TOPICS = {action: key for key, actions in _LOCATIONS.items() for action in actions.split()}

# Visible labels cover controls supplied by older or third-party presentations.
_LABEL_GROUPS = {
    "auto_intervals": ("авторазметка", "авто для новых", "проверить выбросы фона", "automatic intervals",
                       "auto unmarked", "review background spikes"),
    "intervals": ("выбрать фон", "выбрать сигнал", "далее", "защита принятых границ", "select background",
                  "select signal", "next", "protect accepted boundaries", "фон", "background"),
    "plot": ("серия", "сигнал", "тренд", "лог y", "вписать", "тепловая карта", "каналы", "сравнить",
             "series", "signal", "trend", "log y", "fit", "heatmap", "channels", "compare"),
    "masks": ("исключить участок", "исключённые участки", "exclude range", "excluded ranges"),
    "standards": ("привязка эталонов", "assign standards"),
    "trace": ("как рассчитано", "показать расчёт", "how was this calculated", "show calculation"),
    "results": ("концентрации", "чистый сигнал", "нормированные", "concentrations", "net signal", "normalized"),
}
_LABEL_TOPICS = {label: key for key, labels in _LABEL_GROUPS.items() for label in labels}

_LAYOUT = {
    "version": 1,
    "browse": {"command": "help_catalog", "shortcut": "F1"},
    "release_notes": {"label": {"ru": "Что нового…", "en": "What’s new…"}},
    "inspect": {"command": "help_topic", "shortcut": "Shift+F1", "toolbar_action": "help",
                "label": {"ru": "Справка по клику", "en": "Click for help"}},
    "calculation": {"command": "explain_result", "readings": "result_readings",
                    "label": {"ru": "Как рассчитано…", "en": "How was this calculated?"}},
}

UI_TEXT = {
    "title": ("Справочник Ablate", "Ablate handbook"),
    "search": ("Найти тему, команду или формулу", "Find a topic, command or formula"),
    "on": ("Кликните по элементу или числу · Esc — выйти", "Click a control or value · Esc to exit"),
    "off": ("Завершить справку по клику", "Exit click for help"),
    "empty": ("Темы не найдены", "No matching topics"),
    "copy": ("Копировать", "Copy"),
    "close": ("Закрыть", "Close"),
    "readings": ("Исходные отсчёты", "Source readings"),
    "calculation": ("К расчёту", "Back to calculation"),
    "previous": ("Назад", "Previous"),
    "next": ("Далее", "Next"),
}


def interface():
    return deepcopy(_LAYOUT)


def card_geometry(width, height, x, y, *, readings=False):
    """Position the card beside the click and within its host window."""
    w = max(1, min(600 if readings else 418, width - 16))
    h = max(1, min(386 if readings else 314, height - 16))
    left = x + 14 if x + 14 + w <= width - 8 else x - 14 - w
    top = y + 16 if y + 16 + h <= height - 8 else y - 12 - h
    return max(8, min(left, width - w - 8)), max(8, min(top, height - h - 8)), w, h


def label(spec, lang):
    labels = spec["label"]
    return labels.get(lang, labels["ru"])


def _language(lang):
    return "en" if lang == "en" else "ru"


def _words(text):
    return findall(r"[\w]+", text.casefold().replace("ё", "е"))


def catalogue(query="", lang="ru", actions=None):
    lang = _language(lang)
    words = _words(query)
    index = {k: [] for k in _ARTICLES}
    for action, spec in (actions or {}).items():
        key = _ACTION_TOPICS.get(action)
        if key:
            index[key].extend((action, *spec.get("label", {}).values(), *spec.get("short", {}).values()))
    entries = []
    for key, info in _ARTICLES.items():
        title, about, *_ = info[lang]
        haystack = " ".join(_words(" ".join((key, *info["ru"], *info["en"], *index[key]))))
        if all(word in haystack for word in words):
            entries.append(dict(id=key, title=title, description=about))
    return entries


def topic(target="start", lang="ru", actions=None):
    """Resolve shared command IDs first. Use labels for toolkit-specific controls."""
    lang = _language(lang)
    key = _ARTICLES.get(target) and target or _ACTION_TOPICS.get(target)
    label = target.strip().rstrip(".…").casefold()
    if key is None:
        key = _LABEL_TOPICS.get(label)
    if key is None:
        key = next((_ACTION_TOPICS[action] for action, spec in (actions or {}).items()
                    if action in _ACTION_TOPICS and any(label == name.rstrip(".…").casefold()
                    for name in (*spec["label"].values(), *spec.get("short", {}).values()))), "help")
    title, *body = _ARTICLES[key][lang]
    headings = ("What", "Why", "How to use") if lang == "en" else (
        "Что это", "Зачем", "Как пользоваться")
    sections = [dict(title=h, text=t) for h, t in zip(headings, body)]
    if key == "methods":
        from .method_info import help_text
        sections.append(dict(title="", text=help_text(lang)))
    return dict(id=key, title=title, sections=sections,
                related=[dict(id=k, title=_ARTICLES[k][lang][0]) for k in _ARTICLES[key]["related"]])


def article_text(article):
    return "\n\n".join("\n".join(filter(None, (part["title"], part["text"]))) for part in article["sections"])


class ContextActions:
    """Shared article selection and recovery when a calculation cannot be explained."""

    def invoke(self, section, **request):
        spec = self.contract.ui["help"]
        command = spec["calculation"]["readings"] if section == "readings" else spec[section]["command"]
        return self.contract.dispatch(command, **request)

    def inspect(self, target, parent=None, *, anchor=None, point=None, caption="", note=""):
        article = self.invoke("inspect", target=str(target)[:256])
        return self._card(parent, anchor, point).article(article, caption, note)

    def explain(self, selection, parent=None, *, anchor=None, point=None):
        target = selection.get("target")
        caption, note = selection.get("caption", ""), selection.get("note", "")
        if target is None:
            return self.inspect(selection["topic"], parent, anchor=anchor, point=point, caption=caption, note=note)
        try:
            report = self.invoke("calculation", target=target)
        except (ValueError, KeyError, OSError, RuntimeError, ArithmeticError) as exc:
            return self.inspect(selection["topic"], parent, anchor=anchor, point=point, caption=caption, note=str(exc))
        return self._card(parent, anchor, point).calculation(report, note)
