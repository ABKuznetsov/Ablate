"""Versioned PlotBook export shared by the two desktops and the CLI."""
from datetime import datetime, timezone
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import NamedTemporaryFile

from . import CORE_VERSION, components
from .origin_data import table_sheet
from .plotbook_file import write
from .typography import FONT, REPORT_FONTS


SCHEMA = "ablate.plotbook/1"
TEMPLATES = {
    "full": ("Подробный отчёт", "Detailed report"),
    "brief": ("Краткая сводка", "Summary"),
    "profiles": ("Подробный отчёт с профилями", "Detailed report with profiles"),
    "geochemistry": ("Геохимия · РЗЭ / CI", "Geochemistry · REE / CI"),
}
HELP = {
    "geochemistry": ("Подробный отчёт с профилями и нормированием элементов на хондрит CI по McDonough и Sun (1995). Выберите по одному каналу на элемент.",
                     "Detailed report with profiles and REE patterns normalised to CI chondrite after McDonough and Sun (1995). Select one channel per element."),
    "full": ("Результаты, полосы разброса, корреляции, калибровка и контроль качества. В блокноте можно записать наблюдения по образцам.",
             "Results, spread bands, correlations, calibration, quality control and a notebook for sample observations."),
    "brief": ("Результаты по образцам, неопределённости и сравнение измерений на одной или нескольких страницах.",
              "Sample results, uncertainties and comparison figures."),
    "profiles": ("К подробному отчёту добавятся профили концентраций по расстоянию и полосы ±SD по участкам. Для профилей нужна скорость сканирования.",
                 "Adds concentration profiles by distance and ±SD bands for scans with known speeds."),
}
OPEN = (("Открыть в PlotBook после сохранения", "Open in PlotBook after saving") if sys.platform == "darwin"
        else ("Открыть файл после сохранения", "Open the saved file"))
SAVED_ONLY = ("Файл сохранён. Откройте его вручную в PlotBook.", "File saved. Open it manually in PlotBook.")
_VERSION = re.compile(r"(.+)-v(\d{3,})", re.I)


def destination(path):
    """Choose a new edition within a filename family, even if intermediate copies were deleted."""
    path = Path(path)
    if path.suffix.lower() != ".pbf":
        raise ValueError("Для проекта PlotBook выберите расширение .pbf.")
    match = _VERSION.fullmatch(path.stem)
    base = match[1] if match else path.stem
    latest = 0
    for other in path.parent.iterdir():
        if other.suffix.lower() != ".pbf":
            continue
        version = _VERSION.fullmatch(other.stem)
        if other.stem.casefold() == base.casefold():
            latest = max(latest, 1)
        elif version and version[1].casefold() == base.casefold():
            latest = max(latest, int(version[2]))
    if not match and not latest:
        return path
    number = max(latest+1, int(match[2]) if match else 1)
    return path.with_name(f"{base}-v{number:03d}.pbf")


def suggestion(folder, stem):
    return destination(Path(folder) / f"{stem}-Report-v001.pbf")


def open_saved(path):
    """Only invoked after the explicit UI opt-in. The saved project survives launch failures."""
    path = Path(path).absolute()
    if path.suffix.lower() != ".pbf" or not path.is_file():
        return False
    try:
        if sys.platform == "win32":
            os.startfile(str(path))
        else:
            cmd = ["/usr/bin/open", "-b", "org.sci.plotbook"] if sys.platform == "darwin" else ["xdg-open"]
            subprocess.run([*cmd, str(path)], check=True, timeout=5, stderr=subprocess.DEVNULL)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def save(path, data):
    """An editor or a second exporter may have created the file while we were working."""
    path = Path(path)
    stream = NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temp, path)
        except FileExistsError:
            raise
        except OSError:
            # On drives without hard links, open exclusively. Never replace
            # an editor's file even if it appeared during this export.
            with path.open("xb") as target:
                target.write(data)
                target.flush()
                os.fsync(target.fileno())
    finally:
        temp.unlink(missing_ok=True)


def metadata(history, path, title, label):
    match = _VERSION.fullmatch(Path(path).stem)
    return dict(schema=SCHEMA, container="PBF1", edition=int(match[2]) if match else 1,
                application="Ablate", version=components.APP["version"], core=CORE_VERSION,
                revision=history.revision, settings_revision=history.selected_settings,
                project=title, status=label, created_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"))


def _overview(m, pages):
    versions = [("Параметр", "Значение"), ("Проект", m["project"]), ("Статус", m["status"]),
                ("Версия файла", m["edition"]), ("Время UTC", m["created_utc"]),
                ("Ревизия ACF", m["revision"]), ("Версия обработки", m["settings_revision"]),
                ("Ablate", m["version"]), ("Scientific Core", m["core"]),
                ("Схема", m["schema"]), ("Формат", m["container"]),
                ("SHA-256 данных", m["data_sha256"])]
    covers, notes = [], []
    if m.get("scope") == "report":
        from .plotbook_report import channel_label
        internals = ", ".join(map(channel_label, m["internals"]))
        versions.extend([("Отчёт", m["report_schema"]), ("Шаблон", m["template"]),
                         ("Версия шаблона", m["template_version"]), ("Шрифт", m["font"]),
                         ("SHA-256 настроек", m["settings_sha256"])])
        status = "Демонстрационные данные" if m["demo"] else m["status"]
        rows = [("LA-ICP-MS", m["project"]), ("Статус", status), ("Документ", TEMPLATES[m["template"]][0]),
                ("Измерений в проекте", m["measurement_count"]), ("Измерений образцов", m["sample_count"]),
                ("Измерений эталонов", m["reference_count"]), ("Нормализация", m["method"]),
                ("Внутренние стандарты", internals or "Не выбраны")]
        n = sum(r[1] for r in m["ranges"])
        if n:
            rows.extend([("Концентраций", n), ("С оценкой 2u", m["with_error"]),
                         ("Единицы", m["unit"]), ("Аналитов", len(m["ranges"]))])
        else:
            rows.append(("Концентрации", "Нет расчётных значений для выбранных каналов. Проверьте калибровку и ВС."))
        if m.get("below_lod") or m.get("below_reporting"):
            rows.extend([("Ниже LOD", m["below_lod"]), ("Ниже порога выдачи", m["below_reporting"]),
                         ("Пределы", "См. лист «Пределы». Численные оценки сохранены без замены на ноль.")])
        if m["template"] in ("profiles","geochemistry"):
            rows.append(("Профилей по расстоянию", m["profiles"]))
        if "ree_channels" in m:
            rows.append(("РЗЭ / CI", f'{len(m["ree_channels"])} из 14 · McDonough и Sun (1995)'))
            if m["ree_ambiguous"]:
                rows.append(("Несколько каналов, пропущено", ", ".join(m["ree_ambiguous"])))
            if not any(k.startswith("ree.") for k in m["tables"]):
                rows.append(("Спектр РЗЭ", "Нужны три элемента с тремя оценками в одной группе."))
        rows.extend((f"Рисунок {j}", page["title"]) for j,page in enumerate(pages,1))
        rows.extend([("Файл", f'v{m["edition"]:03d}'), ("Ревизия ACF", m["revision"])])
        covers.append(dict(table_sheet(rows,"LA-ICP-MS"), name="Отчёт", folder="Проект", book="Сводка"))
        text = [f'{m["project"]}  ·  LA-ICP-MS', status, "",
                f'Из {m["measurement_count"]} измерений в проекте в сводку включено '
                f'{m["sample_count"]} измерений образцов. Измерений эталонов — {m["reference_count"]}.',
                f'Нормализация — {m["method"].lower()}. ВС — {internals or "не выбраны"}.',
                "", "РЕЗУЛЬТАТЫ НА МОМЕНТ ЭКСПОРТА"]
        if n:
            text += [f'Диапазоны концентраций в {m["unit"]}. Заданные значения эталонов и ВС исключены.', ""]
            text.extend(f'{channel_label(c)}    {lo:.5g} – {hi:.5g}    n = {count}' for c,count,lo,hi in m["ranges"])
            text.extend(["", f'Для {m["with_error"]} из {n} значений приведена оценка 2u по учтённым вкладам.',
                         "Пустая ячейка означает отсутствие оценки. Для медианы нескольких пар общая u не рассчитана."])
        else:
            text.append("Нет расчётных концентраций. Проверьте привязки эталонов и содержание ВС в Ablate.")
        if "limits" in m["tables"]:
            text.extend(["", "КОНТРОЛЬ СЕРИИ",
                         "Условия выдачи результатов приведены на листе «Пределы». Численные оценки сохранены без цензурирования.",
                         "Порог 3 SD фона служит для диагностики. Лабораторные LOD и LOQ приведены только при наличии в методике.",
                         "Внутриинтервальный RSD характеризует разброс сигнала. Для оценки повторяемости см. лист «Повторности»."
                         if "replicates" in m["tables"] else "RSD характеризует разброс внутри интервала сигнала.",
                         "Сравнение с независимым контрольным материалом в этот отчёт не включено."])
            if m["below_lod"] or m["below_reporting"]:
                text.append(f'Ниже LOD — {m["below_lod"]}. Ниже порога выдачи — {m["below_reporting"]}.')
        if "pattern.mad" in m["tables"]:
            text.extend(["", "СРАВНЕНИЕ СОСТАВОВ",
                         "Точки и профили сгруппированы по типу измерения. Каждое измерение имеет одинаковый вес.",
                         "Цветная полоса вокруг медианы показывает ±MAD, медиану абсолютных отклонений от медианы.",
                         "На странице диапазонов заливка охватывает значения от минимума до максимума. Число наблюдений n указано для каждого канала."])
        if "ree_channels" in m:
            text.append("РЗЭ / CI по McDonough и Sun (1995), таблица 2. Показаны только измеренные элементы. Пропущенные элементы не восстанавливались.")
        if "correlation_n" in m:
            text.append(f'Матрица Пирсона построена по полным строкам, n = {m["correlation_n"]}. Точки и профили здесь объединены.')
        if any(k.startswith("profile_sd.") for k in m["tables"]):
            text.append("Для профилей показаны средние концентрации ± выборочное SD по неперекрывающимся участкам до 20 отсчётов. Это разброс вдоль линии.")
        text.extend(["", "РИСУНКИ", *(page["title"] for page in pages),
                     "", f'Версия файла {m["edition"]}  ·  Ревизия ACF {m["revision"]}  ·  Ablate {m["version"]}'])
        notes.append(dict(uid="ablate-report", title="Аналитический отчёт", folder="Проект", text="\n".join(text)))
        for key, uid in m["tables"].items():
            if key=="results":
                body = "\n\n".join(f"№ {i} · {name}\nНаблюдения\n" for i,name in m["sample_names"])
                notes.append(dict(uid="ablate-samples", title="Наблюдения по образцам", folder="01 · Результаты",
                                  source=uid, text=body))
            elif key.startswith("profile.") and key.count(".")==1:
                title = "Профиль "+key.split(".")[1]
                notes.append(dict(uid="ablate-"+key, title=title+" · заметки", folder="04 · Профили",
                                  source=uid, text=title+"\n\nНаправление сканирования\n\nГраницы зон, мкм\n\nНаблюдения\n"))
    covers.append(dict(table_sheet(versions, "Ablate"), name="Версии", folder="Проект", book="Сводка"))
    return covers, notes


def document(sheets, header):
    if header.get("schema") != SCHEMA:
        raise ValueError("Неизвестная версия схемы экспорта PlotBook.")
    return write(sheets, header, _overview)


def project(a, header, channels, unit, template, font=FONT):
    from . import plotbook_report
    from . import units
    if unit not in units.UNITS:
        raise ValueError("Выберите единицы концентрации.")
    if template not in TEMPLATES:
        raise ValueError("Неизвестный шаблон отчёта PlotBook.")
    if font not in REPORT_FONTS:
        raise ValueError("Неизвестный шрифт отчёта PlotBook.")
    settings = json.dumps(a.settings, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))
    info = dict(header, template=template, font=font, scope="report", settings_sha256=sha256(settings.encode()).hexdigest())
    return document(plotbook_report.sources(a, channels, unit, info), info)


def prepare(a, index, header, *, template="full", channels=None, unit="ppm", font=FONT):
    if channels is None:
        channels = list(dict.fromkeys(c for trace in a.raw["traces"] for c in trace["channels"]))
    return a.batch("plotbook", index, None, 0, header=header, template=template, font=font,
                   channels=list(channels), unit=unit)[0]


def task(a, history, path, index, options):
    """Capture the revision and its data before submitting work to the export queue."""
    options = dict(options)
    header = metadata(history, path, a.settings["name"], options.pop("label"))
    return partial(prepare, a.fork(a.settings), index, header, **options)
