"""Readable, snapshot-based calculations shared by the desktop adapters."""
from statistics import fmean, stdev

from . import blanks, calibration as cal, longerich, masks, reduction, units
from .analysis import active_stages, local_method
from .notation import isotope
from .series import DEFAULT_DESPIKE_THRESHOLD
from .uncertainty import Budget


def guide(lang):
    if lang == "ru":
        return """Методика расчёта LA-ICP-MS

1. Разметка и исключения
«Авто» ищет устойчивый подъём в нескольких каналах, отделяет переходы и подбирает до 16 с чистого фона до сигнала. Для точек можно ограничить сигнал при устойчивом росте одних каналов и спаде других. Проверьте границы по кривым. Расчёт использует исходные отсчёты, независимо от масштаба графика.

«Проверить выбросы в заданных границах» сохраняет интервалы. Кандидат — положительный пик длиной от 1 до 4 отсчётов, после которого сигнал возвращается к местному уровню. Порог зависит от разброса соседей и дискретности счёта. Множитель для оценки шума равен 8, 6 или 4,5 для режимов «Только явные», «Обычная» и «Повышенная». Это эвристика. Прежде чем исключить пик, проверьте, не связан ли он с включением или сменой состава. Маски убирают отсчёты из расчёта. Отдельный фильтр Хампеля заменяет одиночные выбросы медианой окна из семи отсчётов.

2. Фон и дрейф
Blank измеряет фон. Используется выбранный участок или вся запись. У новых бланков по умолчанию включено участие в тренде. В режиме локального фона каждая проба использует собственное окно. Для серии можно выбрать линейную интерполяцию между опорами, устойчивый тренд с отсевом выбросов или модель редкого счёта. Явная локальная настройка канала имеет приоритет над трендом серии.

После фильтрации Xᵢ — интенсивность в CPS, Bᵢ — фон в момент tᵢ. Чистый сигнал Sᵢ = g × [Xᵢ − Bᵢ − b × (tᵢ − t₀)]. При выравнивании точки b — наклон после вычитания фона, t₀ — начало окна сигнала. При коррекции чувствительности g — медиана откликов эталона, делённая на интерполированный отклик в момент измерения. По умолчанию b = 0 и g = 1. В расчёт входит среднее S по оставшимся отсчётам.

3. Нормирование и калибровка
A — аналит, I — внутренний стандарт (ВС), s — проба, r — внешний эталон или образец сравнения. Q = среднее(S_A) / среднее(S_I) по общим отсчётам. При выборе среднего или медианы отношений сначала вычисляется S_A / S_I для каждого общего отсчёта с S_I > 0.

K = C_I,s × C_A,r / (C_I,r × Q_r)
C_A,s = Q_s × K

В столбце «Среднее Aᵢ / Iᵢ» всегда показано среднее по общим отсчётам для первого выбранного ВС. В столбце Q показано отношение для этого же ВС по выбранной методике калибровки. При разных методах значения могут отличаться.

Для каждой пары эталона и ВС требуется известный состав и пригодное отношение. Лист «Концентрации» показывает каждую пару отдельной строкой. В выбранном измерении приведены отдельные оценки и их медиана. Заданные содержания ВС и эталона показаны отдельно. Пропуск не равен нулю. Значения хранятся в ppm. 1 ppm = 1 г/т = 1000 ppb = 0,0001 мас. %.

4. Разброс и неопределённость
SD = √[Σ(Sᵢ − S̄)² / (N − 1)]. RSD = 100 × SD / S̄ при S̄ > 0. 2SE = 2 × SD / √N при независимых отсчётах. Для Blank вместо S используется фоновая интенсивность. 2SE в CPS описывает разброс среднего и не включает неопределённость калибровки. Для пары u(C) = √Σuₖ² по доступным вкладам сигнала и фона пробы и эталона, а также трёх заданных концентраций. Ограничения указаны для каждой пары.

5. Показатель в итоговой таблице
На вкладке «Сигнал, CPS / сигнал ВС» каждый ВС занимает отдельную строку. В списках можно выбрать несколько эталонов или ВС для просмотра и экспорта. Выбор сохраняет привязки проекта. Для отношений 2SE = 2 × SD(Aᵢ/Iᵢ) / √N, а ориентировочный порог при фиксированном уровне ВС равен 3 × SD фона аналита / среднее(Iᵢ) по общим отсчётам с Iᵢ > 0.

«Погрешность» показывает 2SE для сигнала или 2u для концентрации по каждой паре отдельно. Общая 2u для медианы не рассчитывается. Прочерк означает, что оценка недоступна.

«Предел обнаружения» в CPS показывает 3 × SD исходного фона для отдельного отсчёта. В концентрациях приоритет имеет лабораторный LOD из методики. Если его нет, для одной подходящей пары при локальном среднем без фильтра и поправок используется оценка 3 × SD фона × K / среднее(S_I). Столбец «Источник LOD» показывает, откуда взят предел каждого канала. Оценка по 3 SD требует независимого подтверждения.

В «Результатах» выберите канал и нажмите «Как рассчитано», чтобы увидеть подстановку чисел."""
    return """LA-ICP-MS calculation method

1. Intervals and exclusions
Auto detects sustained rises across channels, trims transitions and finds up to 16 s of quiet background. For spots it can stop when some channels rise and others decline. Check the proposed intervals. Display zoom and averaging do not change the native readings used for integration.

Review spikes in existing intervals keeps the boundaries. A candidate is a positive excursion of 1–4 readings returning to the local level. The threshold accounts for local scatter and count spacing. Noise multipliers are 8 (Strong only), 6 (Normal) and 4.5 (High). This is a heuristic. Inspect inclusions and composition changes before excluding them. Masks remove readings from the calculation. The separate Hampel filter replaces isolated spikes with a seven-reading median.

2. Background and drift
Blank measures background over the selected interval or full record. New blanks contribute to the trend by default. Local mode uses the sample's own background. Series models use interpolation, robust fitting or sparse counts. A channel-specific local override takes precedence over the series trend.

Sᵢ = g × [Xᵢ − Bᵢ − b × (tᵢ − t₀)]. Xᵢ is the filtered intensity, Bᵢ the predicted background. Spot leveling uses slope b after background subtraction, with t₀ at the start of the signal. Sensitivity gain g is the median reference response divided by its interpolated response at the measurement. Defaults are b = 0 and g = 1. Average S over retained readings.

3. Calibration
A denotes analyte, I internal standard, s sample and r external reference or comparison sample. Q = mean(S_A) / mean(S_I) on common readings. Pointwise modes take the mean or median of S_A / S_I where S_I > 0.

K = C_I,s × C_A,r / (C_I,r × Q_r)
C_A,s = Q_s × K

Mean Aᵢ / Iᵢ always uses paired scans of the first selected internal standard. The Q column follows the calibration method for that standard.\n\nThe final result is the median of usable pair estimates. Assigned internal and reference concentrations are reported separately. Missing values are not zero. 1 ppm = 1 g/t = 1000 ppb = 0.0001 wt. %.

4. Precision and uncertainty
SD = √[Σ(Sᵢ − S̄)² / (N − 1)]. RSD = 100 × SD / S̄ for S̄ > 0. 2SE = 2 × SD / √N assumes independent readings. For blanks use background intensities. 2SE in CPS excludes calibration uncertainty. Pair u(C) = √Σuₖ² combines available sample and reference signal and background contributions and three assigned concentrations. Check limitations for each pair.

5. Series table metrics
Normalized signals have one row per internal standard. The reference and IS selections filter display and export only. For ratios, 2SE = 2 × SD(Aᵢ/Iᵢ) / √N. The conditional single-reading threshold at fixed IS is 3 × analyte background SD / mean(Iᵢ) on paired readings with Iᵢ > 0.

The concentration sheet shows one row per sample and calibration pair. Uncertainty shows signal 2SE or concentration 2u for each pair separately. No combined 2u is calculated for a median. A dash means no estimate is available.

Detection limit in CPS shows 3 × SD of the raw background for one reading. Concentrations use the laboratory LOD if set. Otherwise the estimate is 3 × background SD × K / mean(S_I) for one suitable pair with unfiltered local means and no corrections. See the LOD source column for each channel. Estimates based on 3 SD require independent confirmation.

Select a channel in Results and click How calculated to see the substituted values."""


def help_text(lang):
    from .notation import notation_guide
    return guide(lang) + "\n\n" + notation_guide(lang) + "\n\nLongerich, Jackson & Günther (1996) · " + longerich.DOI


def _num(v):
    return "—" if v is None else f"{v:.8g}"


def explain(a, index, channel, unit="ppm", lang="ru"):
    from .inspection_data import _diagnosis, _reference
    i, c = index, channel
    item, trace = a.items[i], a.trace(i)
    ru = lang == "ru"
    def t(r, e):
        return r if ru else e
    title = f"№{i+1}  {item['name']}  ·  {isotope(c)}"
    lines = [title, trace["source"]]
    from . import gases
    for key, labels in gases.FIELDS.items():
        if value := a.settings.get("gases", {}).get(key):
            lines.append(labels[lang == "en"] + "  " + gases.display(value))
    result = dict(title=title, lines=lines, result=None)
    add = lines.append
    if item.get("unmarked") or c not in trace["channels"]:
        add(_diagnosis(a, i, c, {})[1])
        return result
    times = trace["time"]
    def span(pair):
        return " – ".join(_num(times[j]) for j in pair) + t(" с", " s")
    if not item.get("included", True):
        add(t("Исключено из сводки", "Excluded from summary"))
    blank = item.get("role") == "blank"
    pair = blanks.bounds(item, trace) if blank else item["signal"]
    region = blanks.selection(item, trace) if blank else item
    ids = masks.valid_indices(region, c)
    add("")
    add(t("1   Фон", "1   Background") + "   " + span(pair if blank else item["bg"]))
    if not blank:
        add(t("Сигнал", "Signal") + "   " + span(pair))
    add(f"N = {pair[1]-pair[0]+1} − {pair[1]-pair[0]+1-len(ids)} = {len(ids)}")
    for m in region.get("masks", []):
        start, end = max(pair[0], m["start"]), min(pair[1], m["end"])
        if start <= end and (not m["channels"] or c in m["channels"]):
            add(t("Исключено", "Excluded") + "   " + span([start, end]) + "  " + m["note"])
    if blank:
        _, n, mean, sd, se, rsd = next(r for r in blanks.inspect(a, i)[1] if r[0] == c)
        add(t("Blank · фон без расчёта концентрации", "Blank · background only"))
        add(f"B = ΣXᵢ / {n} = {_num(mean)} CPS")
        add(t("Опора тренда", "Trend anchor") + "   " +
            (t("да", "yes") if item.get("blank_anchor") and item.get("included", True) else t("нет", "no")))
    else:
        row = a.results(i)[c]
        n, mean, sd, se, rsd = (row[k] for k in ("n", "net", "sd", "two_se", "rsd"))
        stages = active_stages(item, c)
        if item.get("despike") and "despike" not in stages:
            add(t("Фильтр Хампеля · порог ", "Hampel filter · threshold ") +
                _num(item.get("despike_threshold", DEFAULT_DESPIKE_THRESHOLD)))
        for key, stage in stages.items():
            add(t("Плагин", "Plugin") + "   " + key + " · " + str(stage.get("id", "")))
        add(t("Заменено в обоих интервалах", "Replaced in both intervals") + f"   {row['replaced']}")
        drift = a.settings.get("drift", {})
        mode = local_method(item, c) or drift.get("background", "local")
        if mode == "local":
            mode = item.get("background", "mean")
        if row["bg"] is None:
            mode = "off"
        elif "background" in stages:
            mode = "plugin"
        names = {"mean": t("среднее", "mean"), "median": t("медиана", "median"),
                 "linear": t("линейная регрессия", "linear fit"), "off": t("отключён", "off"),
                 "series": t("между окнами одного типа", "same-type interpolation"),
                 "robust": t("устойчивый тренд серии", "robust series model"),
                 "poisson": t("редкий счёт", "sparse counts"), "plugin": t("плагин", "plugin")}
        add(t("Модель фона", "Background model") + "   " + names[mode])
        if "local_slope" in row:
            add("B(t) = " + _num(row["local_origin"][1]) + " + (" + _num(row["local_slope"])
                + ") × (t − " + _num(row["local_origin"][0]) + ")")
        if row.get("status"):
            add(row["status"])
        add(f"X̄ = {_num(row['mean'])} CPS    B̄ = {_num(row['bg'])} CPS")
        slope, gain = row.get("level_slope", 0.), row.get("gain", 1.)
        delta = fmean(times[j]-times[pair[0]] for j in ids)
        if drift.get(item["kind"]):
            add(t("Эталон дрейфа", "Drift reference") + "   " + drift[item["kind"]])
        add(t("X̄ — среднее после фильтрации, B̄ — применённый фон. g — поправка чувствительности, b — наклон, Δt̄ — среднее время от начала сигнала.",
              "X̄ = filtered mean, B̄ = applied background, g = sensitivity correction, b = slope, Δt̄ = mean elapsed time in the signal interval."))
        add("S̄ = g × [X̄ − B̄ − b × Δt̄]")
        add(f"= {_num(gain)} × [{_num(row['mean'])} − {_num(row['bg'] or 0.)} − ({_num(slope)}) × {_num(delta)}] = {_num(mean)} CPS")
    add("")
    add(t("2   Разброс по оставшимся отсчётам", "2   Scatter of retained readings"))
    add(f"SD = √[Σ(xᵢ − x̄)² / ({n} − 1)] = {_num(sd)} CPS")
    add(f"2SE = 2 × {_num(sd)} / √{n} = {_num(se)} CPS")
    add(f"RSD = 100 × SD / x̄ = {_num(rsd)} %" if rsd is not None else "RSD   —")
    if blank:
        if sd:
            add(f"3 SD = {_num(3*sd)} CPS")
        return result
    if row["bg"] is not None:
        lo, hi = item["bg"]
        noise = stdev(trace["channels"][c][lo:hi+1])
        add(t("Порог по исходному фону", "Raw background threshold") + f"   3 SD = {_num(3*noise)} CPS"
            if noise else t("При SD фона = 0 порог не оценён.", "Threshold unavailable for zero background SD."))
    def val(value):
        return _num(units.convert(value, unit))
    u = units.title(unit) if ru else dict(wt="wt. %", gt="g/t").get(unit, unit)
    add("")
    ic = cal.primary(a, i)
    add(t("3   Среднее отношений по отсчётам", "3   Mean of scan ratios"))
    add(t("Внутренний стандарт", "Internal standard") + "   " + (isotope(ic) if ic else "—"))
    add("mean(Aᵢ / Iᵢ) = Σ(Aᵢ / Iᵢ) / N = " + _num(row["mean_ratio"]) + f"   ·   N = {row['mean_ratio_n']}")
    add(t("Только общие отсчёты с Iᵢ > 0. Нужно минимум два. Отношение безразмерно.",
          "Only paired readings with Iᵢ > 0. At least two are required. The ratio is dimensionless."))
    add("")
    add(t("4   Концентрация", "4   Concentration") + "   ·   " + u)
    result["result"] = units.convert(row["ppm"], unit)
    if i in a.references or c in cal.selected_internals(a, i):
        add(t("Заданное содержание", "Assigned concentration") + f"   {val(row['ppm'])} {u}")
    else:
        add("Longerich et al. (1996)   ·   " + longerich.DOI)
        add({"ratio_means": "Q = mean(S_A) / mean(S_I)", "mean_ratios": "Q = mean(S_A / S_I)",
             "median_ratios": "Q = median(S_A / S_I)"}[a.reduction])
        add(t("A — аналит, I — ВС, s — проба, r — эталон.", "A = analyte, I = internal standard, s = sample, r = reference."))
        from .detection import pair_threshold
        rule = a.settings.get("limits", {}).get(c, {})
        for p in longerich.estimates(a, i, c, Budget(a, i)):
            j, ic = p["j"], p["ic"]
            add("")
            label = t("Образец сравнения", "Comparison sample") if a.items[j].get("comparison") else t("Эталон", "Reference")
            add(label + "  " + _reference(a, j) + "   ·   " + isotope(ic))
            if "lod" in rule:
                add(f"LOD = {val(rule['lod'])} {u}   ·   {rule['source']}")
            elif p["factor"] is not None and row["bg"] is not None:
                limit, why = pair_threshold(a, i, c, j, ic, p["factor"], noise)
                if limit is not None:
                    add(t("Оценка", "Estimate") + f"   3 SD × K / mean(S_I) = {val(limit)} {u}")
                else:
                    add("LOD   —   " + why)
            if p["ppm"] is None:
                add(t("Пропуск", "Skipped") + "   " + p["status"])
                continue
            x, y, xr, yr, ci, ar, ir = p["terms"]
            for key, left, right, q, count in (("s", x, y, p["ratio"], p["ratio_count"]),
                                                ("r", xr, yr, p["ref_ratio"], p["ref_ratio_count"])):
                eq = f"{_num(left)} / {_num(right)} = " if a.reduction == reduction.DEFAULT else ""
                add(f"Q_{key} = {eq}{_num(q)}   ·   N = {count}")
            add("K = C_I,s × C_A,r / (C_I,r × Q_r)")
            add(f"= {val(ci)} × {val(ar)} / ({val(ir)} × {_num(p['ref_ratio'])}) = {val(p['factor'])} {u}")
            add(f"C_A,s = Q_s × K = {_num(p['ratio'])} × {val(p['factor'])} = {val(p['ppm'])} {u}")
            budget = p["budget"]
            if budget:
                add(f"u(C) = √Σuₖ² = {val(budget['u'])} {u}    2u = {val(budget['two_u'])} {u}   ·   " + budget["status"])
        if row["ppm"] is not None:
            add("")
            add(t("Медиана пригодных пар", "Median of usable pairs") + f"   {val(row['ppm'])} {u}")
    if row["ppm"] is None:
        add(_diagnosis(a, i, c, row)[1])
    return result
