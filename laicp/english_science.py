"""English display strings for plots, measurements and numerical diagnostics."""

EN = {
    # analysis.py
    "Выберите одно окно усреднения по отсчётам или периодам лазера.":
        "Choose one averaging window in readings or laser periods.",
    "Сначала укажите положительную частоту лазера.": "Enter a positive laser frequency first.",
    "Для усреднения по периодам нужен равномерный шаг всей записи (отклонение до 2 %).":
        "Averaging by laser period requires uniform sampling throughout the trace (up to 2% variation).",
    "Меньше двух отсчётов в окне. Увеличьте число периодов.":
        "Fewer than two readings in the window. Increase the number of periods.",
    "Окно усреднения длиннее всей записи.": "The averaging window is longer than the entire trace.",
    "Выберите измерение.": "Select a measurement.",
    "Неизвестный вид сигнала серии.": "Unknown signal type for the series.",
    "Неизвестное окно.": "Unknown window.",
    "Сначала укажите частоту лазера.": "Enter the laser frequency first.",
    "Для усреднения нужен равномерный шаг (отклонение до 2 %).":
        "Averaging requires uniform sampling (up to 2% variation).",
    "Слишком длинное окно для выбранного интервала.": "The window is too long for the selected interval.",

    # analytics.py
    "Проверьте параметры расчёта.": "Check the calculation settings.",
    "Параметр": "Parameter",
    "Значение": "Value",
    "Серия": "Series",
    "Контроль": "Control",
    "Источник": "Source",
    "Ссылка": "Link",
    "ID карточки": "Record ID",
    "Повторяемость": "Repeatability",
    "Отклонения": "Deviations",
    "Сопоставлено значений — ": "Values matched — ",
    ". Окон — ": ". Windows — ",
    "Проверьте, что материал не использовался при калибровке.":
        "Check that the material was not used for calibration.",
    "Пороги и разброс": "Thresholds and variability",
    "Измерение": "Measurement",
    "Отсчётов фона": "Background readings",
    "Отсчётов сигнала": "Signal readings",
    "Внешний эталон": "External standard",
    "ВС": "IS",
    "Метод": "Method",
    "Для холостой пробы фон рассчитан по всей записи. Окно сигнала отсутствует.":
        "For a blank, the background is calculated over the entire trace. There is no signal window.",
    "Оценка типа A учитывает разброс в окнах сигнала и фона. Вклад повторяемости в ppm доступен для одного эталона и одного ВС без поправок.":
        "The Type A estimate accounts for variability in the signal and background windows. The repeatability contribution in ppm is available for one external standard and one IS without corrections.",
    "Устойчивость": "Stability",
    "Запрошено, с": "Requested duration, s",
    "Каналы": "Channels",
    "Начало, с": "Start, s",
    "Конец, с": "End, s",
    "Отсчётов": "Readings",
    "Использованы": "Used",
    "Пропущен ": "Skipped ",
    "Окно ": "Window ",
    " с. ": " s. ",
    "Всплески": "Spikes",
    "В предложенном окне": "In proposed window",
    "Да": "Yes",
    "Нет": "No",
    "Неизвестный вид анализа.": "Unknown analysis type.",
    "Итог": "Summary",
    "Условия": "Conditions",

    # background.py
    "совпадают центры разных окон": "distinct windows have the same midpoint",
    "неизвестно время накопления канала": "channel dwell time is unknown",
    "CPS × время накопления не согласуется с целым счётом": "CPS × dwell time is inconsistent with an integer count",
    "менее 50 % нулевых отсчётов": "fewer than 50% of readings are zero",
    "окна фона перекрываются": "background windows overlap",
    "Устойчивый фон серии — ": "Robust series background — ",
    "Исключено всплесков фона — ": "Background spikes excluded — ",
    "Выбросов в окне фона — ": "Outliers in background window — ",
    "Выброс фона · для этого канала использованы соседние окна": "Background outlier · nearby windows used for this channel",
    "Окно фона исключено как выброс": "Background window excluded as an outlier",

    # calibration.py
    "При коррекции чувствительности нужны измерения одного типа.":
        "Sensitivity correction requires measurements of the same type.",
    "Отсутствует канал аналита или ВС.": "The analyte or IS channel is missing.",
    "Недоступна поправка чувствительности.": "Sensitivity correction is unavailable.",
    "Укажите концентрацию ВС в образце.": "Enter the IS concentration in the sample.",
    "Укажите концентрации аналита и ВС в эталоне.": "Enter the analyte and IS concentrations in the standard.",
    "Чистый сигнал аналита или ВС в эталоне ≤ 0.": "Net analyte or IS signal in the standard ≤ 0.",
    "Коэффициент вне численного диапазона.": "The factor is outside the numeric range.",

    # detection.py
    "Холостая проба. Фон по всей записи, окна сигнала нет.":
        "Blank. The entire trace is used for background. There is no signal window.",
    "Для эталона состав задаётся отдельно. Расчёт ppm доступен для образца.":
        "Set the standard composition separately. Select a sample to calculate ppm.",
    "Для ppm нужны один назначенный эталон и один внутренний стандарт (ВС).":
        "Calculating ppm requires one assigned external standard and one internal standard (IS).",
    "Образец и эталон используют одну запись.": "The sample and standard share the same trace.",
    "Для оценки в ppm нужны локальные средние без фильтра и поправок в образце и эталоне.":
        "Estimation in ppm requires local means without filtering or corrections for both sample and standard.",
    "Укажите концентрацию ВС в образце и эталоне.": "Enter the IS concentrations in the sample and standard.",
    "Концентрация ВС задана.": "IS concentration specified.",
    "Для оценки в ppm нужны исходные окна без обработки плагинами.":
        "Estimation in ppm requires original windows without plugin processing.",
    "В образце или эталоне отсутствует канал аналита или ВС.":
        "The analyte or IS channel is missing from the sample or standard.",
    "Не задана концентрация аналита в эталоне.": "The analyte concentration in the standard is missing.",
    "Нужны положительные чистые сигналы ВС и аналита в эталоне и ВС в образце.":
        "The net IS and analyte signals in the standard and the net IS signal in the sample must be positive.",
    "Не удалось определить коэффициент калибровки.": "Unable to determine the calibration factor.",
    "Чистый сигнал аналита ≤ 0. Для него оценка повторяемости в ppm недоступна.":
        "Net analyte signal ≤ 0. Repeatability in ppm cannot be estimated.",
    "Значение ppm вне численного диапазона.": "The ppm value is outside the numeric range.",
    "Разброс отсутствует или оценка повторяемости в ppm вне численного диапазона.":
        "There is no variability or the repeatability estimate in ppm is outside the numeric range.",
    "Вклад повторяемости не меньше самой оценки в ppm. Линейное приближение ненадёжно.":
        "The repeatability contribution equals or exceeds the estimate in ppm. The linear approximation is unreliable.",
    "Сигнал ВС либо сигнал аналита в эталоне на уровне шума. Оценка в ppm ненадёжна.":
        "The IS signal or the analyte signal in the standard is at the noise level. The estimate in ppm is unreliable.",
    "SD фона равна нулю. Порог по такому фону недостоверен.":
        "Background SD is zero. The resulting threshold is unreliable.",
    "Чистый сигнал не превышает 3 SD фона.": "The net signal does not exceed 3 background SDs.",
    "Порог в ppm вне численного диапазона.": "The threshold in ppm is outside the numeric range.",
    "Оценочный порог для отдельного отсчёта равен 3 SD фона в чистых CPS и среднему фону + 3 SD в измеренных CPS. Для подтверждения предела обнаружения метода нужны независимые холостые пробы.":
        "For an individual reading, the estimated threshold is 3 background SDs in net CPS and the mean background plus 3 background SDs in measured CPS. Independent blanks are needed to confirm the method detection limit.",
    "Чистый сигнал — разность средних исходных отсчётов до фильтрации и поправок. Стандартная неопределённость типа A для этого контраста равна √(SD² сигнала / n сигнала + SD² фона / n фона). SD рассчитаны с делителем n − 1.":
        "The net signal is the difference between the means of the raw readings before filtering and corrections. Its Type A standard uncertainty is √(signal SD² / signal n + background SD² / background n). Each SD uses a divisor of n − 1.",
    "Предполагаются независимые отсчёты и постоянный уровень внутри каждого окна. Дрейф, неоднородность профиля и автокорреляция могут искажать оценку.":
        "Readings are assumed to be independent and the level constant within each window. Drift, profile heterogeneity and autocorrelation can bias the estimate.",
    "Порог в ppm пересчитан по коэффициенту одной калибровочной пары при измеренном уровне ВС.":
        "The threshold in ppm uses the factor from one calibration pair at the measured IS level.",
    "Вклад повторяемости в ppm получен умножением концентрации на корень из суммы квадратов относительных u чистых сигналов аналита и ВС в образце и эталоне. Приближение первого порядка предполагает малый относительный разброс и независимость каналов.":
        "The repeatability contribution in ppm is the concentration multiplied by the root sum of squares of the relative standard uncertainties of the net analyte and IS signals in the sample and standard. This first-order approximation assumes small relative variability and independent channels.",
    "Показан только вклад повторяемости отсчётов. Полная неопределённость концентрации требует учёта состава эталона, содержания ВС, матричных эффектов и других источников.":
        "Only the contribution from repeatability of readings is shown. Full concentration uncertainty must also account for standard composition, IS concentration, matrix effects and other sources.",
    "Канал": "Channel",
    "Чистый до поправок, CPS": "Net before corrections, CPS",
    "Порог чистого, CPS": "Net threshold, CPS",
    "Порог измеренного, CPS": "Measured threshold, CPS",
    "u типа A чистого, CPS": "Type A u of net signal, CPS",
    "Порог, ppm": "Threshold, ppm",
    "Оценка, ppm": "Estimate, ppm",
    "u повторяемости, ppm": "Repeatability u, ppm",
    "Примечание": "Note",
    "Средний фон, CPS": "Mean background, CPS",
    "SD фона, CPS": "Background SD, CPS",
    "Средний сигнал, CPS": "Mean signal, CPS",
    "SD сигнала, CPS": "Signal SD, CPS",
    "n фона": "Background n",
    "n сигнала": "Signal n",
    "Эталон": "Standard",

    # drift.py
    "Нет опор, оставлен локальный фон": "No anchors, local background retained",
    "Одна фоновая опора": "One background anchor",
    "Локальный фон вне опор": "Local background outside anchor range",
    "Мало повторов": "Too few replicates",
    "Нет канала в эталоне": "Channel missing from standard",
    "Эталон ≤ 0 CPS": "Standard ≤ 0 CPS",
    "Вне эталонов": "Outside standard range",

    # drift_plot.py
    "Время от начала серии, с": "Time from start of series, s",
    "Условное время серии, с": "Nominal series time, s",
    "Время от первого отсчёта серии, с": "Time from first reading in series, s",
    "Нет включённых измерений для выбранного канала.": "No included measurements for the selected channel.",
    "Чистый сигнал образцов": "Net sample signal",
    "Чистый сигнал стандартов": "Net standard signal",
    "Чистый сигнал": "Net signal",
    "  ·  Фон, CPS": "  ·  Background, CPS",
    "До": "Before",
    "До коррекции": "Before correction",
    "После": "After",
    "После коррекции": "After correction",
    "Измер.": "Meas.",
    "Измеренный": "Measured",
    "Прим.": "Appl.",
    "Применённый": "Applied",
    "Модель": "Model",
    "Хол.": "Bl.",
    "Холостые": "Blanks",
    "Вне шкалы": "Off scale",
    "Контр.": "Ctrl.",
    "Нет значений фона.": "No background values.",
    "Контрольный стандарт": "Control standard",
    " вне шкалы": " off scale",
    "Время фона, с": "Background time, s",
    "Измеренный фон, CPS": "Measured background, CPS",
    "Модель фона, CPS": "Background model, CPS",
    "Время сигнала, с": "Signal time, s",
    "Применённый фон, CPS": "Applied background, CPS",

    # figure.py
    "Недопустимый текст подписи рисунка.": "Invalid figure label.",
    "Длина подписи не должна превышать 512 символов.": "A label cannot exceed 512 characters.",
    "Координаты рисунка должны быть конечными числами.": "Figure coordinates must be finite numbers.",
    "Невозможно разметить шкалу для этого диапазона значений.": "Unable to generate ticks for this range.",
    "Слишком близкие значения для разметки оси рисунка.": "The values are too close to generate axis ticks.",
    "Недостаточно места для ": "Insufficient space for ",
    " подписей измерений. Выберите более широкое полотно или сократите серию.":
        " measurement labels. Choose a wider figure or shorten the series.",
    "Укажите координаты X и тип шкалы.": "Specify X coordinates and the scale type.",
    "Каждой точке нужна подпись образца.": "Each point needs a sample label.",
    "При ширине ": "A width of ",
    " мм можно показать до ": " mm allows up to ",
    " образцов.": " samples.",
    "Координаты X должны строго возрастать.": "X coordinates must increase strictly.",
    "Проверьте названия и границы измерений на оси времени.":
        "Check measurement names and boundaries on the time axis.",
    "Для маркера нужны координата и подпись.": "A marker needs a coordinate and label.",
    "Маркеры частот применимы только к числовой оси.": "Frequency markers require a numeric axis.",
    "На одной панели можно показать от 1 до 12 каналов.": "Each panel can show 1 to 12 channels.",
    "Проверьте подпись и шкалу опорных линий.": "Check reference line labels and scale.",
    "Укажите цвет канала в формате #RRGGBB.": "Enter the channel color as #RRGGBB.",
    "Проверьте координаты и стиль ряда рисунка.": "Check the series coordinates and style.",
    "Проверьте имя канала и длины рядов данных и погрешностей.":
        "Check the channel name and the lengths of the data and uncertainty arrays.",
    "Стандартное отклонение не может быть отрицательным.": "Standard deviation cannot be negative.",
    "Нет значений для выбранной шкалы. Для логарифма нужны положительные значения.":
        "No values for the selected scale. A logarithmic scale requires positive values.",
    "Увеличьте ширину рисунка или сократите подпись оси Y.":
        "Increase the figure width or shorten the Y-axis label.",
    "Нужно от 1 до 3 панелей и ширина 85, 120 или 180 мм.": "Choose 1 to 3 panels and a width of 85, 120 or 180 mm.",
    "Проверьте поля и диапазон значений рисунка.": "Check the figure fields and value range.",

    # integration.py
    "Фон": "Background",
    "Сигнал": "Signal",
    "Неизвестный параметр интервала.": "Unknown interval parameter.",
    "Введите конечное число секунд.": "Enter a finite number of seconds.",
    "Нужны хотя бы два отсчёта со строго возрастающим временем.":
        "At least two readings with strictly increasing times are required.",
    "Проверьте исходные границы интервала.": "Check the original interval boundaries.",
    "Длительность должна быть положительной.": "Duration must be positive.",
    "Время вне пределов записи.": "Time is outside the trace.",
    "В интервале нужны хотя бы два отсчёта. Начало должно быть раньше конца.":
        "The interval needs at least two readings. The start must precede the end.",
    "Неизвестная роль измерения.": "Unknown measurement role.",
    "Неизвестный тип измерения.": "Unknown measurement type.",
    "Укажите интервалы фона и сигнала.": "Specify the background and signal intervals.",
    ". Укажите две границы в секундах.": ". Specify two boundaries in seconds.",
    ". Начало интервала должно быть раньше конца.": ". The interval must start before it ends.",
    "Фон и сигнал не должны пересекаться.": "The background and signal must not overlap.",
    " вне пределов записи (": " outside the trace (",
    " с).": " s).",
    ". В интервале нужны хотя бы два отсчёта.": ". The interval needs at least two readings.",
    "После привязки к отсчётам интервалы фона и сигнала пересекаются.":
        "The background and signal intervals overlap after snapping to readings.",

    # local_drift_plot.py
    "Тренд до": "Trend before",
    "Тренд после": "Trend after",
    "Нет данных для выбранного канала.": "No data for the selected channel.",
    "Фон, CPS": "Background, CPS",
    "Чистый сигнал, CPS": "Net signal, CPS",
    "Фон холостой пробы, CPS": "Blank background, CPS",
    "Время от начала измерения, с": "Time from start of measurement, s",
    "Недостаточно отсчётов для тренда.": "Too few readings to fit a trend.",
    "Значения до и после совпадают": "Values before and after are identical",
    " с  ·  CPS": " s  ·  CPS",

    # longerich.py
    "Чистый сигнал ВС в образце ≤ 0.": "Net IS signal in sample ≤ 0.",
    "Чистый сигнал аналита в образце ≤ 0.": "Net analyte signal in sample ≤ 0.",
    "Концентрация вне численного диапазона.": "Concentration is outside the numeric range.",
    "Учтено": "Included",
    "Для расчёта концентраций выберите образец.": "Select a sample to calculate concentrations.",
    "Пар": "Pairs",
    "Статус": "Status",
    "Вклады": "Contributions",
    "№ эталона": "Standard No.",
    "R пробы": "Sample R",
    "R ВС пробы": "Sample IS R",
    "R эталона": "Standard R",
    "R ВС эталона": "Standard IS R",
    "C ВС пробы": "Sample IS C",
    "C эталона": "Standard C",
    "C ВС эталона": "Standard IS C",
    "Сигнал пробы": "Sample signal",
    "Фон пробы": "Sample background",
    "Сигнал эталона": "Standard signal",
    "Фон эталона": "Standard background",
    "Материал": "Material",
    "Запись источника": "Source record",
    "ВС · задано": "IS · specified",
    "Укажите C ВС в пробе.": "Enter the IS concentration in the sample.",
    "Медиана пар": "Median of pairs",
    "См. погрешности пар. Общие входные данные.": "See uncertainties for individual pairs. The inputs are shared.",
    "Назначьте внешний эталон и ВС.": "Assign an external standard and an IS.",
    "Причины на листе «Пары».": "See the Pairs sheet for the reasons.",
    "Средний чистый сигнал за окно в CPS с выбранными поправками.":
        "Mean net signal in the window in CPS with the selected corrections.",
    "Массовая концентрация элемента, ppm. ВС — внутренний стандарт.":
        "Element concentration by mass, ppm. IS stands for internal standard.",
    "Чувствительность": "Sensitivity",
    "S = (R эталона / C эталона) × (R ВС пробы / R ВС эталона) × (C ВС эталона / C ВС пробы)":
        "S = (standard R / standard C) × (sample IS R / standard IS R) × (standard IS C / sample IS C)",
    "Расчёт": "Calculation",
    "C = R пробы / S. Для нескольких пригодных пар Ablate берёт медиану C.":
        "C = sample R / S. For multiple valid pairs, Ablate uses the median C.",
    "Погрешности": "Uncertainties",
    "Абсолютные вклады в ppm. u — корень из суммы квадратов учтённых вкладов. 2u при k = 2 не гарантирует 95 % охват. Пустая ячейка означает пропущенный вклад.":
        "Absolute contributions in ppm. The standard uncertainty u is the root sum of squares of the included contributions. An expanded uncertainty of 2u at k = 2 does not guarantee 95% coverage. An empty cell indicates an omitted contribution.",
    "Предпосылки": "Assumptions",
    "Учтена ковариация каналов в каждом окне. Отсчёты, окна, заданные составы и записи считаются независимыми. Возможны автокорреляция, неоднородность и систематические эффекты.":
        "Channel covariance is accounted for within each window. Readings, windows, specified compositions and traces are assumed to be independent. Autocorrelation, heterogeneity and systematic effects are possible.",
    "Распространение": "Propagation",
    "Окон для редкого счёта": "Windows for low counts",
    "Вся серия": "Entire series",
    "Рассчитано каналов — ": "Channels calculated — ",
    ". Погрешности учитывают только указанные вклады. См. листы «Пары» и «Погрешности».":
        ". Uncertainties include only the specified contributions. See the Pairs and Uncertainties sheets.",
    "Нет расчётных концентраций. Проверьте привязки и ppm в «Калибровке», затем причины на листе «Пары».":
        "No concentrations calculated. Check assignments and ppm values in Calibration, then review the reasons on the Pairs sheet.",
    "Концентрации": "Concentrations",
    "Пары": "Pairs",
    "Сигналы": "Signals",
    "Составы": "Compositions",

    # plot.py
    "Нет данных для выбранных каналов.": "No data for the selected channels.",
    "линейную": "linear",
    "логарифмическую": "logarithmic",
    "Щелчок — включить ": "Click to switch to a ",
    " шкалу Y.\nДвойной щелчок — автоподбор по Y.": " Y scale.\nDouble-click to fit the Y range automatically.",
    "активной записи": "active trace",
    "графику": "plot",
    "Протяните мышью по ": "Drag across the ",
    ", удерживая левую кнопку.": ", holding down the left mouse button.",
    "   ·   Esc — отмена": "   ·   Esc to cancel",
    "Выделите интервал внутри активной записи.": "Select an interval within the active trace.",
    "Нужно хотя бы два отсчёта.": "At least two readings are required.",
    "Начните выделение внутри активной записи.": "Start the selection within the active trace.",
    "Для такого размера снимка выберите меньше каналов.": "Select fewer channels for a snapshot of this size.",
    "Недостаточно памяти для снимка графика.": "Insufficient memory for the plot snapshot.",
    "Нет положительных значений. Выберите линейную шкалу.": "No positive values. Choose a linear scale.",
    "Нет данных. Проверьте калибровку и выбранные каналы.": "No data. Check calibration and the selected channels.",
    "Нет значений для выбранной шкалы": "No values for the selected scale",

    # quality.py
    "Точка": "Spot",
    "Профиль": "Profile",
    "Материал совпадает с эталоном калибровки или дрейфа. Проверка не является независимой.":
        "This material is also used for calibration or drift correction. The check is not independent.",
    "В карточке нет значения для канала": "No value for this channel in the record",
    "Измерение исключено из сводки": "Measurement excluded from summary",
    "Канал не измерен": "Channel not measured",
    "Канал выбран как ВС и не проверяется": "This channel is used as the IS and is excluded from the check",
    " ppm из проверочной карточки": " ppm from the control record",
    "Не задана концентрация ВС": "IS concentration missing",
    "Не выбран внешний эталон": "No external standard selected",
    "Не выбран ВС": "No IS selected",
    "Не удалось рассчитать ppm": "Unable to calculate ppm",
    "Окна одной записи усреднены": "Windows from the same trace were averaged",
    "Одна запись, SD и RSD не определены": "Only one trace, SD and RSD undefined",
    "Нет результатов в ppm": "No results in ppm",
    "Выберите измерения для проверки.": "Select measurements to check.",
    "Одно измерение выбрано несколько раз.": "A measurement was selected more than once.",
    "Холостую пробу нельзя использовать для проверки.": "A blank cannot be used for this check.",
    "» уже участвует в калибровке или поправке чувствительности.":
        "» is already used for calibration or sensitivity correction.",
    "Исключённые измерения не участвуют в расчёте.": "Excluded measurements are omitted from the calculation.",
    "Для отложенных эталонов недостающие концентрации ВС (": "Missing IS concentrations for held-out standards (",
    ") взяты из проверочной карточки только для этого расчёта.":
        ") were taken from the control record for this calculation only.",
    "Нет рассчитанных концентраций для сравнения с карточкой.":
        "No calculated concentrations to compare against the record.",
    "Контрольный материал": "Control material",
    "№ записи": "Trace No.",
    "Тип": "Type",
    "Измерено, ppm": "Measured, ppm",
    "В карточке, ppm": "Record value, ppm",
    "Разность, ppm": "Difference, ppm",
    "Модуль разности, ppm": "Absolute difference, ppm",
    "Отклонение, %": "Deviation, %",
    "Число записей": "Number of traces",
    "Среднее, ppm": "Mean, ppm",
    "Смещение, %": "Bias, %",

    # series.py
    "Некорректная структура проекта.": "Invalid project structure.",
    "Некорректная структура исходных таблиц Iolite.": "Invalid source Iolite table structure.",
    "Некорректный пустой проект.": "Invalid empty project.",
    "Время должно строго возрастать.": "Time must increase strictly.",
    "Некорректный сохранённый результат плагина.": "Invalid saved plugin result.",
    "Некорректные параметры дрейфа.": "Invalid drift settings.",
    "Допускается до 2000 интервалов.": "Up to 2000 intervals are allowed.",
    "Проект без интервалов не может содержать измерения или настройки обработки.":
        "A project without intervals cannot contain measurements or processing settings.",
    "Укажите название до 160 символов.": "Enter a name of up to 160 characters.",
    "Некорректный признак включения в сводку.": "Invalid summary inclusion flag.",
    "Неизвестный метод расчёта фона.": "Unknown background method.",
    "Недопустимый параметр удаления всплесков.": "Invalid spike removal setting.",
    "Выберите множитель порога Хампеля 3, 5 или 7.": "Select a Hampel threshold multiplier of 3, 5 or 7.",
    "Неизвестное окно усреднения.": "Unknown averaging window.",
    "Скорость, частота и концентрация должны быть положительными.":
        "Speed, frequency and concentration must be positive.",
    "Для каждого интервала нужны минимум два отсчёта в пределах файла.":
        "Each interval must contain at least two readings within the file.",
    "Холостую пробу нельзя использовать для калибровки.": "A blank cannot be used for calibration.",
    "Чтобы исключить эталон из сводки, сначала снимите его выбор в калибровке.":
        "Deselect the standard in Calibration before excluding it from the summary.",
    "Проверьте стандартные неопределённости составов в ppm.":
        "Check the standard uncertainties of the composition values in ppm.",
    "Для эталона нужны положительные концентрации в ppm.": "The standard requires positive concentrations in ppm.",
    "Проверьте каналы внутренних стандартов.": "Check the internal standard channels.",
    "Эталон должен быть уникальным и входить в сводку. Холостая проба не подходит.":
        "Each standard must be unique and included in the summary. Blanks are ineligible.",
    "Название эталона должно быть не длиннее 160 символов.": "The standard name cannot exceed 160 characters.",
    "У повторов одного материала должны совпадать составы.":
        "Replicates of the same material must have identical compositions.",
    "Ожидался словарь карточек эталонов.": "Expected a dictionary of standard records.",
    "Карточка должна относиться к материалу выбранного эталона.":
        "The record must match the material of the selected standard.",
    "Сохраните полную карточку эталона.": "Save the complete standard record.",
    "Проверьте концентрации внутренних стандартов.": "Check the internal standard concentrations.",
    "Проверьте привязку спектра к эталонам.": "Check the standards assigned to the spectrum.",
    "Проверьте выбор ВС для измерения.": "Check the IS selected for the measurement.",
    "Для импорта нужно хотя бы одно измерение.": "Select at least one measurement to import.",

    # shell.py
    "Образец": "Sample",
    "Стандарт": "Standard",
    "Холостая проба": "Blank",
    "Без усреднения": "No averaging",
    "1 период": "1 period",
    "3 периода": "3 periods",
    "5 периодов": "5 periods",
    "10 периодов": "10 periods",
    "Интенсивность, CPS": "Intensity, CPS",
    "Отношение к ВС": "Ratio to IS",
    "Содержание, ppm": "Concentration, ppm",
    "Нет отношений. Проверьте выбор ВС и его чистый сигнал.":
        "No ratios available. Check the selected IS and its net signal.",
    "Для профилей ppm проверьте калибровку измерений.": "Check measurement calibration for profiles in ppm.",
    "Для холостой пробы доступны исходный сигнал и БПФ.": "Raw signal and FFT are available for blanks.",
    "Назначьте внутренний стандарт в «Калибровке» или в привязке эталонов.":
        "Assign an internal standard in Calibration or Standard assignments.",
    "В измерении нет канала ВС ": "The measurement lacks IS channel ",
    ". Проверьте привязку.": ". Check the assignment.",
    "Нет положительного чистого сигнала внутреннего стандарта.": "The internal standard has no positive net signal.",
    "Время, с": "Time, s",
    "Частота, Гц": "Frequency, Hz",
    "Амплитуда, CPS": "Amplitude, CPS",
    "Неизвестный вид графика.": "Unknown plot type.",
    "Расстояние, мкм": "Distance, µm",
    "Время от начала сигнала, с": "Time from signal start, s",
    "Нет данных. Проверьте калибровку.": "No data. Check calibration.",
    "Для коррекции дрейфа импортируйте измерения.": "Import measurements to correct drift.",
    "Для выбранной записи нет этого канала.": "The selected trace lacks this channel.",
    "Для холостых проб обработка не применяется.": "Processing is unavailable for blanks.",
    "Данные изменились. Обновите предпросмотр.": "Data have changed. Refresh the preview.",
    "Выберите тип измерения и роль.": "Select measurement type and role.",
    "Сначала снимите выбор эталона в калибровке.": "Deselect the standard in Calibration first.",
    "Выберите окно фона или сигнала.": "Select a background or signal window.",
    "Выберите образцы, стандарты или обе группы.": "Select samples, standards or both.",
    "Выберите области из списка.": "Select regions from the list.",
    "Выберите по одной области на исходную запись.": "Select one region per source trace.",
    "Такие границы уже есть в другой области записи.": "Another region in the trace already has these boundaries.",
    "Выберите область.": "Select a region.",

    # spectrum.py
    "Число значений сигнала и отсчётов времени различается.":
        "The number of signal readings differs from the number of timestamps.",
    "Для БПФ нужно хотя бы 16 отсчётов.": "An FFT requires at least 16 readings.",
    "Время содержит пропуски или бесконечные значения.": "Time values are missing or infinite.",
    "Время должно строго возрастать с конечным шагом.": "Time must increase strictly in finite steps.",
    "Частота лазера должна быть положительным числом в Гц.": "Laser frequency must be a positive number in Hz.",
    "Отклонение шага времени превышает 2 %. Выберите равномерный интервал.":
        "Sampling interval variation exceeds 2%. Select a uniformly sampled interval.",
    "Сигнал содержит пропуски или бесконечные значения.": "Signal readings are missing or infinite.",
    "Амплитуда вне диапазона чисел.": "Amplitude is outside the numeric range.",

    # stability.py
    "Выберите каналы.": "Select channels.",
    "Укажите положительную длительность в секундах.": "Enter a positive duration in seconds.",
    "У холостого измерения нет окна сигнала.": "A blank has no signal window.",
    "В измерении нет канала.": "The measurement lacks this channel.",
    "Среднее или медиана сигнала после вычитания фона ≤ 0.":
        "Mean or median signal after background subtraction ≤ 0.",
    "Нет каналов с положительным средним и медианой сигнала над фоном.":
        "No channel has both a positive mean and a positive median above background.",
    "Для этой длительности нет непрерывного окна из 7 или более отсчётов.":
        "No continuous window of 7 or more readings is available for this duration.",
    "Нет окна с положительным средним по всем каналам оценки.":
        "No window has a positive mean for every channel assessed.",
    "Длительность ": "Duration ",
    " с · ": " s · ",
    " отсч. · оценка ": " readings · score ",
    " % (меньше лучше).": " % (lower is better).",
    " В оценку не вошли ": " Excluded from the score — ",
    " Разрывов времени — ": " Time gaps — ",
    " Кандидатов на включения — ": " Possible inclusions — ",
    " В предложенном окне есть всплеск.": " The proposed window contains a spike.",
    " В профиле изменения сигнала могут отражать пространственные различия состава.":
        " Signal changes along a profile may reflect spatial differences in composition.",
    "Показатель": "Metric",
    "Отсчёты": "Readings",
    "Среднее, имп/с": "Mean, CPS",
    "Наклон, имп/с²": "Slope, CPS/s",
    "Тренд, %": "Trend, %",
    "Оценка, %": "Score, %",
    "Комментарий": "Comment",
    "Окно": "Window",
    "RSD + |тренд|": "RSD + |trend|",
    "Пропуск": "Gap",
    "Всплеск": "Spike",
    "Возможное включение": "Possible inclusion",

    # trends.py
    "Для линейного тренда нужны как минимум две пары времени и сигнала.":
        "A linear trend requires at least two time and signal pairs.",
    "Время и сигнал должны быть конечными числами.": "Time and signal values must be finite.",
    "Для линейного тренда нужны разные метки времени.": "A linear trend requires distinct timestamps.",

    # trend_metrics.py
    "RSD сигнала, %": "Signal RSD, %",
    "Чувствительность, CPS/ppm": "Sensitivity, CPS/ppm",
    "Нет записей по фильтру сигнала.": "No traces match the signal filter.",
    "Нужен назначенный внутренний стандарт с положительным сигналом. Выберите канал аналита.":
        "Assign an internal standard with a positive signal. Select an analyte channel.",
    "Для RSD нужен положительный чистый сигнал.": "RSD requires a positive net signal.",
    "Назначьте внешнему эталону концентрацию выбранного канала в калибровке.":
        "Set the concentration of the selected channel in the external standard under Calibration.",
    "точки": "spots",
    "профили": "profiles",
    "ВС · ": "IS · ",
    "Выберите показатель тренда.": "Select a trend metric.",

    # uncertainty.py
    "Изменились составы или привязки эталонов.": "Standard compositions or assignments have changed.",
    "Укажите u в ppm от 0 до 10¹⁵.": "Enter u between 0 and 10¹⁵ ppm.",
    "Модель фона принята фиксированной.": "The background model is held fixed.",
    "После фильтра.": "After filtering.",
    "Поправки фиксированы.": "Corrections are held fixed.",
    "Не задано u составов — ": "Missing composition uncertainties — ",
    " из 3.": " of 3.",
    "За пределами численного диапазона.": "Outside the numeric range.",
    "Нет измеримого разброса или заданного вклада.": "No measurable variability or specified contribution.",
    "u ≥ C, линейная оценка ненадёжна.": "u ≥ C, linear approximation unreliable.",
    "Возможна неоднородность профиля.": "The profile may be heterogeneous.",
    "Учтены семь вкладов.": "Seven contributions included.",
}
