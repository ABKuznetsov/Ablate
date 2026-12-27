"""Processing controls. Only data crosses the boundary to a UI interpreter."""
from .series import COUNT_POOLS, DESPIKE_THRESHOLDS


def request(contract, index, background, model, pool, *, targets=None, same_kind=False,
            spikes=False, threshold=None, periods=0, background_only=False):
    """Freeze only active options. A background edit ignores pending filter changes."""
    options = dict(targets=targets, same_kind=same_kind)
    if model == "poisson":
        options["pool"] = pool
    if background_only:
        return contract.background_draft(index, background, model, **options)
    if spikes and threshold is not None:
        options["despike_threshold"] = threshold
    return contract.processing_draft(index, background, spikes, periods, model=model, **options)


def _control(key, kind, ru, en, **extra):
    return dict(id=key, kind=kind, label=dict(ru=ru, en=en), **extra)


_ROWS = {
    "source": [_control("channel", "choice", "Канал", "Channel"),
               _control("basic", "button", "Базовая обработка", "Basic processing")],
    "background": [
        _control("model", "choice", "Модель фона для всей серии", "Series background model", options=[
            _control("local", "option", "Локальный", "Local"),
            _control("robust", "option", "Устойчивый по серии", "Robust series"),
            _control("poisson", "option", "Редкий счёт · Пуассон", "Low counts · Poisson"),
            _control("linear", "option", "Линейный по окну", "Linear in window"),
            _control("series", "option", "Окна одного типа", "Windows of the same type")]),
        _control("pool", "choice", "Число окон", "Windows", options=[
            _control(k, "option", str(k) if k else "Вся серия", str(k) if k else "Whole series")
            for k in COUNT_POOLS]),
        _control("bg", "choice", "В окне", "In window", options=[
            _control("mean", "option", "Среднее", "Mean"),
            _control("median", "option", "Медиана", "Median"),
            _control("off", "option", "Без вычитания", "No subtraction")]),
        _control("show_bg", "check", "Показать аппроксимацию", "Show fitted background"),
        _control("apply_bg", "button", "Применить фон", "Apply background", primary=True),
        _control("individual_bg", "button", "Фон измерения…", "Measurement background…"),
    ],
    "filter": [
        _control("spikes", "check", "Убирать одиночные выбросы", "Remove isolated spikes"),
        _control("threshold", "choice", "Порог", "Threshold", options=[
            _control(k, "option", f"{k} × 1,4826 MAD", f"{k} × 1.4826 MAD") for k in DESPIKE_THRESHOLDS]),
        _control("periods", "choice", "Усреднение профиля и экспорта", "Profile and export averaging"),
    ],
    "commit": [_control("reset", "button", "Сбросить", "Reset"),
               _control("apply", "button", "Применить всё", "Apply all", primary=True)],
    "correction": [_control("drift", "button", "Коррекция дрейфа…", "Drift correction…")],
    "plots": [_control("fft", "button", "Фурье", "Fourier"),
              _control("profile", "button", "Профиль", "Profile")],
    "measurement": [_control("parameters", "button", "Параметры измерения…", "Measurement properties…")],
}
PROCESSING = _control("processing", "form", "Обработка", "Processing", rows=_ROWS, order=list(_ROWS))


class Controls:
    """Resolve captions and data values without binding translated strings to callbacks."""
    def __init__(self, schema, lang):
        self.lang = lang if lang in ("ru", "en") else "en"
        self.rows = schema["rows"]
        self.order = schema["order"]
        self.items = {item["id"]: item for name in self.order for item in self.rows[name]}

    def label(self, key):
        return self.items[key]["label"][self.lang]

    def choices(self, key):
        return {v["id"]: v["label"][self.lang] for v in self.items[key]["options"]}

    def button_rows(self, *groups):
        for name in self.order:
            if name in groups:
                yield [item["id"] for item in self.rows[name] if item["kind"] == "button"]
