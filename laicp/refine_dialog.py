"""Batch proposals for signal windows and masks. Nothing is adopted during preview."""
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QGridLayout, QLineEdit,
                               QScrollArea, QTableWidgetItem, QWidget)

from .dialogs import Dialog
from . import refinement, notation
from .controls import button, combo, label, lay, number, row, shown, table
from .language import tr
from .panels import split
from .style import isotope


_WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ablate-refine")
_MODES = {"stable": "Самый устойчивый участок", "threshold": "Порог по исходным CPS",
          "ratio": "Устойчивость отношения", "events": "Подозрение на включение"}
_HINTS = {
    "stable": "После вычитания локального фона ищем минимум RSD и изменения по тренду. Минимум 7 отсчётов.",
    "ratio": "Сравниваем отношение после вычитания локального фона. Знаменатель должен быть положительным. Минимум 7 отсчётов.",
    "threshold": "Выбираем самый длинный непрерывный участок, на котором выполняется условие.",
    "events": "Выбираем самый длинный участок без коротких всплесков, совпавших в двух или более каналах. Причину всплеска нужно проверить отдельно.",
}


class _PreviewDialog(Dialog):
    def __init__(self, owner, indices, title, mask=False):
        super().__init__(owner)
        self.owner, self.a = owner, owner.a
        self.indices = list(dict.fromkeys(indices))
        self.channels = {c: isotope(c) for i in self.indices for c in self.a.trace(i)["channels"]}
        self.active = owner.channel if owner.channel in self.channels else next(iter(self.channels), "")
        self.preview = self.future = None
        self.setWindowTitle(title)
        self.setSizeGripEnabled(True)
        area = self.screen().availableGeometry()
        self.resize(min(910, area.width()-32), min(625, area.height()-70))
        layout = lay(self, 14, 9, True)
        self.inputs = QWidget()
        options = lay(spacing=8, vertical=True)
        options.addWidget(self.inputs)
        self.hint = label("", "sub", True)
        options.addWidget(self.hint)
        self.run = button("Предпросмотр", self.compute, "blue")
        self.note = label("Проверьте предложения перед применением.", "sub", True)
        options.addWidget(row(self.run, self.note))
        self.grid = table(["№", "Измерение", "Сигнал, с", "Исключить, с" if mask else "Новое окно, с",
                           "Отсчётов", "Примечание"], "filter" if mask else "refine",
                          (68, 155, 140, 157, 89, 205), (5,))
        self.grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.grid.itemChanged.connect(self.count)
        if mask:
            layout.addWidget(split("masks.preview", [options, self.grid], [240, 296], vertical=True, stretch=1), 1)
        else:
            layout.addLayout(options)
            layout.addWidget(self.grid, 1)
        self.apply_button = button("Применить отмеченные", self.apply, "primary", "check")
        self.apply_button.setEnabled(False)
        layout.addWidget(row(button("Отметить все", lambda: self.mark(Qt.Checked)),
                             button("Снять все", lambda: self.mark(Qt.Unchecked)),
                             None, button("Отмена", self.reject), self.apply_button))
        self.timer = QTimer(self, interval=45)
        self.timer.timeout.connect(self.finish)

    def invalidate(self):
        self.timer.stop()
        if self.future:
            self.future.cancel()
        self.future = self.preview = None
        self.grid.setRowCount(0)
        self.run.setEnabled(True)
        self.apply_button.setEnabled(False)
        self.note.setText("Проверьте предложения перед применением.")

    def compute(self):
        self.invalidate()
        if self.a is not self.owner.a:
            self.note.setText("Серия изменилась. Заново откройте предпросмотр.")
            return
        try:
            fn, options = self.parameters()
            self.future = _WORKER.submit(fn, self.a, self.indices, **options)
            self.note.setText("Поиск участков…")
            self.run.setEnabled(False)
            self.timer.start()
        except ValueError as exc:
            self.note.setText(str(exc))

    def finish(self):
        if not self.future or not self.future.done():
            return
        self.timer.stop()
        job, self.future = self.future, None
        self.run.setEnabled(True)
        try:
            self.preview = job.result()
        except Exception as exc:
            self.note.setText(str(exc))
            return
        if self.a is not self.owner.a:
            self.preview = None
            self.note.setText("Серия изменилась. Заново откройте предпросмотр.")
            return
        with QSignalBlocker(self.grid):
            self.grid.setRowCount(len(self.preview.rows))
            for n, proposal in enumerate(self.preview.rows):
                i = proposal["index"]
                item, t = self.a.items[i], self.a.trace(i)["time"]
                def bounds(lo, hi):
                    return shown(t[lo], 7) + (" – " + shown(t[hi], 7) if lo != hi else "")
                ranges = proposal["ranges"]
                interval = "—" if item.get("role") == "blank" or not item["signal"] else bounds(*item["signal"])
                summary = " · ".join(bounds(*pair) for pair in ranges) or "—"
                count = sum(hi - lo + 1 for lo, hi in ranges)
                for col, value in enumerate((str(i + 1), item["name"], interval, summary,
                                              str(count) if count else "—", tr(notation.channels(proposal["note"])))):
                    cell = QTableWidgetItem(value)
                    cell.setToolTip(value)
                    if not col and proposal["change"]:
                        cell.setCheckState(Qt.Checked)
                    self.grid.setItem(n, col, cell)
        self.count()

    def selected(self):
        return [r["index"] for n, r in enumerate(self.preview.rows)
                if r["change"] and self.grid.item(n, 0).checkState() == Qt.Checked]

    def count(self):
        if self.preview:
            n = len(self.selected())
            self.apply_button.setEnabled(n > 0)
            self.note.setText(f"Отмечено · {n} / {len(self.preview.rows)}")

    def mark(self, state):
        if self.preview:
            with QSignalBlocker(self.grid):
                for n, r in enumerate(self.preview.rows):
                    if r["change"]:
                        self.grid.item(n, 0).setCheckState(state)
            self.count()

    def apply(self):
        if not self.preview or not self.apply_button.isEnabled():
            return
        try:
            refinement.apply(self.owner.session, self.preview, self.selected())
        except (ValueError, OSError) as exc:
            self.note.setText(str(exc))
            return
        self.accept()
        self.owner.refresh()

    def done(self, result):
        self.timer.stop()
        if self.future:
            self.future.cancel()
        super().done(result)


class RefineDialog(_PreviewDialog):
    def __init__(self, owner, indices):
        super().__init__(owner, indices, "Уточнить окно сигнала")
        grid = QGridLayout(self.inputs)
        grid.setContentsMargins(0, 0, 0, 0)
        self.mode = combo(_MODES, "stable")
        self.channel = combo(self.channels, self.active)
        other = next((c for c in self.channels if c != self.active), "")
        self.denominator = combo(self.channels, other)
        self.duration = QLineEdit("1")
        self.op = combo({s: s for s in refinement.OPERATORS}, "≥")
        self.threshold = QLineEdit()
        self.threshold.setPlaceholderText("Порог, CPS")
        self.ratio = row("Знаменатель", self.denominator)
        self.limit = row(self.op, self.threshold)
        for i, (caption, widget) in enumerate((("Критерий", self.mode), ("Канал", self.channel),
                                                ("Минимум, с", self.duration))):
            grid.addWidget(label(caption), i // 2, 2 * (i % 2))
            grid.addWidget(widget, i // 2, 2 * (i % 2) + 1)
            widget.setAccessibleName(caption)
        grid.addWidget(self.ratio, 1, 2, 1, 2)
        grid.addWidget(self.limit, 1, 2, 1, 2)
        for field in (self.mode, self.channel, self.denominator, self.op):
            field.currentIndexChanged.connect(self.changed)
        for field in (self.duration, self.threshold):
            field.textChanged.connect(self.invalidate)
        self.changed()

    def changed(self):
        self.invalidate()
        mode = self.mode.currentData()
        self.limit.setVisible(mode == "threshold")
        self.ratio.setVisible(mode == "ratio")
        self.hint.setText(_HINTS[mode])

    def parameters(self):
        mode = self.mode.currentData()
        return refinement.refine, dict(mode=mode, channel=self.channel.currentData(), op=self.op.currentData(),
                                       duration=number(self.duration, False), denominator=self.denominator.currentData(),
                                       threshold=number(self.threshold, False) if mode == "threshold" else 0)


class FilterDialog(_PreviewDialog):
    def __init__(self, owner, indices):
        super().__init__(owner, indices, "Маски по условиям", mask=True)
        self.hint.setText("Сравниваются исходные CPS только в окне сигнала. Маски исключают отсчёты из расчёта. Исходные данные сохраняются.")
        self.conditions = []
        self.logic = combo({"and": "И · все условия", "or": "ИЛИ · любое условие"}, "and")
        self.scope = combo({"all": "Все каналы", "one": "Один канал", "visible": "Видимые каналы"}, "all")
        self.channel = combo(self.channels, self.active)
        self.visible = list(owner.visible_channels)
        self.channel.hide()
        for field in (self.logic, self.scope, self.channel):
            field.currentIndexChanged.connect(self.invalidate)
        self.scope.currentIndexChanged.connect(lambda: self.channel.setVisible(self.scope.currentData() == "one"))
        self.scope.setToolTip(", ".join(map(isotope, self.visible)))
        layout = lay(self.inputs, 0, 6, True)
        self.add = button("+ Условие", self.add_condition)
        layout.addWidget(row("Связка", self.logic, self.add, None, "Исключить", self.scope, self.channel))
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setMinimumHeight(98)
        body = QWidget()
        self.rules = lay(body, 3, 5, True)
        self.rules.setAlignment(Qt.AlignTop)
        self.scroll.setWidget(body)
        layout.addWidget(self.scroll)
        self.add_condition()
        self.add_condition()

    def add_condition(self):
        c = self.active if not self.conditions else next((k for k in self.channels if k != self.active), self.active)
        channel = combo(self.channels, c)
        op = combo({s: s for s in refinement.OPERATORS}, ">")
        threshold = QLineEdit()
        threshold.setPlaceholderText("Порог, CPS")
        reset = button("Убрать", lambda: self.remove_condition(rule), "flat")
        line = row(channel, op, threshold, "CPS", reset)
        rule = channel, op, threshold, reset, line
        self.rules.addWidget(line)
        self.conditions.append(rule)
        channel.currentIndexChanged.connect(self.invalidate)
        op.currentIndexChanged.connect(self.invalidate)
        threshold.textChanged.connect(self.invalidate)
        self.rules_changed()

    def remove_condition(self, rule):
        if len(self.conditions) > 2:
            self.conditions.remove(rule)
            self.rules.removeWidget(rule[-1])
            rule[-1].deleteLater()
            self.rules_changed()

    def rules_changed(self):
        self.invalidate()
        for rule in self.conditions:
            rule[3].setEnabled(len(self.conditions) > 2)

    def parameters(self):
        conditions = [(c.currentData(), op.currentData(), number(v, False)) for c, op, v, _, _ in self.conditions]
        scope = self.scope.currentData()
        if scope == "visible" and not self.visible:
            raise ValueError("Нет видимых каналов.")
        channels = {"all": [], "one": [self.channel.currentData()], "visible": self.visible}[scope]
        return refinement.filter_masks, dict(conditions=conditions, logic=self.logic.currentData(), channels=channels)
