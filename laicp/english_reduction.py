"""English labels for paired time reduction and its diagnostics."""

EN = {
    "Неизвестный способ расчёта отношения к ВС.": "Unknown method for calculating the IS ratio.",
    "В эталоне меньше двух общих отсчётов с чистым сигналом ВС > 0.":
        "The standard has fewer than two paired readings with a positive net IS signal.",
    "В пробе меньше двух общих отсчётов с чистым сигналом ВС > 0.":
        "The sample has fewer than two paired readings with a positive net IS signal.",
    "Отношение к ВС в эталоне должно быть конечным и положительным.":
        "The IS ratio in the standard must be finite and positive.",
    "Отношение к ВС в пробе должно быть конечным и положительным.":
        "The IS ratio in the sample must be finite and positive.",
    "Порог и повторяемость в ppm доступны только для отношения средних.":
        "The threshold and repeatability in ppm are only available for the ratio of means.",
    "Аналитическая оценка u доступна только для отношения средних.":
        "Analytical uncertainty propagation is only available for the ratio of means.",
    "Q пробы": "Sample Q",
    "Q эталона": "Standard Q",
    "N отношений пробы": "Sample ratio count",
    "N отношений эталона": "Standard ratio count",
    "Отношения чистых сигналов аналита и ВС рассчитываются по отсчётам. "
    "Нужно минимум два общих отсчёта с ВС > 0. Средние R приведены для справки.":
        "Net analyte to IS ratios are calculated per reading. At least two paired readings with IS > 0 "
        "are required. The mean rates R are shown for reference.",
    "C = C ВС пробы × (C эталона / C ВС эталона) × (Q пробы / Q эталона). "
    "Для нескольких пригодных пар Ablate берёт медиану C.":
        "C = sample IS C × (standard C / standard IS C) × (sample Q / standard Q). "
        "For multiple valid pairs, Ablate uses the median C.",
    "Для отношений по отсчётам S и аналитическая оценка u не рассчитываются.":
        "S and the analytical estimate of u are unavailable for per-reading ratios.",
    ". Отношения и число отсчётов показаны на листе «Сигналы».":
        ". See the Signals sheet for ratios and reading counts.",
}
