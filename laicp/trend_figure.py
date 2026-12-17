"""Time-aligned publication panels from the same drift report as the workbench."""

from .notation import isotope
from .trend_metrics import EMPTY, ENGLISH, FIELDS, TITLES, choices, select


def trend_rows(report, channel, kind, role, metric):
    if kind not in ("", "spot", "profile") or role not in ("sample", "reference", "all"):
        raise ValueError("Проверьте тип измерений и группу для тренда.")
    if not isinstance(metric, str) or metric not in FIELDS:
        raise ValueError("Выберите показатель нижней панели тренда.")
    if metric == "sensitivity":
        role = "reference"
    background = sorted(report["rows"].get(channel, []), key=lambda r: r["time"])
    rows = [r for r in background if r["role"] != "blank"
            and (not kind or r["kind"] == kind) and (role == "all" or r["role"] == role)]
    return background, rows


def trend_panels(a, channels, spec):
    modes = spec.get("panels", ["trend"])
    if len(channels) != 1 or spec.get("separate"):
        raise ValueError("Для тренда выберите один канал.")
    if len(modes) + modes.count("trend") > 3:
        raise ValueError("Тренд занимает две панели. К нему можно добавить одну обычную панель.")
    kind, role = spec.get("trend_kind", ""), spec.get("trend_role", "sample")
    metric, group = spec.get("trend_metric", "net"), spec.get("trend_group_name", "")
    report = a.trend_summary()
    channel = channels[0]
    background, rows = trend_rows(report, channel, kind, role, metric)
    options = choices(rows, metric)
    if not isinstance(group, str) or (group and group not in options):
        raise ValueError("Группа тренда недоступна для этих настроек. Выберите другую группу.")
    group = group or next(iter(options), "")
    rows = select(rows, metric, group)
    # As in DriftPlot, never mix reference and sample intensities on one Y axis.
    samples = [r for r in rows if r["role"] == "sample"]
    selected = samples or [r for r in rows if r["role"] == "reference"]
    fields = FIELDS[metric]
    if not any(r.get(k) is not None for r in selected for k in fields):
        raise ValueError(EMPTY[metric])

    en = spec.get("lang") == "en"
    if report["clock"]:
        xlabel = "Time since first reading (s)" if en else "Время от первого отсчёта серии (с)"
    else:
        xlabel = "Series time (s, artificial 1 s gaps)" if en else "Условное время серии (с)"
    # Both panels use the same domain. Each curve retains its own observed times,
    # including repetitions when multiple regions share one background window.
    common = dict(x=sorted({r[k] for r in background for k in ("bg_time", "time")}),
                  xlabel=xlabel, log=spec.get("log", False))

    def panel(title, group, labels, fields, is_background):
        first, second = labels
        x1 = "bg_time" if is_background else "time"
        ordered = sorted(group, key=lambda r: r[x1])
        return dict(common, ylabel=f"{channel} · {title}",
                    colors={first: "#416ba4", second: "#008577"},
                    series={first: [r.get(fields[0]) for r in ordered], second: [r.get(fields[1]) for r in group]},
                    traces={
                        first: dict(x=[r[x1] for r in ordered], symbol="circle",
                                    line="solid" if is_background else "dashed"),
                        second: dict(x=[r["time"] for r in group], symbol="square",
                                     line="none" if is_background else "solid"),
                    })

    # A blank is a whole acquisition. It is not a background window and must
    # never become a knot of the line connecting those windows.
    anchors = [r for r in background if r["role"] != "blank"]
    blanks = [r for r in background if r["role"] == "blank"]
    upper = panel("Series background (cps)" if en else "Фон серии (имп/с)", anchors,
                  ("Measured", "Applied") if en else ("Измеренный", "Применённый"),
                  ("bg_local", "bg"), True)
    if any(r.get("bg_model") is not None for r in anchors):
        key = "Model" if en else "Модель"
        ordered = sorted(anchors, key=lambda r: r["bg_time"])
        upper["series"][key] = [r.get("bg_model") for r in ordered]
        upper["traces"][key] = dict(x=[r["bg_time"] for r in ordered], symbol="none", line="dashed")
        upper["colors"][key] = "#70429c"
    if blanks:
        key = "Blanks" if en else "Холостые"
        upper["series"][key] = [r["bg_local"] for r in blanks]
        upper["traces"][key] = dict(x=[r["bg_time"] for r in blanks], symbol="square", line="none")
        upper["colors"][key] = "#ad426d"
    upper["segments"] = [dict(start=r["time"], end=r["time"], name=r["name"]) for r in background]
    upper["sparse_labels"] = True
    title = (ENGLISH if en else TITLES)[metric]
    if metric == "net":
        title = ("Net sample intensity (cps)" if en else "Чистый сигнал образцов (имп/с)") if samples else (
            "Net reference intensity (cps)" if en else "Чистый сигнал стандартов (имп/с)")
    elif metric == "ratio":
        title += " · " + group
    elif metric == "sensitivity":
        label = options[group]
        if en:
            label = (selected[0].get("material") or selected[0]["name"]) + (
                " · spots" if selected[0]["kind"] == "spot" else " · profiles")
        title += " · " + label
    lower = panel(title, selected,
                  ("Before correction", "After correction") if en else ("До коррекции", "После коррекции"),
                  fields, False)
    if metric == "sensitivity":
        # The rest of the caption can include a material ID that looks like a channel.
        lower["ylabel_display"] = f"{isotope(channel)} · {title}"
    for chart, included in ((upper, background), (lower, rows)):
        controls = [r["time"] for r in included if r["control"]]
        if controls:
            chart["guides"] = ("Control standard" if en else "Контрольный стандарт", controls)
    return [upper, lower]
