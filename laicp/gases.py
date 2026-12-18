"""Series acquisition metadata and local filters for candidate ion formulas."""
import re

FIELDS = {"plasma": ("Газ плазмы", "Plasma gas"), "carrier": ("Газ-носитель", "Carrier gas")}
_COMPONENTS = {"Ar": "Ar", "He": "He", "N2": "N", "H2": "H", "O2": "O", "Ne": "Ne", "Xe": "Xe"}
_CHOICES = {
    "plasma": ("Ar", "He", "N2", "Ar+N2", "Ar+He", "Ar+H2", "Ar+O2"),
    "carrier": ("He", "Ar", "He+Ar", "He+N2", "Ar+N2", "He+Ar+N2", "He+H2", "Ar+H2",
                "He+O2", "Ar+O2", "N2", "Ne", "Xe"),
}


def display(code):
    return code.replace("+", " + ").replace("2", "₂")


def choices(key, empty):
    return {"": empty, **{c: display(c) for c in _CHOICES[key]}}


def store(settings, gases):
    """Empty UI fields mean unknown. Avoid changing older documents on open."""
    if gases is None:
        return
    if not isinstance(gases, dict) or any(
            key not in FIELDS or (code != "" and code not in _CHOICES[key]) for key, code in gases.items()):
        raise ValueError("Проверьте газы серии.")
    values = {key: value for key, value in gases.items() if value}
    if values:
        settings["gases"] = values
    else:
        settings.pop("gases", None)


def validate(settings):
    if "gases" in settings:
        clean = {}
        store(clean, settings["gases"])
        if clean.get("gases") != settings["gases"] or not clean:
            raise ValueError("Проверьте газы серии.")


def filters(settings):
    """Match element symbols, not substrings like H in He or N in Ni."""
    result = {}
    for key in FIELDS:
        for component in settings.get("gases", {}).get(key, "").split("+"):
            if component:
                result[_COMPONENTS[component]] = display(component)
    return result


def matches(ion, element):
    return not element or element in re.findall(r"[A-Z][a-z]?", ion)
