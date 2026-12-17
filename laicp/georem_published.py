"""Read GeoReM Published Values pages without requesting URLs or running scripts."""
from collections import Counter, defaultdict
from html.parser import HTMLParser
import re

from .georem_preferred import preferred_entry
from .standards import validate_record


_ORIGIN = "GeoReM Published Values · "
_URL = "https://georem.earth/sample_query.asp"
_WRONG = "Ответ GeoReM относится к другому материалу."
_SKIP = "Пропущены неподдерживаемые формулы, отношения, пределы и неверные значения или единицы."
_NO_VALUES = "Нет положительных элементных концентраций с указанными единицами."
_NO_DATA = "Не удалось прочитать таблицу опубликованных значений GeoReM."
_LIMIT = "Слишком большая таблица GeoReM."
_NO_SUMMARY = "Сводное значение compiled не указано. Диапазоны не усреднялись."
_NO_DETAILS = "Подробные результаты отдельных анализов не загружены."
_CONFLICT = "В одном анализе расходятся повторные столбцы. Элемент пропущен."
_INCOMPLETE = "Пропущены строки с неверным числом ячеек."
_UNCERT = "Не удалось прочитать отдельные неопределённости."
_NO_ELEMENTS = "Пропущены анализы без подходящих элементных концентраций."


def published_key(record: dict) -> str:
    """Return the option value, not a reconstruction from a display name."""
    origin = record.get("origin", "")
    return origin[len(_ORIGIN):] if isinstance(origin, str) and origin.startswith(_ORIGIN) else ""


def _clean(text):
    return " ".join(text.split())


class _Page(HTMLParser):
    """GeoReM repeats closing td tags. Only an opened cell gets a column."""
    def __init__(self, data):
        super().__init__()
        if len(data) > 64 << 20:
            raise ValueError(_LIMIT)
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", "replace")
        if "\0" in text:
            raise ValueError(_NO_DATA)
        self.ids = {}
        self.citations = {}
        self.rows = []
        self.row = self.parts = None
        self.sample = self.uncertainty = ""
        # Some single_values.asp pages emit thousands of unmatched end tags per row.
        self.feed(re.sub(r"</td>(?:\s*</td>)+", "</td>", text, flags=re.I))
        self.close()

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "input" and (fields.get("name") or "").lower() == "chk_singlevalues":
            key = fields.get("value") or ""
            if key.strip():
                # Embedded spaces are significant in the form, but not in rendered cells.
                self.ids[key] = None
                self.sample = _clean(key)
        elif tag == "tr":
            if len(self.rows) >= 25000:
                raise ValueError(_LIMIT)
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.parts = []
            self.uncertainty = ""
        elif self.parts is not None:
            if tag == "br":
                self.parts.append(" ")
            elif tag == "a":
                # Only use a same-site citation actually present in the page.
                href = fields.get("href") or ""
                if match := re.fullmatch(r"papers_keywords\.asp\?citationid=([0-9]+)", href):
                    self.citations["GeoReM " + match[1]] = "https://georem.earth/" + href
            # GeoReM provides the uncertainty in a hover attribute, never execute it.
            if hover := fields.get("onmouseover"):
                value = re.search(r"""nodeValue\s*=\s*['"]\s*«»\s*([^'"]+)['"]""", hover)
                if value:
                    self.uncertainty = _clean(value[1])

    def handle_data(self, data):
        if self.parts is not None and not self.cdata_elem:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.parts is not None:
            self.row.append((_clean("".join(self.parts)), self.uncertainty))
            self.parts = None
        elif tag == "tr" and self.row is not None:
            self.rows.append((self.sample, self.row))
            self.row = self.parts = None
        elif tag == "table":
            self.sample = ""


def published_ids(data: bytes) -> list[str]:
    """Exact identifiers the site expects in the single-values form."""
    return list(_Page(data).ids)


def _compiled(text):
    # Never substitute a range endpoint, a measurement or its unit for compiled.
    match = re.search(r"\bcompiled\s*:\s*([^()]+?)\s*\)?$", text, re.I)
    if not match:
        match = re.fullmatch(r"(.+?)\s+compiled", text, re.I)
    return match[1].strip() if match else ""


def _analysis(name, matrix, source, requested, notes, entries, warnings, url=_URL):
    values, errors, info, excluded, conflicts = {}, {}, {}, set(), set()
    candidates = defaultdict(list)
    iron_forms = {label for label, *_ in entries if label in ("FeO", "Fe2O3", "FeO(t)", "Fe2O3(t)")}
    # GeoReM repeats columns. Remove exact duplicates before checking conflicts.
    for label, unit, value, uncertainty in dict.fromkeys(entries):
        if re.fullmatch(r"0(?:\.0+)? (?:no uncertainty information|RECOMMENDED|PROPOSED|INFORMATION)",
                        uncertainty, re.I):
            uncertainty = ""
        number, _, kind = uncertainty.partition(" ")
        notes.append("  ".join(filter(None, (label, value, unit, uncertainty))))
        # Use the same mass-fraction and uncertainty conversions as Preferred
        # Values, but never inherit a recommendation from that separate catalogue.
        entry = preferred_entry(dict(item=label, qualifier="", value=value, unit=unit,
                                     uncertainty=number, uncertainty_type=kind, georem_id="", comment=""), source)
        if isinstance(entry, str):
            excluded.add(label)
            continue
        candidates[entry[0]].append(entry)
        if number and entry[3] is None:
            warnings[_UNCERT] += 1
    for key, entries_for_key in candidates.items():
        rank = max(entry[1] for entry in entries_for_key)
        best = [e for e in entries_for_key if e[1] == rank]
        # Never combine oxidation states, even if the two oxide-derived Fe
        # amounts happen to agree. A direct elemental measurement wins.
        if (key == "Fe" and not rank[0] and len(iron_forms) > 1) or any(e != best[0] for e in best[1:]):
            warnings[_CONFLICT] += 1
            conflicts.add(key)
            continue
        _, _, values[key], error, detail = best[0]
        info[key] = dict(detail, status="Published")
        if error is not None:
            errors[key] = error
    if excluded:
        warnings[_SKIP] += len(excluded)
    if not values:
        return None
    if any("CIAAW" in item["source"] for item in info.values()):
        notes.insert(0, "CIAAW 2024 · Оксиды пересчитаны в элементные ppm без нормирования. "
                        "Для абсолютных неопределённостей применён тот же множитель. "
                        "Прямые содержания элементов имеют приоритет.")
    if excluded or conflicts:
        notes.append("Omitted · " + ", ".join(sorted(excluded | conflicts)))
    return validate_record(dict(name=name, matrix=matrix, source=source, origin=_ORIGIN + requested,
                                url=url, notes="\n".join(notes), values=values, uncertainty=errors,
                                value_info=info, excluded=len(excluded | conflicts)))


def _overview(page, requested, warnings):
    result, samples, matrices, missing = [], {}, {}, {}
    for sample, row in page.rows:
        if not sample or not row:
            continue
        label = row[0][0]
        if sample not in samples:
            # An option such as MASS-1 is identified as USGS MASS-1 on the
            # detail page. Compare the complete sample label, never a substring.
            key = _clean(requested).casefold()
            if not (sample.casefold() == key or sample.casefold().endswith(" " + key) or
                    len(row) == 1 and re.match(re.escape(key) + r"(?:\s*\(|\s*\[|$)", label.casefold())):
                warnings[_WRONG] = 1
                continue
            samples[sample] = []
        if len(row) == 1:
            if match := re.search(r"\(([^()]*)\)\s*\[", label):
                matrices[sample] = match[1]
        elif len(row) == 2:
            compiled = _compiled(row[1][0])
            if not compiled:
                warnings[_NO_SUMMARY] += 1
                missing.setdefault(sample, []).append(label)
                continue
            value, _, unit = compiled.partition(" ")
            samples[sample].append((label, unit, value, ""))
    for sample, entries in samples.items():
        skipped = missing.get(sample, [])
        notes = ["No compiled value · " + ", ".join(skipped)] if skipped else []
        card = _analysis(sample + " · compiled", matrices.get(sample, ""),
                         "GeoReM · Published Values · compiled", requested, notes, entries, warnings)
        if card:
            card["excluded"] += len(skipped)
            result.append(card)
    return result, samples


_FIELDS = {"sample", "alias", "material", "type", "location", "comment", "last name", "first name",
           "year", "georem-id", "georoc-id", "institution", "analyses-comment", "origin", "method"}


def _individual(page, samples, requested, warnings):
    header = []
    ordinal = 0
    for _, row in page.rows:
        labels = [text.casefold() for text, _ in row]
        if "sample" in labels and "georem-id" in labels:
            header = [text for text, _ in row]
            continue
        if not header:
            continue
        if len(row) != len(header):
            warnings[_INCOMPLETE] += 1
            continue
        fields, entries = {}, []
        for heading, (value, error) in zip(header, row):
            if heading.casefold() in _FIELDS:
                fields[heading.casefold()] = value
            elif value:
                label, _, unit = heading.partition(" ")
                entries.append((label, unit, value.removesuffix("«»").strip(), error))
        sample = fields["sample"]
        if sample not in samples:
            warnings[_WRONG] = 1
            continue
        ordinal += 1
        ref = fields["georem-id"]
        author = " ".join(filter(None, (fields.get("last name"), fields.get("year"))))
        title = " · ".join(filter(None, (sample, author, ref, fields.get("method"))))
        name = f"{title[:145]} · #{ordinal}"
        matrix = " ".join(filter(None, (fields.get("material"), fields.get("type"))))
        notes = [f"{heading} · {value}" for heading, (value, _) in zip(header, row)
                 if value and heading.casefold() in _FIELDS]
        source = " · ".join(filter(None, ("GeoReM", "Published Values", author, ref, fields.get("origin"),
                                           fields.get("method"), f"#{ordinal}")))
        card = _analysis(name, matrix, source, requested, notes, entries, warnings, page.citations.get(ref, _URL))
        if card:
            yield card
        else:
            warnings[_NO_ELEMENTS] += 1
    if not header:
        warnings[_NO_DATA] = 1


def parse_published(summary: bytes, details: bytes | None, requested: str) -> tuple[list[dict], list[str]]:
    """Keep the compiled overview and each published analysis independent."""
    warnings = Counter()
    records, samples = _overview(_Page(summary), requested, warnings)
    if not samples and not warnings:
        warnings[_NO_DATA] = 1
    if samples and details:
        for record in _individual(_Page(details), samples, requested, warnings):
            if len(records) >= 5000:
                raise ValueError(_LIMIT)
            records.append(record)
    elif samples:
        warnings[_NO_DETAILS] = 1
    if not records:
        warnings[_NO_VALUES] = 1
    return records, [f"{msg} · {n}" if n > 1 else msg for msg, n in warnings.items()]
