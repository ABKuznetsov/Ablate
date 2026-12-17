# Linear background · SDK demo

Учебный пример расчёта фона по одному каналу. Программа строит прямую методом
наименьших квадратов по выбранному участку фона и продолжает её на всю запись.
Параметр `slope_fraction` задаёт долю наклона. При 0 модель равна среднему фону,
при 1 используется исходная прямая. Промежуточные значения уменьшают наклон
относительно точки со средним временем и средней интенсивностью фона.

В первом контрольном примере фон составляет 10 + 2t CPS. Вычитание даёт
0, 0, 0, 100, 100 CPS. Во втором примере средний фон составляет 10 CPS.
Оба набора синтетические. Выбросы и далёкая экстраполяция искажают результат.
Метод не учитывает статистику счёта и не прошёл лабораторную валидацию.

The demo fits a least-squares line on the inclusive background interval.
The slope fraction scales its slope around the mean background time. A zero
fraction gives the mean level. The output covers every input sample. The
fixtures are synthetic. Validate against independent data before scientific use.
