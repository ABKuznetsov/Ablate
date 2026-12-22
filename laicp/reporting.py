"""Publication supplements for the current numerical revision. No external data or live plugins."""
from collections import Counter
import json

from . import calibration as cal
from .analysis import active_stages, local_method
from .drift import material
from .longerich import DOI
from .protocol import fingerprint
from .series import DEFAULT_COUNT_POOL, DEFAULT_DESPIKE_THRESHOLD, positive
from .units import FACTORS, title


_MODELS = {
    "local": "Вычитали постоянный уровень своего фонового окна.",
    "linear": "На окно сигнала продолжали линейную регрессию фонового окна по времени.",
    "series": "Фон интерполировали между окнами одного типа. Вне опор оставляли локальный уровень.",
    "robust": "Строили устойчивую модель по фоновым окнам серии.",
    "poisson": "Для совместимых каналов с редким счётом суммировали импульсы и делили на суммарную "
               "экспозицию. Для остальных использовали устойчивую модель серии.",
}
_KINDS = {"spot": "Точки", "profile": "Профили"}
_LOCAL_NAMES = {"mean": "локальное среднее канала", "median": "локальная медиана канала",
                "linear": "локальный линейный тренд канала"}
LOCAL_FIT_FIELDS = (("Наклон локального фона", "CPS/s"),
                    ("Фон в начале сигнала", "CPS"), ("Фон в конце сигнала", "CPS"))
_QC = ("Проект не хранит назначение независимой контрольной пробы и результат её проверки. "
       "Для оценки правильности приложите отдельный отчёт QA/QC.")


def local_channels(item):
    """Only explicit choices actually applied in this revision."""
    if item.get("unmarked") or item.get("role") == "blank":
        return {}
    return {c: method for c in sorted(item.get("local_background", {}))
            if (method := local_method(item, c))}


def local_choices(item):
    return ", ".join(f"{c}={method}" for c, method in local_channels(item).items())


def local_fit(row):
    """Predictions at the actual window boundaries, regardless of masks inside the window."""
    return (row["local_slope"], *row["local_limits"])


def local_rows(a, indices):
    for i in indices:
        methods = local_channels(a.items[i])
        if not methods:
            continue
        yield [f"Локальный фон · №{i+1}", ", ".join(f"{c}={method}" for c, method in methods.items())]
        for c, method in methods.items():
            if method == "linear":
                values = local_fit(a.local_stats(i)[c])
                yield [f"Локальный фон · №{i+1} · {c}",
                       ", ".join(f"{key} {value:.10g} {unit}"
                                 for (key, unit), value in zip(LOCAL_FIT_FIELDS, values, strict=True))]


def _range(values, unit):
    numbers = [x for x in values if x is not None]
    if not numbers:
        return "нет данных"
    lo, hi = min(numbers), max(numbers)
    span = f"{lo:.7g}" if lo == hi else f"{lo:.7g}–{hi:.7g}"
    return f"{span} {unit}" + (" (часть значений отсутствует)" if len(numbers) != len(values) else "")


def _names(values):
    names = list(dict.fromkeys(x.strip() for x in values if x and x.strip()))
    if not names:
        return "не указано"
    return ", ".join(names[:12]) + (" и другие" if len(names) > 12 else "")


def _method_rows(a, result_label, unit):
    ids = [i for i, s in enumerate(a.items) if s.get("included", True)]
    signals = [i for i in ids if a.items[i].get("role") != "blank"]
    samples = [i for i in signals if i not in a.references and a.items[i].get("role", "sample") == "sample"]
    traces = {a.items[i]["trace"]: a.trace(i) for i in ids}.values()
    yield "Статус", result_label
    if a.raw["demo"]:
        yield "Демонстрационные данные", "Синтетическая серия. Не использовать как экспериментальные результаты."
    yield "Серия", a.settings["name"]
    yield "Выборка", (f"Включено {len(ids)} из {len(a.items)} измерений по {len(traces)} исходным записям. "
                      f"Образцов {len(samples)}, холостых проб {len(ids)-len(signals)}.")
    pending = sum(bool(s.get("unmarked")) for s in a.items)
    if pending:
        yield "Без разметки", f"Измерений без полной пары интервалов — {pending}. Они исключены из расчётов."
    if not ids:
        yield "Ограничение", "Нет включённых измерений."
        return
    from . import gases
    for key, (gas_name, _) in gases.FIELDS.items():
        if value := a.settings.get("gases", {}).get(key):
            yield gas_name, gases.display(value)
    yield "Прибор по файлам", _names(t.get("metadata", {}).get("instrument") for t in traces)
    steps = [(t["time"][-1] - t["time"][0]) / (len(t["time"]) - 1) for t in traces]
    yield "Средний шаг записи", _range(steps, "с")
    dwells = []
    for t in traces:
        data = t.get("metadata", {}).get("dwell_s")
        for channel in t["channels"]:
            value = data.get(channel) if isinstance(data, dict) else None
            dwells.append(value if positive(value) else None)
    yield "Время накопления канала", _range(dwells, "с")
    yield "Частота лазера", _range([a.items[i]["laser"] for i in signals], "Гц")
    profiles = [a.items[i] for i in signals if a.items[i]["kind"] == "profile"]
    if profiles:
        yield "Скорость сканирования", _range([s["speed"] for s in profiles], "мкм/с")
    yield "Перед публикацией", ("Сверьте условия с журналом прибора. Добавьте модель лазера, длину волны, "
                                "размер пятна, плотность энергии и расходы газов.")
    if signals:
        auto = sum(a.items[i]["auto"] for i in signals)
        yield "Интегрирование", ("В Ablate усредняли чистые интенсивности в окнах сигнала, включая обе границы. "
                                 f"Окон с меткой автоматического выбора — {auto}.")
        for key, name in (("bg", "Окна фона"), ("signal", "Окна сигнала")):
            widths = []
            for i in signals:
                first, last = a.items[i][key]
                times = a.trace(i)["time"]
                widths.append(times[last] - times[first])
            yield name + " от первого до последнего отсчёта", _range(widths, "с")
        filters, backgrounds = Counter(), Counter()
        masked = 0
        for i in signals:
            s = a.items[i]
            masked += len(s.get("masks", [])) + len(s.get("blank_masks", []))
            for c in a.trace(i)["channels"]:
                stages = active_stages(s, c)
                if "despike" in stages:
                    filters["сохранённый результат плагина"] += 1
                elif s.get("despike"):
                    threshold = s.get("despike_threshold", DEFAULT_DESPIKE_THRESHOLD)
                    filters[f"Хампель, 7 отсчётов, порог {threshold} × 1,4826 MAD"] += 1
                else:
                    filters["без фильтра"] += 1
                if "model" in stages.get("background", {}):
                    backgrounds["модель фона плагина по каждому отсчёту"] += 1
                elif "background" in stages:
                    backgrounds["постоянный фон плагина вместо модели"] += 1
                elif s.get("background") == "off":
                    backgrounds["без вычитания фона"] += 1
                elif method := local_method(s, c):
                    backgrounds[_LOCAL_NAMES[method]] += 1
                else:
                    backgrounds["медиана" if s.get("background") == "median" else "среднее"] += 1
        for key, counts in (("Фильтр", filters), ("Локальный фон", backgrounds)):
            yield key + " по каналам измерений", ", ".join(f"{name} — {n}" for name, n in counts.items())
        if masked:
            yield "Исключения", (f"Сохранено участков — {masked}. Маски действуют в пределах сигнального окна. "
                                 "В отношениях использовали общие отсчёты аналита и ВС.")
        config = a.settings.get("drift", {})
        model = config.get("background", "local")
        overrides = list(local_rows(a, signals))
        if any(key in backgrounds for key in ("среднее", "медиана")):
            yield "Модель фона по умолчанию" if overrides else "Модель фона", _MODELS[model]
            if model == "poisson":
                yield "Окон для редкого счёта", str(config.get("pool", DEFAULT_COUNT_POOL) or "Вся серия")
        yield from overrides
        if config.get("level_spots") and len(signals) > len(profiles):
            yield "Точки", "Из чистого сигнала вычитали линейный тренд относительно начала окна."
        if config.get("downhole") and len(signals) > len(profiles):
            yield "Downhole", ("Для точек отношение аналита и ВС корректировали по линейной модели "
                              "назначенного эталона. Делитель D(t) = 1 + β(t − t₀)/Q₀. "
                              "Бюджет неопределённости этой модели недоступен.")
        for kind, name in _KINDS.items():
            if config.get(kind):
                yield "Чувствительность · " + name, (
                    f"Задан материал «{config[kind]}». В пределах пригодных повторов отклик приводится "
                    "к их медиане. Доступность поправки по каналам указана на листе «Дрейф».")
        if model in ("robust", "series", "poisson") or config.get("spot") or config.get("profile"):
            yield "Время серии", ("По меткам записей." if a.drift.clock else
                                   "Условная последовательность записей с интервалом 1 с.")
    if a.references:
        yield "Внешние эталоны", _names(a.materials[i] or a.items[i]["name"] for i in a.references)
    used = {i: cal.selected_internals(a, i) for i in samples}
    yield "Внутренние стандарты (ВС)", _names(c for channels in used.values() for c in channels)
    quantified = any(c not in used[i] and row["ppm"] is not None
                     for i in samples for c, row in a.results(i).items())
    from .reduction import MODES
    yield "Нормализация", MODES[a.reduction]
    if quantified and a.reduction != "ratio_means":
        yield "Концентрации", ("Q рассчитано по общим отсчётам с положительным сигналом ВС в пробе и эталоне. "
                              "C = Q пробы × C ВС пробы × C аналита эталона / (Q эталона × C ВС эталона). "
                              "Для нескольких пар использовали медиану оценок.")
    elif quantified:
        yield "Концентрации", ("По Longerich, Jackson и Günther (1996) чистый сигнал аналита делили на "
                               "чувствительность, нормированную по ВС. Для нескольких пригодных пар "
                               "эталона и ВС брали медиану оценок.")
        yield "Метод", DOI
    else:
        yield "Концентрации", "В образцах нет расчётных концентраций. Составы эталонов и ВС заданы отдельно."
    yield "Единицы", ("Массовые доли в проекте выражены в ppm." if unit == "ppm" else
                      f"Массовые доли и абсолютные u пересчитаны из ppm. 1 ppm = {FACTORS[unit]:g} {title(unit)}.")
    yield "Сводка", ("Образцы сгруппированы по названию и типу. Окна одной записи сначала усреднены. "
                     "ВС исключены. Для SD нужны две записи с расчётным значением.")
    if a.reduction == "ratio_means":
        yield "Неопределённость", ("u учитывает доступные вклады для одной пригодной пары. Для медианы общую "
                                  "u не оценивали. 2u при k = 2 не гарантирует 95 % охвата. Пропуски не равны нулю.")
    else:
        yield "Неопределённость", "Для поотсчётной нормализации общая неопределённость и порог в массовых долях недоступны."
    yield "Пороги", ("3 SD исходного фона — ориентир для отдельного отсчёта до фильтрации и поправок. "
                     "Это не подтверждённые LOD или LOQ метода. Для их оценки нужны отдельные эксперименты.")
    if a.settings.get("limits"):
        yield "Пределы методики", ("Лабораторные значения и их источники указаны по каналам. "
                                  "Сравнение с порогами не заменяет численные оценки.")
    yield "Ограничения порогов", ("u типа A относится к разности средних исходных окон. Предполагается "
                                 "независимость отсчётов. Пересчёт порога в массовую долю ограничен простой "
                                 "калибровкой по одному эталону и одному ВС.")
    yield "Независимый контроль", _QC
    if a.settings.get("protocol"):
        doc = a.settings["protocol"]["template"]
        yield "Последний протокол", f"{doc['name']} · редакция {doc.get('revision', '1')}. Возможны последующие правки."


def analytical_methods(a, result_label, unit="ppm"):
    """Human-editable method draft with the same scope as the labelled workbook."""
    lines = ["Ablate · LA-ICP-MS", "Черновик описания методики для проверки автором", ""]
    for field, value in _method_rows(a, result_label, unit):
        lines.append(field + " — " + " ".join(value.split()))
    return "\n".join(lines) + "\n"


def _internals(a):
    yield ["№", "Измерение", "Назначение", "ВС", "Приоритет", "Содержание, ppm", "Канал измерен", "Статус"]
    for i, s in enumerate(a.items):
        if not s.get("included", True) or (i not in a.references and s.get("role", "sample") != "sample"):
            continue
        prefix = [i+1, s["name"], "Эталон" if i in a.references else "Образец"]
        for n, channel in enumerate(cal.selected_internals(a, i) or [""], 1):
            if not channel:
                yield [*prefix, "", None, None, None, "ВС не выбран"]
                continue
            ppm = cal.internal_value(a, i, channel)
            present = channel in a.trace(i)["channels"]
            status = "Нет канала" if not present else "Нет содержания" if ppm is None else "Задано"
            yield [*prefix, channel, n, ppm, present, status]


def _controls(a):
    yield ["№", "Измерение", "Группа", "Назначение", "Включено", "Калибровка", "Опора чувствительности"]
    yield [None, "Независимый контроль", None, _QC, None, None, None]
    for i, s in enumerate(a.items):
        role = "reference" if i in a.references else s.get("role", "sample")
        if role == "sample":
            continue
        name = a.settings.get("drift", {}).get(s["kind"])
        controls = a.drift.controls.get((s["kind"], name), {})
        yield [i+1, s["name"], material(a, i), "Холостая проба" if role == "blank" else "Стандарт",
               s.get("included", True), i in a.references, i == controls.get(s["trace"])]


def journal(a):
    yield ["Объект", "№", "Измерение", "Канал", "Описание", "Версия", "SHA-256"]
    yield ["Снимок", None, "", "", "Здесь показано текущее состояние. История ревизий хранится в проекте ACF."]
    saved = a.settings.get("protocol")
    if saved:
        doc = saved["template"]
        yield ["Последний протокол", None, "", "", doc["name"], doc.get("revision", "1"), fingerprint(doc)]
    for i, item in enumerate(a.items):
        if item.get("unmarked"):
            yield ["Без разметки", i+1, item["name"], "", "Интервалы фона и сигнала заданы не полностью."]
            continue
        if "interval_method" in item:
            mark = item["interval_method"]
            status = "Интервалы" if all(item[k] == mark[k] for k in ("bg", "signal")) else "Интервалы изменены"
            yield [status, i+1, item["name"], "", mark["id"] + " · " + mark["input_sha256"],
                   mark["version"], mark["sha256"]]
        for c, method in local_channels(item).items():
            yield ["Локальный фон", i+1, item["name"], c, method]
        for mask in item.get("blank_masks" if item.get("role") == "blank" else "masks", []):
            yield ["Маска", i+1, item["name"], ", ".join(mask["channels"]) or "Все",
                   f"Индексы от нуля {mask['start']}–{mask['end']}. {mask.get('note', '')}".strip()]
        for c, snapshot in item.get("extensions", {}).items():
            for key, pin in snapshot["stages"].items():
                active = key in active_stages(item, c) and item.get("role") != "blank"
                step = "Фильтр" if key == "despike" else "Фон"
                yield [step, i+1, item["name"], c, pin["id"] + (" · в окне" if active else " · вне окна"),
                       pin["version"], pin["sha256"]]
                info = pin.get("provenance")
                if info:
                    prefix = [i+1, item["name"], c]
                    yield [step + " · алгоритм", *prefix, info["execution"],
                           info["algorithm_version"], info["runtime_sha256"]]
                    yield [step + " · ключ подписи", *prefix, pin["id"], "", info["signer_sha256"]]
                    params = json.dumps(info["parameters"], sort_keys=True, allow_nan=False)
                    yield [step + " · входные данные", *prefix, params, "", info["input_sha256"]]
                    for message in info["diagnostics"]:
                        yield [step + " · диагностика", *prefix, message]


def _numerical(a, view):
    from .series_results import sheet
    rows = sheet(a, view)["rows"]
    if not rows:
        yield ["Нет включённых измерений"]
        return
    for row in rows:
        if view == "uncertainty" and row[5] == "Причины на листе «Пары».":
            row[5] = "Причины на листе «Калибровка»."
        yield row


def tables(a, result_label, unit="ppm"):
    """Concentration columns remain in ppm until the common workbook conversion."""
    return {"Сводка": _numerical(a, "summary"),
            "Методика": [["Этап", "Описание"], *_method_rows(a, result_label, unit)],
            "Внутренние стандарты": _internals(a), "Контроль": _controls(a),
            "Неопределённости": _numerical(a, "uncertainty"),
            "Пороги 3 SD": _numerical(a, "detection"),
            "Журнал обработки": journal(a)}
