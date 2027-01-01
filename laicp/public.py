"""LA-ICP-MS Public v1. Domain operations usable without Qt or Scientific Core."""
import json
from io import BytesIO
from statistics import fmean, stdev
from zipfile import ZipFile, ZIP_DEFLATED

from .analysis import Analysis
from .export import (csv_bytes, drawing, drift_table, fft_table, pairs_table, profiles_table,
                     results_table, status_table, workbook)
from .igor import parse_pxp
from .iolite import parse_tables, tables_xlsx
from .reader import parse_trace
from .series import make_series, suggest, validate, validate_iolite, validate_raw
from .spectrum import spectrum
from .trends import local_trends

API_VERSION = 1

__all__ = ["API_VERSION", "Analysis", "parse_trace", "parse_pxp", "parse_tables", "tables_xlsx",
           "make_series", "suggest",
           "spectrum", "calculate", "encode", "validate", "validate_raw"]


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def _iolite(payload, params):
    files = {}
    offset = 0
    for name, size in params.get("members", []):
        if (type(name) is not str or name in files or type(size) is not int
                or not 0 <= size <= len(payload) - offset):
            raise ValueError("Некорректные границы файлов Iolite.")
        files[name] = payload[offset:offset + size]
        offset += size
    traces = parse_pxp(params["filename"], payload[offset:])
    raw, settings = make_series(traces, params["kind"], params["laser"], params["speed"],
                                auto_mark=params.get("auto_mark", True))
    settings["name"] = params["title"].strip()[:160] or "Iolite"
    raw["iolite"] = parse_tables(files)
    validate_iolite(raw["iolite"])
    return encode(dict(raw=raw, settings=settings))


def measurement_result(a, i):
    if a.items[i].get("role") == "blank":
        from .blanks import inspect
        return {k: dict(n=n, mean=m, sd=sd, two_se=se, rsd=rsd)
                for k, n, m, sd, se, rsd in inspect(a, i)[1]}
    return a.results(i)


def calculate(payload: bytes, params: dict, *, analysis=None, report_stage=None) -> bytes:
    """One explicit, stateless protocol. Use application-owned input and output formats."""
    op = params["op"]
    if op in ("standards_read", "standard_copy", "standard_match"):
        from .standards import derive, match_channels, read_records
        if op == "standards_read":
            return encode(read_records(params["filename"], payload, params.get("kind", "")))
        if op == "standard_match":
            return encode(match_channels(json.loads(payload), params["channels"]))
        doc = json.loads(payload)
        return encode(derive(doc.get("base"), doc["edited"], params["name"]))
    if op == "read":
        return encode(parse_trace(params["filename"], payload))
    if op == "iolite":
        return _iolite(payload, params)
    if op == "iolite_xlsx":
        tables = json.loads(payload)
        if not tables:
            raise ValueError("В этом проекте нет готовых таблиц Iolite.")
        validate_iolite(tables)
        return tables_xlsx(tables)
    if op in ("suggest", "suggest_many", "inspect_intervals"):
        from .auto_intervals import NO_MARGINS, apply_margins, validate_margins
        from .auto_spikes import LEVELS, proposal
        level = params.get("spike_level", "normal")
        if level not in LEVELS:
            raise ValueError("Unknown spike sensitivity")
        if op == "inspect_intervals":
            return encode([proposal(tr, pair, level)["hits"] for tr, pair in json.loads(payload)])
        margins = validate_margins(params.get("margins", NO_MARGINS))

        def propose(trace, limit):
            intervals = suggest(trace, strict=True, limit_spot=limit)
            intervals = apply_margins(trace["time"], intervals, margins)
            return proposal(trace, intervals, level) if params.get("inspect_spikes") else intervals
        data = json.loads(payload)
        if op == "suggest":
            return encode(propose(data, params.get("limit_spot", False)))
        spots = set(params.get("limit_spots", ()))
        return encode([propose(trace, i in spots) for i, trace in enumerate(data)])
    if op == "local_background_preview":
        from .analysis import raw_stats
        return encode(raw_stats(json.loads(payload), params["item"]))
    a = analysis if analysis is not None else Analysis(json.loads(payload), params["settings"])
    if op in ("explain_result", "result_readings"):
        from . import result_explanation
        lang = params.get("language", "ru")
        return encode(result_explanation.explain(a, params["target"], lang) if op == "explain_result"
                      else result_explanation.readings(a, params["source"], params["offset"], lang))
    if op == "comparison_standard":
        from .comparison_standard import calculate as characterise
        return encode(characterise(a, params["selected"]))
    if op == "element_patterns":
        from .element_patterns import matrix
        return encode(matrix(a, params["ids"], params["mode"], params.get("denominator", ""), params.get("pair"),
                             params.get("statistics", False)))
    if op == "series_sheet":
        from .series_results import sheet
        return encode(sheet(a, params["view"], params.get("options", {})))
    if op == "background_comparison":
        from .inspection import background_comparison
        if a.items[params["index"]].get("unmarked"):
            return encode([])
        return encode(background_comparison(a, params["index"], params["channel"]))
    i = params["index"]
    c = params.get("channel")
    periods = params.get("periods", 0)
    if (op == "overlap" or (op == "analytics" and params["mode"] in ("longerich", "stability", "detection"))):
        if type(i) is int and 0 <= i < len(a.items) and a.items[i].get("unmarked"):
            raise ValueError("Укажите интервалы фона и сигнала.")
    if op == "overlap":
        from .overlap import calculate as compare_overlap
        return encode(compare_overlap(a, i, params["finding"], params["monitor"], params["factor"], params["source"]))
    if op == "plugin_input":
        from .sci_analysis import prepare
        return encode(prepare(a, i, params["method"], params["channels"]))
    if op == "origin_sheets":
        from .origin_data import sheets
        return encode(sheets(a, i, params["channels"], params["modes"], params["unit"], params["label"],
                             periods=periods, all_measurements=params.get("all_measurements", False)))
    if op == "plotbook":
        from .plotbook_export import FONT, project
        return project(a, params["header"], params["channels"], params["unit"], params["template"],
                       font=params.get("font", FONT), stage=report_stage)
    if op == "analytics":
        from .analytics import report
        return encode(report(a, i, params["mode"], params["options"]))

    if op == "results":
        return encode(measurement_result(a, i))
    if op == "series_results":
        return encode([measurement_result(a, j) for j in range(len(a.items))])
    if op == "trends":
        if params.get("all_backgrounds"):
            def fit(j, k):
                bg = local_trends(a, j, k)["bg"]
                if a.items[j].get("role") != "blank":
                    bg["local_level"] = a.local_stats(j)[k]["bg"]
                return bg
            indices = params.get("indices", range(len(a.items)))
            return encode([{} if a.items[j].get("unmarked") else {k: fit(j, k) for k in a.trace(j)["channels"]}
                           for j in indices])
        if a.items[i].get("unmarked"):
            return encode({})
        return encode({k: local_trends(a, i, k) for k in a.trace(i)["channels"]})
    if op == "drift":
        report = a.drift.report()
        if params.get("include_results"):
            report["results"] = [measurement_result(a, j) for j in range(len(a.items))]
        return encode(report)
    if op == "drift_detail":
        return encode(a.drift.detail(i, c))
    if op == "profile":
        return encode(a.profile(i, periods))
    if op == "full_signal":
        return encode(a.full_signal(i, periods, params.get("smooth", 0)))
    if op == "series_signals":
        return encode(a.series_signals(params["kind"], params.get("smooth", 0), periods, indices=params.get("indices")))
    if op == "validate_profiles":
        for j in params["targets"]:
            a.profile(j, periods)
        return encode(True)
    if op == "fft":
        return encode(a.fft(i, c))
    result_label = params.get("result_label")
    unit = params.get("unit", "ppm")
    options = dict(result_label=result_label, unit=unit)
    if op == "xlsx":
        return workbook(a, i, c, periods, **options)
    if op == "csv":
        return csv_bytes(results_table(a), **options)
    if op == "drift_csv":
        return csv_bytes(drift_table(a), **options)
    if op == "pairs_csv":
        return csv_bytes(pairs_table(a), **options)
    if op == "profile_csv":
        return csv_bytes(profiles_table(a, i, periods), **options)
    if op == "fft_csv":
        return csv_bytes(fft_table(a, i, c), **options)
    if op == "figure":
        return drawing(a, i, c, periods, params["figure"]).encode()
    if op == "article":
        out = BytesIO()
        with ZipFile(out, "w", ZIP_DEFLATED) as z:
            if result_label:
                from .reporting import analytical_methods
                z.writestr("Analytical_methods.txt", analytical_methods(a, result_label, unit).encode())
                details = (f"{key} — {value}" for key, value in status_table(a, result_label, unit))
                next(details)
                z.writestr("README.txt", ("Ablate · LA-ICP-MS\n\n" + "\n".join(details) +
                           "\n\nПараметры каждого измерения приведены в series.xlsx на листе «Параметры».\n"
                           "В project.acf концентрации хранятся в ppm.\n").encode())
            z.writestr("figure.svg", drawing(a, i, c, periods, params["figure"]).encode())
            z.writestr("series.xlsx", workbook(a, i, c, periods, **options))
            z.writestr("results.csv", csv_bytes(results_table(a), **options))
            if a.settings.get("drift") or "trend" in params["figure"]["panels"]:
                z.writestr("drift.csv", csv_bytes(drift_table(a), **options))
            if a.cal.get("references") or a.cal.get("internals"):
                z.writestr("pairs.csv", csv_bytes(pairs_table(a), **options))
            if a.items[i].get("role") != "blank" and not a.items[i].get("unmarked"):
                z.writestr("profile.csv", csv_bytes(profiles_table(a, i, periods), **options))
            if not a.fft(i, c)["error"]:
                z.writestr("fft.csv", csv_bytes(fft_table(a, i, c), **options))
        return out.getvalue()
    raise ValueError("Операция LA-ICP-MS не поддерживается.")
