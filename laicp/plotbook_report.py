"""Report content from scientific results only, with no GUI or session dependencies."""
from collections import Counter, defaultdict
from functools import lru_cache

from . import calibration, limits, longerich, notation, reduction, review, units
from .drift import material
from .origin_data import _column, table_sheet
from .presentation import PALETTE
from .series import require
from .series_results import sheet, summary_indices


VERSION = "ablate.la-icp-ms/1"
TEMPLATE_VERSION = "1.4"
RESULTS = "01 · Результаты"
METHOD = "02 · Методика"
CONTROL = "03 · Контроль"
PROFILES = "04 · Профили"


@lru_cache(maxsize=2048)
def channel_label(key):
    """Only apply scientific notation to known analytical fields, never to sample IDs."""
    from .standard_import import formula_label
    label = notation.isotope(key)
    return label if label != key else formula_label(key)


def table(key, name, rows, folder, book, note="", unit="ppm"):
    data = table_sheet(units.iter_converted(rows, unit), note or name)
    for col in data["columns"]:
        if col["name"] in ("Канал", "ВС", "Требуемые аналиты", "Выбранные аналиты", "Без расчёта"):
            col["values"] = [", ".join(map(channel_label, v.split(", "))) if v else v for v in col["values"]]
    return dict(data, key=key, name=name, folder=folder, book=book)


def _plot(key, title, columns, folder, book, graphs):
    for col in columns:
        if col["axis"] in ("Y","ED"):
            channel = col["name"].removesuffix(" · 2u") if col["axis"]=="ED" else col["name"]
            col["channel"] = channel
            col["name"] = channel_label(channel) + col["name"][len(channel):]
    return dict(key=key, name=title, columns=columns, plot=True, folder=folder, book=book, graphs=graphs)


def _graph(section, title, left, right, ylabel, **options):
    return dict(section=section, title=title, range=(left, right), ylabel=ylabel, **options)


def _kinds(item):
    return "Профиль" if item["kind"] == "profile" else "Точка"


def _measurements(a):
    rows = [["№", "Измерение", "Запись №", "Тип", "Роль", "Статус", "ВС", "Фон от, s", "Фон до, s",
             "Сигнал от, s", "Сигнал до, s", "Лазер, Hz", "Скорость, µm/s", "Фон", "Фильтр Хампеля"]]
    for i, item in enumerate(a.items):
        time = a.trace(i)["time"]
        bounds = []
        for key in ("bg", "signal"):
            pair = item.get(key) if not item.get("unmarked") else None
            bounds.extend([time[pair[0]], time[pair[1]]] if pair else [None, None])
        status = "Нет разметки" if item.get("unmarked") else "Включено" if item.get("included", True) else "Исключено"
        role = "Стандарт" if i in a.references else "Образец" if review.sample(a,i) else "Холостая проба"
        rows.append([i+1, item["name"], item["trace"]+1, _kinds(item), role, status,
                     ", ".join(calibration.selected_internals(a, i)), *bounds, item.get("laser"), item.get("speed"),
                     item.get("background"), "Да" if item.get("despike") else "Нет"])
    return table("measurements", "Измерения", rows, METHOD, "Условия анализа")


def _results(a, samples, colors, unit, info):
    """Use one estimate per analyte, preserving pair identities in a separate audit trail."""
    errors = [["№", "Измерение", "Канал", "C, ppm", "Пар", "Статус", "u, ppm", "2u, ppm", "u, %", "Вклады"]]
    pairs = []
    values = {}
    for i in samples:
        data, _ = longerich.sheets(a, i, [])
        internal = calibration.selected_internals(a, i)
        for row in data["Концентрации"][1:]:
            c = row[0]
            if c in colors and c not in internal:
                errors.append([i+1, a.items[i]["name"], *row])
                values[i, c] = row[1], row[5]
        if info["template"] != "brief":
            if not pairs:
                pairs.append(["№", "Измерение", *data["Пары"][0]])
            pairs.extend([i+1, a.items[i]["name"], *r] for r in data["Пары"][1:] if r[0] in colors and r[0] not in internal)

    columns = [_column("№", "", "Номер измерения в Ablate", [i+1 for i in samples], "X"),
               _column("Образец", "", "", [a.items[i]["name"] for i in samples]),
               _column("Тип", "", "", [_kinds(a.items[i]) for i in samples])]
    graphs, stats = [], []
    for c, color in colors.items():
        results = [values.get((i, c), (None, None)) for i in samples]
        present = [v for v, _ in results if v is not None]
        if not present:
            continue
        j = len(columns)
        label = units.title(unit)
        y = [units.convert(v, unit) for v,_ in results]
        columns.append(dict(_column(c, label, "Расчётная концентрация", y, "Y"), color=color))
        error = [units.convert(e, unit) for _,e in results]
        if any(e is not None for e in error):
            columns.append(_column(c+" · 2u", label, "Только учтённые вклады", error, "ED"))
        title = channel_label(c)
        symbol = title.lstrip("⁰¹²³⁴⁵⁶⁷⁸⁹")
        graph = _graph("Концентрации образцов", title, j, j, label)
        if symbol != title and symbol.isalpha():
            graph.update(ylabel=f"C{symbol}, {label}", y_runs=[[1,1+len(symbol),-1,""]])
        graphs.append(graph)
        stats.append([c, len(present), units.convert(min(present), unit), units.convert(max(present), unit)])
    info["ranges"] = stats
    info["with_error"] = sum(e is not None for v,e in values.values() if v is not None)
    if graphs:
        if info["template"] != "brief":
            from .plotbook_bands import patterns
            yield from patterns(a, samples, values, unit, info)
            for g, (_, count, _, _) in zip(graphs.copy(), stats, strict=True):
                if count >= 5:
                    graphs.append(dict(g, section="Распределение по измерениям", kind="box",
                                       title=g["title"]+" · распределение", xlabel=""))
            ys = [c["values"] for c in columns if c.get("axis")=="Y"]
            if 2<=len(ys)<=10:
                complete = [r for r in zip(*ys,strict=True) if None not in r]
                if len(complete)>=5 and all(max(v)>min(v) for v in zip(*complete)):
                    info["correlation_n"] = len(complete)
                    graphs.append(_graph("Связи между элементами", f"Корреляции Пирсона · n = {len(complete)}",
                                         3, len(columns)-1, "", kind="correlation", xlabel=""))
        yield _plot("results", "Концентрации", columns, RESULTS, "Образцы", graphs)
    if len(errors)>1:
        yield table("uncertainty", "Неопределённости", errors, RESULTS, "Образцы", unit=unit)
    if len(pairs)>1:
        yield table("calibration_pairs", "Пары", pairs, METHOD, "Калибровка", unit=unit)


def _diagnostic(key, name, title, unit, records, colors, section="Контроль серии"):
    columns = [_column("№", "", "Номер измерения в Ablate", [i+1 for i,_ in records], "X")]
    for c, color in colors.items():
        values = [row.get(c) for _,row in records]
        if sum(v is not None for v in values) >= (2 if key.startswith("sensitivity") else 1):
            columns.append(dict(_column(c, unit, title, values, "Y"), color=color))
    if len(columns)>1:
        graphs = [_graph(section, title, j, min(j+3, len(columns)-1), unit, legend=True) for j in range(1,len(columns),4)]
        yield _plot(key, name, columns, CONTROL, "Стабильность серии", graphs)


def _diagnostics(a, colors, info):
    background, rsd, net, standards = [], [], [], defaultdict(list)
    for i, item in enumerate(a.items):
        if not item.get("included", True) or item.get("unmarked") or item.get("role")=="blank":
            continue
        rows = a.results(i)
        background.append((i, {c: (row.get("bg_observed") or {}).get("mean") for c,row in rows.items()}))
        rsd.append((i, {c: row.get("rsd") for c,row in rows.items()}))
        if i in a.references:
            standards[material(a,i), item["kind"]].append(i)
        elif review.sample(a,i) and not info["ranges"]:
            net.append((i, {c: row.get("net") for c,row in rows.items()}))
    if net:
        yield from _diagnostic("integrated", "Чистый сигнал", "Средний чистый сигнал", "CPS", net, colors,
                               section="Результаты без концентраций")
    if info["template"] == "brief":
        return
    yield from _diagnostic("background", "Фон", "Средний фон", "CPS", background, colors)
    yield from _diagnostic("rsd", "Разброс", "RSD внутри интервала сигнала", "%", rsd, colors)
    for n, ((name, kind), indices) in enumerate(standards.items(), 1):
        if len({a.items[i]["trace"] for i in indices}) < 2:
            continue
        points = []
        for i in indices:
            local, known = a.local_stats(i), a.references[i]
            response = {c: local[c]["net"]/known[c] for c in colors
                        if (known.get(c) or 0)>0 and calibration.valid_channel(local,c)
                        and local[c].get("net") is not None}
            points.append((i, response))
        yield from _diagnostic(f"sensitivity.{n}", f"Чувствительность {n}", f"{name} · {kind}",
                               "CPS/ppm", points, colors, "Чувствительность до коррекции")


def _profiles(a, samples, colors, unit, info):
    for i in samples:
        item = a.items[i]
        if item["kind"] != "profile" or not item.get("speed"):
            continue
        profile = a.profile(i, 0)
        columns = [_column("Расстояние", "µm", "От начала сигнала", profile["distance"], "X")]
        for c, color in colors.items():
            y = profile["ppm"].get(c, [])
            if c not in calibration.selected_internals(a,i) and any(v is not None for v in y):
                values = [units.convert(v, unit) for v in y]
                columns.append(dict(_column(c, units.title(unit), item["name"], values, "Y"), color=color))
        if len(columns)>1:
            name = f"№ {i+1} · {item['name']}"
            graphs = [_graph("Профили концентраций", name, j, min(j+3,len(columns)-1), units.title(unit),
                             kind="line", xlabel="Расстояние (µm)", legend=True) for j in range(1,len(columns),4)]
            info["profiles"] += 1
            yield _plot(f"profile.{i+1}", f"Профиль {i+1}", columns, PROFILES, "По расстоянию", graphs)
            from .plotbook_bands import profile_bands
            yield from profile_bands(i, item, columns)


def sources(a, channels, unit, info):
    samples = summary_indices(a, None)
    order = dict.fromkeys(c for t in a.raw["traces"] for c in t["channels"])
    colors = {c: PALETTE[j % len(PALETTE)] for j,c in enumerate(order) if c in channels}
    require(colors, "Выберите каналы для отчёта.")
    require(any(item.get("included",True) and not item.get("unmarked") for item in a.items),
            "Нет обработанных измерений. Задайте интервалы фона и сигнала в Ablate.")
    info.update(report_schema=VERSION, template_version=TEMPLATE_VERSION, sample_count=len(samples),
                sample_names=[[i+1,a.items[i]["name"]] for i in samples],
                reference_count=len(a.references), profiles=0, method=reduction.MODES[a.reduction],
                internals=a.internals, channels=list(colors), unit=units.title(unit),
                measurement_count=len(a.items), demo=bool(a.raw.get("demo")))
    yield from _results(a, samples, colors, unit, info)
    yield _measurements(a)
    if samples:
        selected = colors if len(colors) < len(order) else None
        coverage = review.coverage_table(a, channels=selected)
        if selected is not None:
            coverage[0][2:4] = ["Полнота по выбранным каналам", "Выбранные аналиты"]
        yield table("coverage", "Полнота расчёта", coverage, RESULTS, "Образцы")
    if info["template"]!="brief":
        summary = sheet(a,"summary")
        rows = [summary["rows"][0], *(r for r in summary["rows"][1:] if r[2] in colors and r[3])]
        if len(rows)>1:
            yield table("replicates", "Повторности", rows, RESULTS, "Образцы", summary["note"], unit)
        known = [["№", "Стандарт", "Материал", "Канал", "Задано, ppm"]]
        for j, assigned in a.references.items():
            known.extend([j+1, a.items[j]["name"], material(a,j), c, v] for c,v in assigned.items()
                         if c in colors or c in a.internals)
        if len(known)>1:
            yield table("reference_values", "Составы", known, METHOD, "Калибровка", unit=unit)
        internals = [["№", "Измерение", "ВС", "Задано, ppm"]]
        for i in samples:
            internals.extend([i+1, a.items[i]["name"], c, calibration.internal_value(a,i,c)]
                             for c in calibration.selected_internals(a,i))
        if len(internals)>1:
            yield table("internal_values", "Внутренние стандарты", internals, METHOD, "Калибровка", unit=unit)
    brief = info["template"] == "brief"
    rows = limits.table(a, unit, indices=set(samples), selected=colors, warnings_only=brief)
    if len(rows)>1:
        statuses = Counter(r[3] for r in rows[1:])
        info.update(below_lod=statuses["Ниже LOD"], below_loq=statuses["Ниже LOQ"],
                    between_lod_loq=statuses["От LOD до LOQ"],
                    below_reporting=sum(r[4]=="Ниже порога" for r in rows[1:]))
        if brief:
            # Retain the actual estimate, laboratory thresholds and source, omit CPS.
            rows = [[*r[:6], *r[7:10], r[-1]] for r in rows]
        yield table("limits", "Пределы", rows, CONTROL, "Пределы методики")
    yield from _diagnostics(a, colors, info)
    if info["template"] in ("profiles","geochemistry"):
        yield from _profiles(a, samples, colors, unit, info)
