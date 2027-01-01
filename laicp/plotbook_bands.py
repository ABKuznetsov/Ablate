"""Descriptive envelopes for reported concentrations. Inputs to the REE table are in ppm."""
from collections import Counter
from statistics import fmean, median, stdev

from . import notation, units
from .origin_data import _column


# McDonough & Sun (1995), Table 2, "This study", ppb converted to ppm.
CI_SOURCE = "https://doi.org/10.1016/0009-2541(94)00140-4"
CI = dict(La=.237, Ce=.613, Pr=.0928, Nd=.457, Sm=.148, Eu=.0563, Gd=.199,
          Tb=.0361, Dy=.246, Ho=.0546, Er=.160, Tm=.0247, Yb=.161, Lu=.0246)
_GROUPS = {"spot": ("Точки", "#0072B2"), "profile": ("Профили", "#D55E00")}


def _element(c):
    label = notation.isotope(c)
    symbol = label.lstrip("⁰¹²³⁴⁵⁶⁷⁸⁹")
    return symbol if symbol in notation._ATOMIC_NUMBER else None


def _stats(values):
    center = median(values)
    return min(values), max(values), center, median(abs(x-center) for x in values), len(values)


def _spec(name, columns, key, graph):
    return dict(name=name, key=key, folder="01 · Результаты", book="Сравнение составов",
                plot=True, columns=columns, graphs=[graph])


def _category(labels):
    return [_column("Позиция", "", "", list(range(1, len(labels)+1)), "X"),
            _column("Элемент", "", "Измеренные каналы", labels)]


def patterns(a, samples, values, unit, info):
    """Treat every reported interval as one observation. Never silently sum isotope channels."""
    keys = [row[0] for row in info["ranges"]]
    by_element = Counter(map(_element, keys))
    groups = {kind: [i for i in samples if a.items[i]["kind"]==kind] for kind in _GROUPS}
    normalise = info["template"]=="geochemistry"
    if normalise:
        from .plotbook_report import table
        rows = [["Элемент", "Канал", "CI, ppm", "Источник"]]
        for symbol, ref in CI.items():
            selected = [c for c in keys if _element(c)==symbol]
            if len(selected)==1:
                rows.append([symbol, selected[0], ref, CI_SOURCE])
        if len(rows)>1:
            yield table("ci", "Хондрит CI", rows, "02 · Методика", "Нормирование РЗЭ")
        info["ree_channels"] = [r[1] for r in rows[1:]]
        info["ree_ambiguous"] = [el for el in CI if by_element[el]>1]
    for ree in ([False,True] if normalise else [False]):
        if ree:
            ordered = info["ree_channels"]
        else:
            ordered = sorted(keys, key=lambda c: notation._ATOMIC_NUMBER.get(_element(c), 999))
        ylabel = "Образец / CI" if ree else units.title(unit)
        prefix = "ree" if ree else "pattern"
        stats = {}
        for kind,indices in groups.items():
            for c in ordered:
                nums = [values[i,c][0] for i in indices if (i,c) in values and values[i,c][0] is not None]
                if len(nums)>=3:
                    factor = 1/CI[_element(c)] if ree else units.FACTORS[unit]
                    stats[kind,c] = _stats([v*factor for v in nums])
        def labels(channels):
            return [_element(c) if ree else notation.isotope(c) for c in channels]
        active = [k for k in groups if sum((k,c) in stats for c in ordered)>=3]
        common = [c for c in ordered if active and all((k,c) in stats for k in active)]
        if len(common)>=3:
            names = labels(common)
            cols = _category(names)
            for k in active:
                title, color = _GROUPS[k]
                center = [stats[k,c][2] for c in common]
                spread = [stats[k,c][3] for c in common]
                cols.append(dict(_column(title, ylabel, "Медиана", center, "Y"), color=color))
                cols.append(_column("MAD · "+title, ylabel, "Медианное абсолютное отклонение", spread, "ED"))
            title = f"РЗЭ / CI · {len(names)} из 14" if ree else "Состав по каналам"
            graph = dict(section="Сравнение составов", range=(2,len(cols)-1), title=title+" · медиана ± MAD",
                         kind="ribbon", categories=names, xlabel="Измеренные элементы" if ree else "Канал",
                         ylabel=ylabel, log=ree and all(stats[k,c][2]>stats[k,c][3] for c in common for k in active))
            yield _spec("РЗЭ · MAD" if ree else "Состав · MAD", cols, prefix+".mad", graph)
        for k in active:
            title, color = _GROUPS[k]
            selected = [c for c in ordered if (k,c) in stats]
            names = labels(selected)
            cols = _category(names)
            for j, field in enumerate(("Минимум", "Максимум", "Медиана", "MAD", "n")):
                col = _column(field, ylabel if j<4 else "", title,
                              [stats[k,c][j] for c in selected], "Y" if j<3 else "L")
                cols.append(dict(col, color=color))
            label = f"{title} · РЗЭ / CI · {len(names)} из 14" if ree else f"{title} · концентрации"
            graph = dict(section="Диапазоны и медианы", title=label+" · мин–макс", range=(2,4), kind="between",
                         categories=names, xlabel="Измеренные элементы" if ree else "Канал",
                         ylabel=ylabel, log=ree and all(stats[k,c][0]>0 for c in selected))
            yield _spec(label, cols, f"{prefix}.{k}", graph)


def profile_bands(i, item, source):
    """Mean and sample SD of calibrated readings in contiguous distance bins."""
    x = source[0]["values"]
    # Fixed 20-reading bins keep the same bounds for every channel, including gaps.
    if len(x)<40:
        return
    bins = [(j, min(len(x),j+20)) for j in range(0,len(x)-1,20)]
    cols = [_column("Расстояние", "µm", "Центр участка", [fmean(x[l:r]) for l,r in bins], "X")]
    counts = []
    # Similar magnitudes on the same panel keep small bands visible.
    for c in sorted(source[1:], key=lambda col: fmean(v for v in col["values"] if v is not None)):
        data = c["values"]
        means, deviations, ns = [], [], []
        for l,r in bins:
            valid = [v for v in data[l:r] if v is not None]
            ns.append(len(valid))
            means.append(fmean(valid) if len(valid)>1 else None)
            deviations.append(stdev(valid) if len(valid)>1 else None)
        if not any(a is not None and b is not None for a,b in zip(means,means[1:])):
            continue
        name,unit = c["name"],c["unit"]
        cols.append(dict(c, values=means, comment="Среднее концентраций по участку"))
        cols.append(_column(name+" · SD", unit, "Выборочное SD внутри участка", deviations, "ED"))
        counts.append(_column("n · "+name, "", "Число пригодных отсчётов", ns, "L"))
    if not counts:
        return
    graphs = [dict(section="Разброс вдоль профиля", title=f"№ {i+1} · {item['name']} · среднее ± SD",
                   kind="ribbon", range=(j,min(j+5,len(cols)-1)), xlabel="Расстояние (µm)",
                   ylabel=cols[j]["unit"]) for j in range(1,len(cols),6)]
    yield dict(name=f"Разброс {i+1}", key=f"profile_sd.{i+1}", folder="04 · Профили",
               book="Разброс по участкам", plot=True, columns=cols+counts, graphs=graphs)
