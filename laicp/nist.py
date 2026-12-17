"""Strict, text-only reader for NIST's certified trace elements in glass."""

import re
from datetime import date


_ELEMENTS = {
    "Antimony": "Sb", "Arsenic": "As", "Barium": "Ba", "Cadmium": "Cd",
    "Chromium": "Cr", "Iron": "Fe", "Lead": "Pb", "Manganese": "Mn",
    "Nickel": "Ni", "Rubidium": "Rb", "Selenium": "Se", "Silver": "Ag",
    "Strontium": "Sr", "Thorium": "Th", "Uranium": "U",
}
_MONTHS = "January February March April May June July August September October November December".split()
_NUMBER = r"[0-9]{1,7}(?:\.[0-9]{1,12})?"
_ROW = re.compile(rf"([A-Z][a-z]+)(?: \(([A-Z][a-z]?)\))? ({_NUMBER}) *± *({_NUMBER})(?: |$)")
_TABLE = re.compile(r"\bTable 1[.:] Certified Mass Fraction Values for SRM ([0-9]+) "
                    r"Constituent Mass Fraction(?:\(a\))? \(mg/kg\) ")


def table_info(number, issue, values, paragraph=None):
    """NIST, Certified Value Assignment before Table 1, for two verified issues.

    Only the bundled records lack the extracted paragraph. For imported PDFs
    require both an exact issue and an explicit assignment in the source text.
    """
    details = {c: dict(status="Certified", revision=issue, unit="mg/kg") for c in values}
    if number == "610" and issue == "2012-04-06":
        # The remaining seven values retain their original uncertainty statement.
        group = ("Sb", "As", "Ba", "Cd", "Cr", "Mn", "Se", "Ag")
        lead = ("Certified Value Assignment: For antimony, arsenic, barium, cadmium, chromium, manganese, "
                "selenium, and silver, the certified value and uncertainty were determined during recertification.")
        k = 1.97
    elif number == "612" and issue == "2024-07-18":
        group = tuple(values)
        lead = "Certified values for 15 elements of SRM 612 are reported in Table 1"
        k = 1.96
    else:
        return details
    if paragraph is not None:
        body = paragraph.partition(lead)[2]
        marker = f"expansion factor k = {k}"
        if ("Their expanded uncertainties" not in body or body.count("expansion factor") != 1
                or not re.search(re.escape(marker) + r"(?:,| )", body)):
            return details
    for key in group:
        if key in details:
            details[key].update(uncertainty_type="U", k=k)
    return details


def parse_nist_text(text: str, origin: str) -> dict:
    """Return only Table 1, in elemental ppm. This verifies layout, not PDF authenticity."""
    if not isinstance(text, str) or not text or len(text) > 120_000 or not isinstance(origin, str):
        raise ValueError("Нужен текст сертификата NIST SRM 610 или 612.")
    # The PDF fonts encode ® and ± in the private-use area in different editions.
    text = text.replace("\uf8e8", "®").replace("\uf0b1", "±")
    flat = " ".join(text.split())
    ids = re.findall(r"\bStandard Reference Material(?: ?®)? ([0-9]+) Trace Elements in Glass\b", flat)
    if (len(ids) != 1 or ids[0] not in ("610", "612") or "NIST" not in flat
            or "certificate of analysis" not in flat.casefold()):
        raise ValueError("Поддерживаются сертификаты NIST SRM 610 и 612 для стекла.")
    number = ids[0]
    named = re.search(r"(?:^|[/\\])(?:NIST[ _-]*)?(?:SRM[ _-]*)?(610|612)\.pdf$", origin, re.I)
    if ((named and named[1] != number) or set(re.findall(r"\bSRM ([0-9]+\w*)", flat)) != {number}):
        raise ValueError("Номер SRM в сертификате не совпадает с номером документа.")
    dates = re.findall(r"(?:Certificate Issue Date|Date of Issue): ([0-9]{1,2}) ([A-Za-z]+) ([0-9]{4})\b", flat)
    try:
        (day, month, year), = dates
        issue = date(int(year), _MONTHS.index(month)+1, int(day)).isoformat()
    except ValueError as exc:
        raise ValueError("Не удалось определить дату выпуска сертификата NIST.") from exc

    header = _TABLE.search(flat)
    if (not header or header[1] != number or len(re.findall(r"\bTable 1[.:] ", flat)) != 1
            or f"Certified values for 15 elements of SRM {number} are reported in Table 1" not in flat[:header.start()]):
        raise ValueError("Не найдена однозначная таблица 1 с 15 сертифицированными значениями в мг/кг.")
    pos = header.end()
    values, uncertainty = {}, {}
    for _ in _ELEMENTS:
        row = _ROW.match(flat, pos)
        if not row or row[1] not in _ELEMENTS:
            raise ValueError("Не удалось прочитать все 15 строк таблицы 1 сертификата NIST.")
        key = _ELEMENTS[row[1]]
        if key in values or (row[2] is not None and row[2] != key):
            raise ValueError("В таблице 1 повторяется элемент или неверно указан его символ.")
        values[key], uncertainty[key] = float(row[3]), float(row[4])
        if not 0 < values[key] <= 1_000_000 or uncertainty[key] <= 0:
            raise ValueError(f"Недопустимое значение или неопределённость для {key}.")
        pos = row.end()
    if pos < len(flat) and not flat.startswith(("(a) ", f"SRM {number} Page ", "Table 2.",
                                              "Reference Value Assignment:", "Period of Validity:"), pos):
        raise ValueError("После 15 строк таблицы 1 обнаружены дополнительные данные.")

    # Count reported concentrations and isotope ratios outside Table 1. Do not
    # interpret them as certified data, including the values in Appendix B.
    excluded = len(re.findall(rf"(?m)^[A-Z][a-z]+ (?:\([A-Z][a-z]?\) )?{_NUMBER}"
                              rf"(?: *± *{_NUMBER})?[ \t\r]*$", text))
    excluded = max(0, excluded - len(values)) + len(re.findall(
        r"\b(?:87Sr/86 ?Sr \(normalized\)|235U/U[Tt]otal) [0-9]", flat))
    return dict(name=f"NIST SRM {number}", matrix="Стекло",
                source=f"NIST · Certificate of Analysis · {issue}",
                notes="Trace Elements in Glass. Таблица 1. Только сертифицированные значения "
                      "и их неопределённости в мг/кг (ppm).",
                url=f"https://tsapps.nist.gov/srmext/certificates/{number}.pdf", origin=origin,
                value_info=table_info(number, issue, values, flat[:header.start()]),
                values=values, uncertainty=uncertainty, excluded=excluded)
