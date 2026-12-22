"""Read and validate a local-time laser log independently of the frontend."""

from collections import Counter, defaultdict
from copy import deepcopy
import csv
from io import StringIO
from math import isfinite

from .analysis import Analysis
from .integration import _nearest
from .masks import validate_masks
from .series import positive, require, validate


FIELDS = ("name", "start_s", "end_s", "laser_hz", "speed_um_s")
LIMIT = 4 * 1024**2


def parse_log(payload):
    require(len(payload) <= LIMIT, "Журнал должен быть не больше 4 МиБ.")
    try:
        text = payload.decode("utf-8-sig")
        first = text.partition("\n")[0]
        delimiter = next((c for c in ("\t", ";", ",") if c in first), ",")
        reader = csv.reader(StringIO(text, newline=""), delimiter=delimiter, strict=True)
        keys = [x.strip().lower() for x in next(reader, [])]
        require(set(FIELDS[:3]) <= set(keys) <= set(FIELDS) and len(keys) == len(set(keys)),
                "Проверьте заголовок журнала. Обязательны name, start_s и end_s.")
        entries = []
        for values in reader:
            if not values:
                continue
            require(len(values) == len(keys), "Число столбцов в строке журнала не совпадает с заголовком.")
            entries.append(dict(zip(keys, (v.strip() for v in values))))
            require(len(entries) <= 5000, "Допускается до 5000 строк журнала.")
        require(entries, "Заполните журнал лазера.")
        return entries
    except (csv.Error, UnicodeError) as exc:
        raise ValueError("Нужен журнал CSV или TSV в кодировке UTF-8.") from exc


def _number(text):
    try:
        value = float(text.replace(",", "."))
        require(isfinite(value), "Нужно конечное число.")
        return value
    except ValueError as exc:
        raise ValueError("Проверьте числовые поля журнала.") from exc


def plan(a, entries):
    by_name = defaultdict(list)
    for i, item in enumerate(a.items):
        by_name[item["name"].strip().casefold()].append(i)
    names = Counter(r["name"].casefold() for r in entries)
    report, settings = [], deepcopy(a.settings)
    check_profiles = []
    for record in entries:
        name = record["name"].casefold()
        row_data = dict(record=record, index=None, old="", new="", error="")
        report.append(row_data)
        try:
            require(name and name in by_name, "Нет совпадения имени.")
            require(names[name] == len(by_name[name]) == 1, "Имя неоднозначно.")
            i = by_name[name][0]
            old = a.items[i]
            require(old.get("role") != "blank" and old.get("included", True), "Холостая или исключённая запись.")
            times = a.trace(i)["time"]
            row_data["old"] = " – ".join(f"{times[j]:.7g}" for j in old["signal"])
            start, end = (_number(record[key]) for key in FIELDS[1:3])
            require(times[0] <= start < end <= times[-1], "Проверьте порядок и пределы времени записи.")
            lo, hi = _nearest(times, start), _nearest(times, end)
            require(lo < hi, "В окне меньше двух отсчётов.")
            require(hi < old["bg"][0] or lo > old["bg"][1], "Пересечение с фоном.")
            item = dict(old, signal=[lo, hi])
            if record.get("laser_hz"):
                item["laser"] = _number(record["laser_hz"])
                require(positive(item["laser"]), "Частота должна быть положительной.")
            if record.get("speed_um_s"):
                require(old["kind"] == "profile", "Скорость применима только к профилям.")
                item["speed"] = _number(record["speed_um_s"])
                require(positive(item["speed"]), "Скорость должна быть положительной.")
            row_data["new"] = " – ".join(f"{times[j]:.7g}" for j in (lo, hi))
            require(item != old, "Без изменений.")
            if item["signal"] != old["signal"]:
                item["auto"] = True
            validate_masks(item, a.trace(i)["channels"])
            if item.get("periods"):
                check_profiles.append(row_data)
            settings["items"][i] = item
            row_data["index"] = i
        except ValueError as exc:
            row_data["error"] = str(exc)
    if check_profiles:
        trial = Analysis(a.raw, dict(settings, items=settings["items"].copy()))
        for row_data in check_profiles:
            i = row_data["index"]
            try:
                trial.profile(i, trial.items[i]["periods"])
            except ValueError as exc:
                settings["items"][i] = deepcopy(a.items[i])
                row_data.update(error=str(exc), index=None)
    validate(a.raw, settings)
    return report, settings
