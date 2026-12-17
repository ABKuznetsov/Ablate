"""Package sheets without touching an existing project. Project creation is a separate step."""
from io import BytesIO, StringIO
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from zipfile import ZipFile, ZIP_DEFLATED

from .series import require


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


def package(sheets, kind, formats=(), render=None):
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
        if formats:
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
