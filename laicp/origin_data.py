"""Data for Origin workbooks. Pure Python, native acquisition grids and explicit gaps."""
from math import isfinite
import re

from . import units
from .project_arrays import BlockError
from .series import require
from .series_results import display_rows, sheet
from .timeline import timeline


_NAMES = {"raw": "Raw", "net": "Net", "ratio": "Ratio", "ppm": "Concentration",
          "series": "Series", "profile": "Profile"}
_UNITS = {"CPS", "CPS/ppm", "%", "с", "s", "мкм", "µm", "Гц", "Hz", *units.UNITS.values()}


def _comment(*parts):
    return " · ".join(str(p) for p in parts if p)


def _column(name, unit, comment, values, axis=""):
    return dict(name=name, unit=unit, comment=_comment(comment, name, unit),
                axis=axis, values=values)


def table_sheet(rows, label, name="Results"):
    """Preserve text, numbers and empty cells on a results sheet. Rows are in display units."""
    require(isinstance(name, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9]{0,63}", name),
            "Для названия листа Origin используйте латинские буквы и цифры, начиная с буквы.")
    it = iter(rows)
    header = next(it, None)
    require(header, "На листе нет данных для экспорта.")
    columns = []
    for j, value in enumerate(header):
        title = str(value or f"Column{j+1}")
        field, sep, suffix = title.rpartition(", ")
        unit = suffix if sep and suffix in _UNITS else ""
        columns.append(_column(field if unit else title, unit, label, []))
    for row in it:
        require(len(row) == len(columns), "Проверьте число столбцов в таблице Origin.")
        for col, value in zip(columns, row, strict=True):
            require(value is None or type(value) in (str, int, bool)
                    or (type(value) is float and isfinite(value)), "Недопустимое значение в таблице Origin.")
            col["values"].append(int(value) if type(value) is bool else value)
    require(columns[0]["values"], "На листе нет данных для экспорта.")
    return dict(name=name, columns=columns, plot=False)


def element_plot(spec, keys, values, errors, deviations):
    """Column designations follow the actual order and units of the displayed figure."""
    from .element_patterns import labels, y_title

    caption = labels(keys, spec.isotopes, spec.style.x_format)
    unit = units.title(spec.unit) if spec.mode == "ppm" else "CPS" if spec.mode == "net" else ""
    x_label = spec.style.x_label or ("Mass number" if spec.style.x_format == "mass" else "Channel")
    y_label = spec.style.y_label or y_title(spec)
    columns = [_column("Position", "", x_label, list(range(1, len(keys)+1)), "X"),
               _column("X label", "", x_label, caption), _column("Channel", "", "", list(keys))]
    for j, (line, series) in enumerate(zip(spec.lines, values, strict=True)):
        if not any(v is not None for v in series):
            continue
        context = _comment(f"#{line.index+1}", line.color, spec.denominator, spec.title, y_label)
        name = line.name
        columns.append(_column(name, unit, context, series, "Y"))
        if spec.style.error_bars:
            error = "2u" if spec.mode == "ppm" else "2SE"
            columns.append(_column(f"{name} · {error}", unit, context, errors[j], "ED"))
        if spec.style.show_rsd:
            columns.append(_column(f"{name} · RSD", "%", context, deviations[j]))
    return dict(name="Elements", columns=columns, plot=True, log=spec.log, x_tick_labels=1,
                x_stride=spec.style.x_stride)


def chart_snapshot(chart, axes, lang):
    """Export the visible series and exact numeric coordinates of a standard graph."""
    from .display.web.svg import SvgRenderer

    columns = [_column(chart.xlabel, "", "", chart.x, "X")]
    for key, values in chart.series.items():
        if any(v is not None for v in values):
            columns.append(_column(chart.labels.get(key, key), chart.ylabel, chart.colors.get(key, ""), values, "Y"))
    require(len(columns) > 1, "Нет видимых рядов для Origin.")
    sheet = dict(name="VisibleGraph", columns=columns, plot=True, log=chart.log, x_step=axes.get("x_step"))
    plan = chart.plan(1160, 520, full=True)
    svg = SvgRenderer().render(plan, chart, axes=axes, lang=lang).encode("utf-8")
    return dict(sheets=[sheet], svg=svg)


def _results(a, channels, unit, context):
    # Reuse the same integrated results as the workbench, including assigned-value flags.
    result = []
    for view, name in (("net", "ResultsNet"), ("ppm", "ResultsConc")):
        report = sheet(a, view)
        rows = report["rows"]
        lookup = {h.rsplit(", ", 1)[0]: j for j, h in enumerate(rows[0][4:-1], 4)}
        indices = [lookup[c] for c in channels if c in lookup]
        if not any(row[j] is not None for row in rows[1:] for j in indices):
            continue
        width = len(rows[0])
        selected = ([*r[:4], *(r[j] for j in indices), *r[width:], r[width-1]]
                    for r in display_rows(report))
        result.append(table_sheet(units.iter_converted(selected, unit),
                                  _comment(context, report["note"]), name))
    require(result, "Нет результатов для выбранных каналов.")
    return result


def _curve(mode, title, x, data, channels, context, unit="CPS"):
    xunit = "µm" if mode == "profile" else "s"
    # The SDK encodes these columns immediately. Borrow native lists and
    # read-only ACF vectors until serialization instead of cloning each curve.
    columns = [_column(title, xunit, context, x, "X")]
    for c in channels:
        if c in data and any(v is not None for v in data[c]):
            columns.append(_column(c, unit, context, data[c], "Y"))
    if len(columns) == 1:
        messages = {
            "ratio": "Нет отношений к ВС. Проверьте выбор ВС и положительный сигнал.",
            "ppm": "Нет расчётных концентраций. Проверьте калибровку и содержание ВС в образцах.",
        }
        raise ValueError(messages.get(mode, "Нет данных для выбранных каналов."))
    return dict(name=_NAMES[mode], columns=columns, plot=True)


def _measurement(a, index, mode, channels, unit, context, periods, cache):
    item, trace = a.items[index], a.trace(index)
    record = _comment(context, f"№ {index+1}", item["name"],
                      "Без разметки" if item.get("unmarked") else
                      "Исключено из сводки" if not item.get("included", True) else "")
    require(any(c in trace["channels"] for c in channels), "Нет данных для выбранных каналов.")
    if mode == "raw":
        return _curve(mode, "Время", trace["time"], trace["channels"], channels,
                      _comment(record, "Исходный сигнал"))
    require(not item.get("unmarked"), "Укажите интервалы фона и сигнала.")
    require(item.get("role") != "blank", "Для холостой пробы выберите исходный сигнал.")
    if mode == "profile":
        require(item["kind"] == "profile", "Профиль по расстоянию доступен только для линий.")
        require(item.get("speed"), "Для профиля по расстоянию укажите скорость сканирования линии.")
        profile = a.profile(index, periods)
        note = _comment(record, "Чистый сигнал", f'{item["speed"]} µm/s',
                        f"Периодов лазера на точку · {periods}" if periods else "")
        return _curve(mode, "Расстояние от начала сигнала", profile["distance"],
                      profile["net"], channels, note)
    if mode == "ppm":
        require(index not in a.references and item.get("role", "sample") == "sample",
                "Кривые концентраций рассчитываются только для образцов.")
        require(a.references, "Нет внешнего эталона для расчёта концентраций.")
        # Never extrapolate the calibration through the gas blank or washout.
        start, end = item["signal"]
        native = a.profile(index, 0)
        values = {}
        for c in channels:
            if c in native["ppm"]:
                v = [None] * len(trace["time"])
                v[start:end+1] = [units.convert(x, unit) for x in native["ppm"][c]]
                values[c] = v
        return _curve(mode, "Время", trace["time"], values, channels,
                      _comment(record, "Концентрация в интервале сигнала"), units.title(unit))
    if "full" not in cache:
        cache["full"] = a.full_signal(index)
    full = cache["full"]
    title = "Чистый сигнал" if mode == "net" else f'Отношение к ВС {full["internal"]}'
    missing = [c for c in channels if c in full["gain_unavailable"]]
    note = "Поправка чувствительности недоступна · " + ", ".join(missing) if missing else ""
    return _curve(mode, "Время", full["time"], full[mode], channels,
                  _comment(record, title, note), "CPS" if mode == "net" else "1")


def sheets(a, index, channels, modes, unit, label, periods=0, all_measurements=False):
    """Export a selection without resampling. Only a distance profile may request laser bins."""
    require(type(index) is int and 0 <= index < len(a.items), "Выберите измерение.")
    require(isinstance(unit, str) and unit in units.UNITS, "Выберите единицы концентрации.")
    require(isinstance(channels, (list, tuple)) and channels and all(isinstance(c, str) for c in channels),
            "Выберите каналы для экспорта.")
    require(isinstance(modes, (list, tuple)) and modes
            and all(isinstance(m, str) and (m in _NAMES or m == "results") for m in modes),
            "Выберите таблицы для Origin.")
    require(type(all_measurements) is bool, "Выберите область экспорта.")
    channels = list(dict.fromkeys(channels))
    modes = list(dict.fromkeys(modes))
    context = _comment("Демонстрационные данные" if a.raw.get("demo") else "", label, a.settings["name"])
    result = []
    skipped = [["№", "Измерение", "Лист", "Причина"]]
    seen = set()
    indices = range(len(a.items)) if all_measurements else [index]
    for i in indices:
        item, cache = a.items[i], {}
        for mode in modes:
            shared = mode in ("results", "series")
            if shared and i != indices[0]:
                continue
            if mode == "raw":
                if item["trace"] in seen:
                    continue
                seen.add(item["trace"])
            try:
                if mode == "results":
                    tables = _results(a, channels, unit, context)
                    result.extend(tables)
                    if all_measurements and not any(s["name"] == "ResultsConc" for s in tables):
                        skipped.append([None, a.settings["name"], "ResultsConc",
                                        "Нет концентраций для выбранных каналов."])
                elif mode == "series":
                    joined = timeline(a, channels)
                    title = joined["xlabel"].removesuffix(", с")
                    series = _curve(mode, title, joined["x"], joined["series"], channels,
                                    _comment(context, "Исходная серия", title))
                    result.append(dict(series, segments=joined["segments"]))
                else:
                    curve = _measurement(a, i, mode, channels, unit, context, periods, cache)
                    if all_measurements:
                        curve["name"] += str(i+1)
                    result.append(curve)
            except BlockError:
                raise
            except ValueError as exc:
                # Preserve requested raw sheets when processing is unavailable
                # because the selected acquisition is not marked yet.
                if not all_measurements and not (item.get("unmarked") and mode not in ("raw", "series")):
                    raise
                number, name = (None, a.settings["name"]) if shared else (i+1, item["name"])
                skipped.append([number, name, _NAMES.get(mode, "Results"), str(exc)])
    if not result:
        raise ValueError(skipped[1][-1])
    if len(skipped) > 1:
        result.append(table_sheet(skipped, context, "Skipped"))
    return result
