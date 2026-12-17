"""Host-only comparison after reviewing a nominal m/z match. No external runtime sees the CPS."""
import json
from hashlib import sha256
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from . import sci_contracts
from .analysis import background_off
from .export import csv_bytes
from .series import require


def calculate(a, index, finding, monitor, factor, source):
    require(type(index) is int and 0 <= index < len(a.items), "Выберите измерение.")
    item, trace = a.items[index], a.trace(index)
    require(not item.get("unmarked"), "Сначала задайте фон и сигнал.")
    require(item.get("role") != "blank", "Для анализа выберите образец или эталон.")
    sci_contracts.validate_result("overlap", [finding], {"channels": list(trace["channels"])})
    target = finding["channel"]
    require(type(monitor) is str and monitor in trace["channels"] and target != monitor,
            "Выберите другой измеренный канал для оценки вклада.")
    require(sci_contracts.numeric(factor) and factor > 0, "Коэффициент должен быть положительным числом.")
    require(type(source) is str and 0 < len(source.strip()) <= 500 and source.strip().isprintable(),
            "Укажите источник коэффициента в одной строке до 500 символов.")
    require(not any(background_off(item, k) for k in (target, monitor)),
            "Сначала включите вычитание фона для обоих каналов.")
    clean = a._display_signal(index, 0, 0, "background_net")["background_net"]
    x, y = clean[target], clean[monitor]
    contribution = [None if v is None else v * factor for v in y]
    corrected = [u-v if u is not None and v is not None else None
                 for u, v in zip(x, contribution, strict=True)]
    require(any(v is not None for v in corrected), "Нет совместных отсчётов для вычитания.")
    require(all(v is None or sci_contracts.numeric(v) for seq in (contribution, corrected) for v in seq),
            "Слишком большой вклад. Проверьте коэффициент.")
    return dict(format="ablate.overlap/1", status="preview", demo=bool(a.raw.get("demo")),
                stage="background_net", measurement=index+1, target=target, monitor_key=monitor,
                finding=finding, source=source.strip(), factor=factor,
                equation="corrected = original - factor * monitor", units="CPS",
                signal=item["signal"], background=item["bg"], time_s=trace["time"],
                original=x, monitor=y, contribution=contribution, corrected=corrected)


def preview(a, index, finding, monitor, k, source):
    raw, _ = a.batch("overlap", index, None, 0, finding=finding, monitor=monitor, factor=k, source=source)
    return json.loads(raw)


def archive(result):
    fields = ("time_s", "original", "monitor", "contribution", "corrected")
    rows = (("time_s", "original_CPS", "monitor_CPS", "contribution_CPS", "corrected_CPS"),
            *zip(*(result[key] for key in fields), strict=True))
    data = csv_bytes(rows)
    log = {k: v for k, v in result.items() if k not in fields}
    log["csv_sha256"] = sha256(data).hexdigest()
    buf = BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as z:
        z.writestr("comparison.csv", data)
        z.writestr("method.json", json.dumps(log, ensure_ascii=False, allow_nan=False, indent=2))
    return buf.getvalue()
