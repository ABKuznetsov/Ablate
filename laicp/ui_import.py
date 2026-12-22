"""Import options and validation shared by desktop clients."""
from math import isfinite


KINDS = {
    "auto": ("По меткам point / line", "From point / line labels"),
    "spot": ("Точки", "Spots"),
    "profile": ("Профили", "Profiles"),
}
BACKGROUND_MODELS = {
    "local": ("Локальный", "Local"),
    "robust": ("Устойчивый по серии", "Robust across the series"),
    "poisson": ("Редкий счёт · Пуассон", "Low counts · Poisson"),
    "series": ("Окна одного типа", "Windows of the same type"),
    "linear": ("Линейный по окну", "Linear in the window"),
}

TEXT = {
    "title": ("Импорт измерений", "Import measurements"),
    "count": ("Файлов", "Files"),
    "iolite": ("Импорт проекта Iolite", "Import an Iolite project"),
    "tables": ("Первая колонка — время, остальные — каналы в CPS. Для колонок без единиц принимаются секунды и CPS. "
               "После импорта выберите фон и сигнал вручную или нажмите «Авто».",
               "The first column is time, followed by channels in CPS. If units are omitted, the import assumes "
               "seconds and CPS. After importing, mark the background and signal or choose Auto."),
    "kind": ("Тип измерений", "Measurement type"),
    "background": ("Модель фона", "Background model"),
    "laser": ("Частота лазера, Гц", "Laser frequency, Hz"),
    "speed": ("Скорость, мкм/с", "Speed, µm/s"),
    "gases": ("Газы серии можно указать позже в параметрах измерения. Они нужны для поиска возможных наложений.",
              "You can specify gases later in measurement settings to screen for possible overlaps."),
    "cancel": ("Отмена", "Cancel"),
    "submit": ("Импортировать", "Import"),
}


def options(kind, laser, speed, gases, *, background=None):
    if kind not in KINDS or background is not None and background not in BACKGROUND_MODELS:
        raise ValueError("Проверьте тип измерений и модель фона.")
    def number(text):
        text = text.strip().replace(",", ".")
        if not text:
            return None
        try:
            value = float(text)
        except ValueError as exc:
            raise ValueError("Введите положительное конечное число.") from exc
        if not isfinite(value) or value <= 0:
            raise ValueError("Введите положительное конечное число.")
        return value
    values = dict(kind=kind, laser=number(laser), speed=None if kind == "spot" else number(speed), gases=gases)
    if background is not None:
        values["background"] = background
    return values

