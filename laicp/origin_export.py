"""Package sheets without touching an existing project. Project creation is a separate step."""
from io import BytesIO, StringIO
import csv
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import sleep
from zipfile import ZipFile, ZIP_DEFLATED

from .series import require
from .workload import Worker


# Serialize document creation, including the native Origin bridge on Windows.
exports = Worker("batch")
MODES = {
    "raw": ("Исходный сигнал, CPS", "Raw signal, CPS"),
    "net": ("Чистый сигнал, CPS", "Net signal, CPS"),
    "ratio": ("Отношение к ВС", "Ratio to IS"),
    "ppm": ("Концентрации в сигнале", "Concentrations"),
    "profile": ("Профиль по расстоянию", "Distance profile"),
    "series": ("Ряд всей серии, CPS", "Series, CPS"),
    "results": ("Результаты серии", "Series results"),
}


def enabled_modes(a, index, all_measurements):
    """Match origin_data._measurement without reading any signal arrays."""
    enabled = {"raw", "series", "results"}
    for i in range(len(a.items)) if all_measurements else (index,):
        item = a.items[i]
        if item.get("unmarked") or item.get("role") == "blank":
            continue
        enabled.add("net")
        if item["kind"] == "profile" and item.get("speed"):
            enabled.add("profile")
        if a.internals:
            enabled.add("ratio")
            if a.references and i not in a.references and item.get("role", "sample") == "sample":
                enabled.add("ppm")
        if len(enabled) == len(MODES):
            break
    return enabled


def prepare(a, index, options, kind, formats, rows=None, render=None):
    if rows is not None:
        from .origin_data import table_sheet
        sheets = [table_sheet(rows, options["label"])]
    else:
        data, _ = a.batch("origin_sheets", index, None, 0, **options)
        sheets = json.loads(data)
    return package(sheets, kind, formats, render)


def available():
    """Look up installed formats without starting Origin or loading COM."""
    result = {"ascii"}
    if sys.platform == "win32":
        import winreg
        from .origin_bridge import legacy_available
        try:
            if winreg.QueryValue(winreg.HKEY_CLASSES_ROOT, r"Origin.Application\CLSID"):
                result.add("opju")
        except OSError:
            pass
        if legacy_available():
            result.update(("opj", "book"))
    return result


def _cell(value):
    if not isinstance(value, str):
        return value
    text = value.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


def ascii_table(sheet):
    stream = StringIO(newline="")
    writer = csv.writer(stream, delimiter="\t")
    columns = sheet["columns"]
    for field in ("name", "unit", "comment"):
        writer.writerow([_cell(c[field]) for c in columns])
    for row in zip(*(c["values"] for c in columns), strict=True):
        writer.writerow([_cell(value) for value in row])
    return stream.getvalue().encode("utf-8-sig")


def suffix(kind, formats):
    if kind == "ascii" or formats:
        return ".zip"
    return ".opj" if kind == "opj" else ".opju"


def project(sheets, kind):
    from .origin_bridge import build
    with TemporaryDirectory(prefix="AblateOrigin-") as root:
        path = Path(root) / ("Ablate" + suffix(kind, ()))
        build(path, sheets, workbook_only=kind == "book")
        data = path.read_bytes()
        release(path)
        return data


def release(path):
    # Origin may still be closing handles after the COM session exits.
    for attempt in range(60):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:
            if attempt == 59:
                raise
            sleep(.1)


def package(sheets, kind, formats=(), render=None, *, artwork=None):
    """Emit the requested format only. Never rename an OPJU to OPJ on failure."""
    require(kind in ("opj", "opju", "book", "ascii") and sheets, "Выберите формат Origin и хотя бы один лист.")
    require(all(f in ("svg", "png", "pdf") for f in formats), "Неизвестный формат рисунка.")
    if not formats and kind != "ascii":
        return project(sheets, kind)
    out = BytesIO()
    with ZipFile(out, "w", ZIP_DEFLATED, compresslevel=5) as archive:
        if kind == "ascii":
            for sheet in sheets:
                archive.writestr("Data/" + sheet["name"] + ".txt", ascii_table(sheet))
            archive.writestr("README.txt", (
                "Origin / Import Multiple ASCII\r\nUTF-8, tab separator, decimal point. "
                "Header rows 1 Long Name, 2 Units, 3 Comments. Data start on row 4. "
                "Empty fields are missing values. For time and distance, designate the first column X "
                "and the channels Y.\r\n\r\n"
                "В Origin выберите импорт ASCII. Кодировка UTF-8, разделитель — табуляция, "
                "десятичный знак — точка. Первые три строки содержат названия, единицы и комментарии. "
                "Данные начинаются с четвёртой строки. Пустые ячейки соответствуют пропускам. "
                "Для сигналов и профилей первая колонка — X, остальные — Y.\r\n"
            ).encode("utf-8-sig"))
        else:
            archive.writestr("Ablate" + suffix(kind, ()), project(sheets, kind))
        if artwork is not None:
            archive.writestr("Figures/Ablate.svg", artwork)
            if kind == "ascii":
                roles = []
                for sheet in sheets:
                    roles.append(sheet["name"] + ".txt")
                    for j, column in enumerate(sheet["columns"], 1):
                        roles.append(f"{j}\t{column['axis'] or '—'}\t{column['name']}")
                archive.writestr("ColumnRoles.txt", "\n".join(roles).encode("utf-8-sig"))
        elif formats:
            from .origin_figures import figures
            count = 0
            for sheet in sheets:
                if not sheet["plot"] and sheet["name"] not in ("ResultsNet", "ResultsConc"):
                    continue
                for name, svg in figures([sheet]).items():
                    for fmt in dict.fromkeys(formats):
                        data = svg if fmt == "svg" else render(svg, fmt)
                        archive.writestr("Figures/" + Path(name).stem + "." + fmt, data)
                        count += 1
            require(count, "В выбранных листах нет данных для рисунков.")
    return out.getvalue()


def graph(snapshot, kind):
    """Native editable Origin project, or exact SVG and import-ready data in a ZIP."""
    require(kind in ("opju", "ascii"), "Выберите формат графика Origin.")
    return package(snapshot["sheets"], kind, artwork=snapshot["svg"] if kind == "ascii" else None)
