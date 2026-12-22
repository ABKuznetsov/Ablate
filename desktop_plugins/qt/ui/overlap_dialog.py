"""Read-only comparison of net signals for a single proposed interference."""
from pathlib import Path

from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QFileDialog, QLineEdit

from laicp import folders, overlap
from .controls import button, combo, label, lay, number, row
from .dialogs import Dialog
from laicp.language import tr
from .plot import Plot
from laicp.notation import species
from .style import PALETTE, isotope


def _swatch(color):
    square = QPixmap(12, 12)
    square.fill(QColor(color))
    widget = label()
    widget.setPixmap(square)
    return widget


class OverlapCorrection(Dialog):
    def __init__(self, parent, a, index, finding, *, can_export=True):
        super().__init__(parent, layout_key="scientific.overlap")
        self.a, self.index, self.finding = a, index, dict(finding)
        self.can_export = can_export
        self.setWindowTitle(tr("Вычитание помехи"))
        self.resize(880, 550)
        body = lay(self, 15, 9, True)
        target = finding["channel"]
        title = (a.items[index]["name"] + "  ·  " + isotope(target) + "  ·  " +
                 tr("Возможная помеха") + " " + species(finding["species"]))
        body.addWidget(label(title, "heading", True))
        body.addWidget(label(tr("Из чистого сигнала вычитается чистый сигнал монитора, умноженный на k. "
                                "Предпросмотр не меняет проект и результаты."), "sub", True))
        channels = {c: isotope(c) for c in a.trace(index)["channels"] if c != target}
        proposed = finding.get("monitor")
        self.monitor = combo({"": tr("Выберите канал"), **channels},
                             proposed if proposed in channels else "")
        self.factor = QLineEdit()
        self.factor.setPlaceholderText(tr("Введите k"))
        self.factor.setMaximumWidth(145)
        self.source = QLineEdit()
        self.source.setPlaceholderText(tr("Методика, ссылка или обоснование коэффициента"))
        self.run = button(tr("Рассчитать"), self.calculate, "primary")
        body.addWidget(row(tr("Канал-монитор"), self.monitor, tr("Коэффициент k"), self.factor, None, self.run))
        body.addWidget(row(tr("Источник k"), self.source))
        self.plot = Plot()
        body.addWidget(self.plot, 1)
        self.before, self.after = tr("До вычитания"), tr("После вычитания")
        self.colors = {self.before: PALETTE[0], self.after: PALETTE[4]}
        self.legend = row(_swatch(PALETTE[0]), self.before, _swatch(PALETTE[4]), self.after, None)
        body.addWidget(self.legend)
        self.note = label("", "sub", True)
        self.export_button = button(tr("Экспорт ZIP…"), self.save)
        if not can_export:
            self.export_button.setToolTip(tr("Для экспорта требуется разрешение export.csv."))
        body.addWidget(row(self.note, None, self.export_button, button(tr("Закрыть"), self.accept)))
        self.monitor.currentIndexChanged.connect(self.clear)
        self.factor.textChanged.connect(self.clear)
        self.source.textChanged.connect(self.clear)
        self.clear()

    def clear(self):
        self.result = None
        self.note.clear()
        self.export_button.setEnabled(False)
        self.legend.hide()
        self.run.setEnabled(self.monitor.count() > 1)
        message = ("Выберите монитор, укажите k и его источник, затем нажмите «Рассчитать»."
                   if self.run.isEnabled() else "В этом измерении нет других каналов для монитора.")
        self.plot.set_data([], {}, {}, "", "", error=tr(message))

    def calculate(self):
        self.clear()
        try:
            monitor = self.monitor.currentData()
            if not monitor:
                raise ValueError("Выберите канал-монитор.")
            k = number(self.factor, optional=False)
            source = self.source.text().strip()
            if not source:
                raise ValueError("Укажите источник или обоснование коэффициента k.")
            result = overlap.preview(self.a, self.index, self.finding, monitor, k, source)
        except (ValueError, ArithmeticError, RuntimeError) as exc:
            self.note.setText(tr(str(exc)))
            return
        self.result = result
        series = {self.before: result["original"], self.after: result["corrected"]}
        self.plot.set_data(result["time_s"], series, self.colors, "Время, с", "Чистый сигнал, CPS")
        self.legend.show()
        self.export_button.setEnabled(self.can_export)

    def save(self):
        if not self.can_export or self.result is None:
            return
        from .window import save_file
        authorize = getattr(self.parentWidget(), "authorize_export", None)
        try:
            if authorize:
                authorize()
            suggested = folders.last("export") / f"overlap-{self.index+1}.zip"
            path, _ = QFileDialog.getSaveFileName(self, tr("Экспорт расчёта"), str(suggested), "ZIP (*.zip)")
            if not path or self.result is None:
                return
            if not path.lower().endswith(".zip"):
                path += ".zip"
                if Path(path).exists():
                    raise ValueError("Файл уже существует. Выберите полное имя с расширением.")
            if authorize:
                authorize()
            save_file(Path(path), overlap.archive(self.result))
            folders.remember("export", path)
            self.note.setText(tr("Сохранено") + " · " + path)
        except (OSError, ValueError, RuntimeError) as exc:
            self.note.setText(tr(str(exc)))
