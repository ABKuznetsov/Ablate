"""Independent USGS glass cards combining oxide-derived and reported elemental mass fractions."""
from . import notation
from .standards import reference_id, validate_record


_WEIGHTS_URL = "https://www.ciaaw.org/abridged-atomic-weights.htm"
# CIAAW, Abridged Standard Atomic Weights 2024. The coefficients are fixed
# for a reproducible conversion rather than read from an optional UI plugin.
_MASS = dict(O=15.999, Na=22.990, Mg=24.305, Al=26.982, Si=28.085, P=30.974,
             K=39.098, Ca=40.078, Ti=47.867, Mn=54.938, Fe=55.845)
_OXIDES = {
    "Na2O": ("Na", 2, 1), "MgO": ("Mg", 1, 1), "Al2O3": ("Al", 2, 3),
    "SiO2": ("Si", 1, 2), "P2O5": ("P", 2, 5), "K2O": ("K", 2, 1),
    "CaO": ("Ca", 1, 1), "TiO2": ("Ti", 1, 2), "MnO": ("Mn", 1, 1),
    "FeO": ("Fe", 1, 1), "Fe2O3": ("Fe", 2, 3),
}


def element_ppm(formula: str, wt_pct: float) -> tuple[str, float]:
    """Convert one explicit oxide in g/100 g to elemental mg/kg without normalization."""
    if type(wt_pct) not in (int, float) or not 0 <= wt_pct <= 100:
        raise ValueError("Нужна массовая доля оксида от 0 до 100 %.")
    key = notation.plain(formula) if isinstance(formula, str) else None
    if key not in _OXIDES or formula not in (key, notation.formula(key)):
        raise ValueError("Неизвестная формула оксида.")
    element, n, m = _OXIDES[key]
    mass = n * _MASS[element]
    return element, wt_pct * 10_000 * (mass / (mass + m * _MASS["O"]))


# Pin the six Table 2 cards, including their USGS reference sheet links. A
# user copy or a future revision must not silently acquire this provenance.
_BASE = {
    "BHVO-2g": "a9c50bdff555226b26e9b13d3666bb9f474e86ca2ed9f9d31828d6897d505d80",
    "BIR-1g": "df1953ce0ede9dfc0731b059c621464956c5b8c7c8a3a0cabe044a8bf9f2b90f",
    "BCR-2g": "644e027de94411e4afa15a79204879f582a1598a6baaae8fa721fcbfa5739414",
    "GSC-2g": "8561a3b867468c1dc092e7212971d0f5bc7801ba7ef0b57c70f6ff8e466397b3",
    "GSD-2g": "a7f521e526566f26183d3781bf84483711366cf9588f6bbdeff06b647340b5ac",
    "GSE-2g": "9596a7d8c3707da0bcad5fa19755e2f79f6bb09218abb0668cccaa0806689a27",
}

# USGS Information Sheets (2022), Table 1, p. 2 and notes on p. 3.
# Oxide as reported, mass fraction, SD of the mean (both g/100 g), n.
# Strings preserve the precision printed on the sheets. T denotes total Fe.
_TABLE_1 = {
    "BHVO-2g": (
        ("Al2O3", "13.6", "0.1", 15),
        ("CaO", "11.4", "0.1", 15),
        ("FeOT", "11.3", "0.1", 15),
        ("MgO", "7.13", "0.02", 15),
        ("MnO", "0.17", "0.03", 15),
        ("Na2O", "2.40", "0.05", 15),
        ("P2O5", "0.29", "0.02", 15),
        ("SiO2", "49.3", "0.1", 15),
        ("TiO2", "2.78", "0.02", 15),
    ),
    "BIR-1g": (
        ("Al2O3", "15.6", "0.1", 15),
        ("CaO", "13.4", "0.1", 15),
        ("FeOT", "10.5", "0.1", 15),
        ("MgO", "9.37", "0.02", 15),
        ("MnO", "0.18", "0.03", 15),
        ("Na2O", "1.89", "0.05", 15),
        ("P2O5", "0.028", "0.008", 15),
        ("SiO2", "47.3", "0.1", 15),
        ("TiO2", "0.98", "0.01", 15),
    ),
    "BCR-2g": (
        ("Al2O3", "13.8", "0.1", 15),
        ("CaO", "7.22", "0.05", 15),
        ("FeOT", "12.8", "0.1", 15),
        ("MgO", "3.59", "0.02", 15),
        ("MnO", "0.20", "0.04", 15),
        ("Na2O", "3.29", "0.06", 15),
        ("P2O5", "0.38", "0.01", 15),
        ("SiO2", "54.3", "0.1", 15),
        ("TiO2", "2.31", "0.02", 15),
    ),
    "GSC-2g": (
        ("Al2O3", "13.41", "0.40", 50),
        ("CaO", "6.51", "0.12", 46),
        ("Fe2O3T", "13.53", "0.38", 33),
        ("K2O", "2.53", "0.13", 50),
        ("MgO", "3.46", "0.20", 50),
        ("Na2O", "3.81", "0.19", 50),
        ("P2O5", "0.20", "0.06", 43),
        ("SiO2", "55.95", "0.87", 47),
        ("TiO2", "0.82", "0.07", 52),
    ),
    "GSD-2g": (
        ("Al2O3", "13.26", "0.54", 40),
        ("CaO", "6.42", "0.17", 36),
        ("Fe2O3T", "13.17", "3.23", 37),
        ("K2O", "2.62", "0.15", 39),
        ("MgO", "3.51", "0.18", 40),
        ("Na2O", "3.90", "0.25", 40),
        ("P2O5", "0.31", "0.09", 26),
        ("SiO2", "55.84", "0.95", 39),
        ("TiO2", "1.15", "0.08", 40),
    ),
    "GSE-2g": (
        ("Al2O3", "13.14", "0.70", 37),
        ("CaO", "6.94", "0.22", 35),
        ("Fe2O3T", "10.60", "0.55", 18),
        ("K2O", "2.65", "0.09", 37),
        ("MgO", "3.62", "0.21", 37),
        ("Na2O", "4.01", "0.24", 35),
        ("P2O5", "0.40", "0.12", 25),
        ("SiO2", "53.37", "1.71", 38),
        ("TiO2", "2.62", "0.22", 38),
    ),
}

_PROBE = {"GSC-2g": "G-Probe 22, Wilson (2019)", "GSD-2g": "G-Probe 20, Wilson (2018)",
          "GSE-2g": "G-Probe 21, Wilson (2019)"}
_SD = "Стандартное отклонение среднего"


def extend(record: dict) -> dict | None:
    """Return a separate, validated Table 1 + Table 2 card for a known USGS sheet."""
    name = record.get("name")
    if name not in _BASE or reference_id(record) != _BASE[name]:
        return None
    doc = validate_record(record)
    doc.update(name=name + " · основные и следовые элементы", based_on=name, base_id=_BASE[name],
               source="USGS · оценочные значения · таблицы 1 и 2 · 2022")
    study = _PROBE.get(name, "Jochum et al. (2005)")
    source = f"USGS · {name} · 2022 · {study}"
    info = doc["value_info"] = {}
    for symbol in doc["values"]:
        info[symbol] = dict(status="Informational", source=source + " · табл. 2", unit="mg/kg")
        if symbol in doc["uncertainty"]:
            info[symbol]["uncertainty_type"] = _SD

    notes = [
        f"{source}. Справочные оценки. USGS не установила метрологическую прослеживаемость состава.",
        "Таблица 2. Содержания элементов в мг/кг перенесены без изменения.",
        "Таблица 1. Массовая доля оксида ± стандартное отклонение среднего, г/100 г. "
        + ("n — число лабораторных оценок." if name in _PROBE else "n — число микрозондовых анализов."),
    ]
    for oxide, value, sd, count in _TABLE_1[name]:
        # Table 1 notes 3 (Jochum) and 4 (G-Probe) specify different Fe equivalents.
        formula = oxide.removesuffix("T")
        symbol, ppm = element_ppm(formula, float(value))
        if symbol in doc["values"]:
            raise ValueError(f"{name} · {symbol} встречается в обеих таблицах.")
        doc["values"][symbol] = ppm
        doc["uncertainty"][symbol] = element_ppm(formula, float(sd))[1]
        title = notation.formula(formula)
        if oxide.endswith("T"):
            title += " (суммарное Fe)"
        original = f"{title}  {value} ± {sd} г/100 г, n = {count}"
        notes.append(original)
        info[symbol] = dict(status="Informational", source=f"{source} · табл. 1 · {original} → {symbol}",
                            unit="ppm", uncertainty_type=_SD + " в пересчёте на элемент")
    notes.extend((
        "Для EₙOₘ массовая доля E в ppm равна доле оксида в г/100 г × 10 000 × "
        "n·Ar(E) / [n·Ar(E) + m·Ar(O)]. Сумму оксидов не нормировали.",
        "Отклонения переведены в ppm тем же коэффициентом без учёта неопределённости атомных масс.",
        "Сокращённые атомные массы CIAAW 2024 · " + _WEIGHTS_URL,
    ))
    doc["notes"] = "\n".join(notes)
    return validate_record(doc)
