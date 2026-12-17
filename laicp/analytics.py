"""Diagnostic reports from the same immutable LA-ICP-MS analysis as the project."""
from .series import require


def report(a, index, mode, options):
    require(type(index) is int and 0 <= index < len(a.items), "Выберите измерение.")
    require(type(options) is dict, "Проверьте параметры расчёта.")
    meta = [["Параметр", "Значение"], ["Серия", a.settings["name"]]]
    signal = None
    if mode == "qa_overview":
        from .qa_overview import overview
        return overview(a, options.get("indices"), options.get("record"))
    if mode == "longerich":
        from .longerich import sheets as longerich_sheets
        sheets, note = longerich_sheets(a, index, meta)
    elif mode == "quality":
        from .quality import quality_report, quality_table, repeatability_table
        from .standards import reference_id
        q = quality_report(a, options.get("indices"), options.get("record"))
        record = q["record"]
        meta.extend([["Контроль", record["name"]], ["Источник", record["source"]],
                     ["Ссылка", record["url"]], ["ID карточки", reference_id(record)]])
        sheets = {"Повторяемость": list(repeatability_table(q)), "Отклонения": list(quality_table(q))}
        n = sum(r["bias"] is not None for r in q["rows"])
        note = f"Сопоставлено значений — {n}. Окон — {len(options['indices'])}. "
        note += " ".join(q["warnings"]) or "Проверьте, что материал не использовался при калибровке."
    elif mode == "detection":
        from .detection import detection_report, detection_table
        q = detection_report(a, index)
        sheets = {"Пороги и разброс": list(detection_table(q))}
        meta.extend([["Измерение", q["name"]], ["№", index+1],
                     ["Отсчётов фона", q["n_bg"]], ["Отсчётов сигнала", q["n_signal"]],
                     ["Внешний эталон", q["reference"]], ["ВС", q["internal"]]])
        meta.extend(["Метод", note] for note in q["notes"])
        meta.extend(["Источник", link] for link in q["sources"])
        if a.reduction != "ratio_means" and q["role"] != "blank":
            note = "Для поотсчётной нормализации общая неопределённость не рассчитана."
        elif q["role"] == "blank":
            note = "Для холостой пробы фон рассчитан по всей записи. Окно сигнала отсутствует."
        else:
            note = ("Оценка типа A учитывает разброс в окнах сигнала и фона. Вклад повторяемости в ppm "
                    "доступен для одного эталона и одного ВС без поправок.")
    elif mode == "stability":
        from .stability import stability, stability_table
        q = stability(a, index, options.get("channels"), options.get("duration"))
        signal = q["signal"]
        sheets = {"Устойчивость": list(stability_table(q))}
        meta.extend([["Измерение", a.items[index]["name"]], ["№", index+1],
                     ["Запрошено, с", options["duration"]], ["Каналы", ", ".join(options["channels"])],
                     ["Начало, с", q["start"]], ["Конец, с", q["end"]], ["Отсчётов", q["n"]],
                     ["Использованы", ", ".join(q["channels"])]])
        meta.extend([f"Пропущен {c}", why] for c,why in q["skipped"].items())
        note = q["summary"]
        if signal:
            note = f"Окно {q['start']:.4g}–{q['end']:.4g} с. " + note
        if q["events"]:
            sheets["Всплески"] = [["Начало, с", "Конец, с", "Каналы", "В предложенном окне"]] + [
                [e["start"], e["end"], ", ".join(e["channels"]), "Да" if e["overlap"] else "Нет"]
                for e in q["events"]]
    else:
        raise ValueError("Неизвестный вид анализа.")
    meta.append(["Итог", note])
    sheets["Условия"] = meta
    return dict(note=note, signal=signal, sheets=sheets)
