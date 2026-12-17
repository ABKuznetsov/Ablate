"""Literature values for NIST glasses, independent of certificate snapshots.

Jochum et al. (2011), doi:10.1111/j.1751-908X.2011.00120.x, tables 8 and 9.
Numerical central values in µg/g except matrix oxides (mass %). Do not apply a
single uncertainty across test portions, or promote a literature value to a
certificate. H is the elemental measurement, not a conversion from water.
"""
from .glass_matrix import element_ppm
from .notation import formula
from .standards import validate_record


_SOURCE = "https://doi.org/10.1111/j.1751-908X.2011.00120.x"
_OXIDES = {"Al2O3", "CaO", "Na2O", "SiO2"}
_TABLES = {
    "610": {
        "RV": {
            "Ba": 452, "Be": 476, "Bi": 384, "Cd": 270, "Ce": 453, "Co": 410, "Cr": 408,
            "Cs": 366, "Cu": 441, "Dy": 437, "Er": 455, "Eu": 447, "Ga": 433, "Gd": 449,
            "Hf": 435, "Ho": 449, "In": 434, "K": 464, "La": 440, "Lu": 439, "Mg": 432,
            "Mn": 444, "Mo": 417, "Nb": 465, "Nd": 430, "Pr": 448, "Sb": 396, "Sc": 455,
            "Sm": 453, "Ta": 446, "Tb": 437, "Ti": 452, "Tl": 59.6, "Tm": 435, "V": 450,
            "Y": 462, "Yb": 450, "Zn": 460, "Zr": 448,
        },
        "IV": {
            "Ag": 251, "Al2O3": 1.95, "As": 325, "Au": 23.6, "B": 350, "Br": 93, "CaO": 11.4,
            "Cl": 274, "F": 304, "Ge": 447, "H": 15, "Li": 468, "Na2O": 13.4, "P": 413,
            "Pd": 1.21, "Pt": 3.12, "Re": 49.9, "Rh": 1.29, "S": 575, "Se": 138, "SiO2": 69.7,
            "Sn": 430, "Te": 302, "W": 444,
        },
        "CV": {
            "Fe": 458, "Ni": 458.7, "Pb": 426, "Rb": 425.7, "Sr": 515.5, "Th": 457.2, "U": 461.5,
        },
    },
    "612": {
        "RV": {
            "Ba": 39.3, "Be": 37.5, "Ce": 38.4, "Co": 35.5, "Cr": 36.4, "Cs": 42.7, "Cu": 37.8,
            "Dy": 35.5, "Er": 38, "Eu": 35.6, "Ga": 36.9, "Gd": 37.3, "Hf": 36.7, "Ho": 38.3,
            "In": 38.9, "La": 36, "Li": 40.2, "Lu": 37, "Mn": 38.7, "Mo": 37.4, "Nb": 38.9,
            "Nd": 35.5, "Pr": 37.9, "Sc": 39.9, "Sm": 37.7, "Ta": 37.6, "Tb": 37.6, "Ti": 44,
            "Tl": 14.9, "Tm": 36.8, "V": 38.8, "Y": 38.3, "Yb": 39.2, "Zn": 39.1, "Zr": 37.9,
        },
        "IV": {
            "Al2O3": 2.03, "As": 35.7, "Au": 4.77, "B": 34.3, "Bi": 30.2, "CaO": 11.9, "Cd": 28.1,
            "Cl": 142, "F": 80, "Ge": 36.1, "Ir": 0.0045, "K": 62.3, "Mg": 68, "Na2O": 13.7,
            "P": 46.6, "Pd": 1.05, "Pt": 2.51, "Re": 6.63, "Rh": 0.91, "S": 377, "Sb": 34.7,
            "Se": 16.3, "SiO2": 72.1, "Sn": 38.6, "W": 38,
        },
        "CV": {
            "Ag": 22, "Fe": 51, "Ni": 38.8, "Pb": 38.57, "Rb": 31.4, "Sr": 78.4, "Th": 37.79,
            "U": 37.38,
        },
    },
}


def records():
    for srm, groups in _TABLES.items():
        table = 8 if srm == "610" else 9
        source = f"Jochum et al. (2011) · Table {table}"
        info, values, oxides = {}, {}, []
        for category, data in groups.items():
            for key, amount in data.items():
                reference = f"{source} · {category}"
                if key in _OXIDES:
                    oxide = key
                    key, amount_ppm = element_ppm(oxide, amount)
                    raw = f"{formula(oxide)} {amount:g} %"
                    oxides.append(raw)
                    reference += " · " + raw
                    amount = amount_ppm
                values[key] = amount
                info[key] = dict(status="Informational" if category == "IV" else "Published",
                                 source=reference)
        notes = (f"Таблица {table}, средние значения. Литературная подборка для сравнения с сертификатом NIST. "
                 "Метки RV и CV сохранены по публикации 2011 года, IV — информационные значения. "
                 "Неопределённость зависит от массы навески и здесь не задана. "
                 "Пересчёт в элементные ppm по массовой доле элемента в оксиде. " + ", ".join(oxides) + ".")
        yield validate_record(dict(name=f"NIST SRM {srm} · Jochum 2011", matrix="Стекло",
                                   source=source, origin=f"GGR 35 (2011) · Table {table}", url=_SOURCE,
                                   notes=notes, values=dict(sorted(values.items())), value_info=info))
