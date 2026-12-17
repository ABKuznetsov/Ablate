"""Shared projection of the SDK drift report for interactive and publication plots."""

from .notation import isotope

TITLES = {"net": "Чистый сигнал, CPS", "ratio": "Отношение к ВС",
          "rsd": "RSD сигнала, %", "sensitivity": "Чувствительность, CPS/ppm"}
ENGLISH = {"net": "Net intensity (cps)", "ratio": "Analyte / internal standard",
           "rsd": "Signal RSD (%)", "sensitivity": "Sensitivity (cps/ppm)"}
FIELDS = {key: (key+"_before", key) for key in TITLES}
EMPTY = {"net": "Нет записей по фильтру сигнала.",
         "ratio": "Нужен назначенный внутренний стандарт с положительным сигналом. Выберите канал аналита.",
         "rsd": "Для RSD нужен положительный чистый сигнал.",
         "sensitivity": "Назначьте внешнему эталону концентрацию выбранного канала в калибровке."}


def _key(row, metric):
    if metric == "ratio":
        return row.get("internal") or ""
    if metric == "sensitivity":
        # A trace label is safer than silently pooling unidentified materials.
        material = row.get("material") or row["name"]
        return row["kind"] + "|" + material
    return ""


def choices(rows, metric):
    groups = {}
    for row in rows:
        key = _key(row, metric)
        if key and any(row.get(k) is not None for k in FIELDS[metric]):
            if metric == "sensitivity":
                suffix = "точки" if row["kind"] == "spot" else "профили"
                groups[key] = f"{key.split('|',1)[1]} · {suffix}"
            else:
                groups[key] = "ВС · " + isotope(key)
    return groups


def select(rows, metric, group=""):
    if metric not in FIELDS:
        raise ValueError("Выберите показатель тренда.")
    if metric in ("net", "rsd"):
        return rows
    if not group:
        group = next(iter(choices(rows, metric)), "")
    if not group:
        return []
    return [r for r in rows if _key(r, metric) == group
            and (metric != "sensitivity" or r["role"] == "reference")]
