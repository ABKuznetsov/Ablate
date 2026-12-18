"""Serializable interval controls. Coordinates belong to the enclosing grid."""


def _label(ru, en):
    return {"ru": ru, "en": en}


def _pick(key, ru, en, column, color):
    return dict(id=key, kind="toggle", label=_label(ru, en), row=0, column=column,
                colspan=1, color=color, hint=_label(
                    ru+" на графике левой кнопкой мыши. Esc — отмена.\n"
                    "Чтобы передвинуть готовое окно, потяните за его название над графиком.",
                    en+" on the graph with the left mouse button. Esc cancels.\n"
                    "Drag a window by its title above the graph to move it."))


def _card(key, ru, en):
    return dict(
        id=key, kind="interval", label=_label(ru, en), columns=2,
        focus=dict(id="focus", kind="button",
                   label=_label("Приблизить окно на графике · "+ru, "Zoom in on the window · "+en)),
        fields=[
            dict(id="start", kind="seconds", label=_label("Начало, с", "Start, s"),
                 row=1, column=0, label_row=0, label_column=0),
            dict(id="end", kind="seconds", label=_label("Конец, с", "End, s"),
                 row=1, column=1, label_row=0, label_column=1),
            dict(id="duration", kind="seconds", label=_label("Длительность, с", "Duration, s"),
                 row=2, column=1, label_row=2, label_column=0,
                 hint=_label("Изменить конец окна, сохранив начало. Привязка к ближайшему отсчёту.",
                             "Adjust the end of the window while keeping the start fixed. Snaps to the nearest reading.")),
        ])


INTERVALS = dict(
    id="intervals", title=_label("Интервалы", "Intervals"), columns=2,
    buttons=[
        _pick("bg", "Выбрать фон", "Select background", 0, "#58669c"),
        _pick("signal", "Выбрать сигнал", "Select signal", 1, "#047d70"),
        dict(id="mask", kind="toggle", label=_label("Исключить участок", "Exclude range"),
             row=1, column=0, colspan=2, color="#b12136", role="danger",
             hint=_label("Выделите участок сигнала для исключения.", "Select a signal range to exclude.")),
    ],
    cards=[_card("bg", "Фон", "Background"), _card("signal", "Сигнал", "Signal")],
    controls={
        key: dict(id=key, kind=kind, label=_label(ru, en)) for key, kind, ru, en in (
            ("bindings", "button", "Привязка эталонов…", "Assign standards…"),
            ("blank", "note", "Для холостой пробы используется вся запись.", "The entire record is used for a blank."),
            ("lock", "checkbox", "Защита принятых границ", "Lock confirmed intervals"),
            ("auto", "button", "Авто", "Auto"),
            ("batch", "button", "Авто для новых", "Auto unmarked"),
            ("segment", "choice", "Участок записи", "Record segment"),
            ("exclusions", "button", "Исключённые участки…", "Excluded ranges…"),
            ("review", "note", "Проверьте границы", "Check boundaries"),
            ("accept", "button", "Принять", "Accept"),
            ("next", "button", "Далее", "Next"),
            ("continue", "button", "Принять и далее", "Accept and continue"),
            ("regions", "button", "Интегрирование серии…", "Series integration…"),
            ("stability", "button", "Стабильность каналов", "Channel stability"),
        )
    })
