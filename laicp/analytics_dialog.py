"""Read-only scientific checks. Only explicit window adoption edits a project."""
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QHeaderView, QLineEdit, QScrollArea,
                               QTableView, QTabBar, QWidget)

from .dialogs import Dialog
from . import folders, notation
from .controls import button, combo, label, lay, number, row, shown
from .columns import columns
from .export import csv_bytes
from .library_dialog import LibraryDialog
from .panels import split
from .plot import Plot
from .quality import eligible_indices
from .runs import package
from .spectrum_picker import SpectrumPicker
from .workbook import xlsx


_WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ablate-analytics")
MODES = {"quality": "Контроль по эталону", "detection": "Пороги и неопределённость",
         "stability": "Устойчивость и всплески", "longerich": "Longerich 1996"}


class ReportModel(QAbstractTableModel):
    def __init__(self, rows, parent):
        super().__init__(parent)
        self.rows = rows

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)-1

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows[0])

    def headerData(self, i, orientation, role):
        if role == Qt.ItemDataRole.DisplayRole:
            return self.rows[0][i] if orientation == Qt.Orientation.Horizontal else str(i+1)

    def data(self, index, role):
        if not index.isValid():
            return None
        row = self.rows[index.row()+1]
        value = row[index.column()] if index.column() < len(row) else None
        if isinstance(value, str) and role in (Qt.DisplayRole, Qt.ToolTipRole):
            column = self.rows[0][index.column()]
            if (column in ("Канал", "Каналы", "ВС", "Комментарий") or
                    (column == "Значение" and row[0] in ("ВС", "Каналы", "Использованы", "Итог")) or
                    (column == "Параметр" and value.startswith("Пропущен "))):
                return notation.channels(value)
        if role == Qt.ItemDataRole.DisplayRole:
            return shown(value, 4) if value is None or isinstance(value, float) else str(value)
        if role == Qt.ItemDataRole.ToolTipRole and value is not None:
            return str(value)
        if role == Qt.ItemDataRole.TextAlignmentRole and type(value) in (float, int):
            return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter


class AnalyticsDialog(Dialog):
    def __init__(self, owner, mode="detection"):
        super().__init__(owner)
        self.owner, self.a, self.i = owner, owner.a, owner.index
        self.setWindowTitle("Аналитика · Ablate")
        available = self.screen().availableGeometry()
        self.resize(min(1200, available.width() - 40), min(730, available.height() - 65))
        self.setSizeGripEnabled(True)
        self.record = self.report = self.future = None
        self.sample = self.i not in self.a.references and self.a.items[self.i].get("role", "sample") == "sample"
        self.eligible = set(eligible_indices(self.a))
        self.indices = [self.i] if self.i in self.eligible else []
        self.timer = QTimer(self, interval=35)
        self.timer.timeout.connect(self.finish)
        col = lay(self, 15, 9, True)
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        for key, title in MODES.items():
            n = self.tabs.addTab(title)
            self.tabs.setTabData(n, key)
            if owner.blank and key == "stability":
                self.tabs.setTabEnabled(n, False)
        col.addWidget(self.tabs)
        self.hint = label("", "sub", True)
        col.addWidget(self.hint)
        self.spectra = button("Спектры…", self.pick_spectra)
        self.reference = button("Карточка эталона…", self.pick_reference, symbol="ref")
        self.qc = row(self.spectra, self.reference, None)
        col.addWidget(self.qc)
        self.duration = QLineEdit()
        self.duration.setMaximumWidth(110)
        self.duration.setAccessibleName("Искомая длительность в секундах")
        dt = owner.shell.window_info(self.i)["signal"]["duration"] if not owner.blank else 0
        self.duration.setText(f"{dt/2:.6g}")
        self.channel_set = combo({"visible": "Видимые каналы", "all": "Все каналы", "one": "Активный канал"})
        self.scan = row("Длительность, с", self.duration, self.channel_set, None)
        col.addWidget(self.scan)
        self.calculate = button("Рассчитать", self.compute, "primary")
        self.uncertainties = button("Погрешности…", self.edit_uncertainties)
        self.state = label("", "heading", True)
        col.addWidget(row(self.state, None, self.uncertainties, self.calculate))
        self.note = label("", "sub", True)
        col.addWidget(self.note)
        self.preview = Plot()
        self.preview.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.preview_area = QScrollArea()
        self.preview_area.setWidgetResizable(True)
        self.preview_area.setMinimumHeight(116)
        self.preview_area.setWidget(self.preview)
        self.sheets = combo({})
        self.sheets.setMinimumContentsLength(19)
        self.sheets.setSizeAdjustPolicy(self.sheets.SizeAdjustPolicy.AdjustToContents)
        self.sheets.setAccessibleName("Лист отчёта")
        self.sheets.currentIndexChanged.connect(self.show_sheet)
        self.output = row(self.sheets, None)
        results = lay(vertical=True, spacing=8)
        results.addWidget(self.output)
        self.grid = QTableView()
        self.grid.setShowGrid(False)
        self.grid.setAlternatingRowColors(True)
        self.grid.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.grid.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.grid.horizontalHeader().setResizeContentsPrecision(150)
        self.grid.verticalHeader().setDefaultSectionSize(26)
        results.addWidget(self.grid, 1)
        self.panes = split("analytics.stability", [self.preview_area, results], [214, 242],
                           vertical=True, stretch=1)
        col.addWidget(self.panes, 1)
        self.adopt = button("Применить окно", self.apply_window, "primary")
        self.exports = row(*(button(title, lambda ext=ext: self.export(ext)) for ext,title in
                             [("csv","Лист CSV…"), ("xlsx","Excel…"), ("zip","Пакет с проектом…")]))
        col.addWidget(row(self.exports, None, self.adopt, button("Закрыть", self.reject)))
        self.duration.textChanged.connect(self.clear)
        self.channel_set.currentIndexChanged.connect(self.clear)
        if owner.blank and mode == "stability":
            mode = "detection"
        self.tabs.setCurrentIndex(list(MODES).index(mode))
        self.tabs.currentChanged.connect(self.change_mode)
        self.change_mode()

    @property
    def mode(self):
        return self.tabs.tabData(self.tabs.currentIndex())

    def clear(self):
        self.timer.stop()
        if self.future:
            self.future.cancel()
        self.future = self.report = None
        old = self.grid.model()
        self.grid.setModel(None)
        if old is not None:
            old.deleteLater()
        self.output.hide()
        self.adopt.hide()
        self.preview_area.hide()
        self.exports.setEnabled(False)
        self.note.clear()
        if self.mode == "quality":
            self.state.setText(f"Выбрано спектров · {len(self.indices)}")
            self.spectra.setToolTip("\n".join(self.a.items[i]["name"] for i in self.indices))
            self.reference.setText(self.record["name"][:38] if self.record else "Карточка эталона…")
            self.calculate.setEnabled(bool(self.indices and self.record))
            if not self.eligible:
                self.note.setText("Нет свободных измерений. Для контроля отложите отдельный спектр.")
        else:
            self.state.setText(f"№ {self.i+1}  ·  {self.a.items[self.i]['name']}")
            blocked = self.mode == "longerich" and not self.sample
            self.calculate.setEnabled(not blocked)
            if blocked:
                role = "холостая проба" if self.owner.blank else "стандарт"
                self.note.setText(f"Текущая запись — {role}.\nДля расчёта концентраций выберите образец "
                                  "в списке измерений и снова откройте «Longerich 1996».")

    def change_mode(self):
        self.qc.setVisible(self.mode == "quality")
        self.scan.setVisible(self.mode == "stability")
        self.uncertainties.setVisible(self.mode == "longerich" and self.sample)
        blocked = self.mode == "longerich" and not self.sample
        self.panes.setVisible(not blocked)
        self.grid.setVisible(not blocked)
        self.layout().setStretchFactor(self.note, int(blocked))
        self.note.setAlignment(Qt.AlignmentFlag.AlignCenter if blocked else
                               Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hints = {
            "quality": "Выберите повторы одного материала и независимую карточку. Спектры калибровки и коррекции чувствительности исключены. Для расчёта ppm нужны внешний и внутренний стандарты.",
            "detection": "Расчёт по исходным отсчётам до коррекций. Ориентировочный порог равен трём стандартным отклонениям фона.",
            "stability": "Поиск внутри окна сигнала по разбросу и наклону. Проверьте найденный участок на графике. В профиле изменение состава может быть реальным. Всплески остаются в данных.",
            "longerich": "Концентрация по Longerich et al., 1996. C = R / S, где R — чистый сигнал аналита (CPS), "
                         "S — нормированная чувствительность (CPS/ppm). Для нескольких пар «эталон + внутренний "
                         "стандарт (ВС)» Ablate берёт медиану допустимых оценок C. Содержание ВС в пробе (ppm) "
                         "задайте в меню «Обработка → Калибровка → Внутренние стандарты».",
        }
        if self.mode == "longerich" and self.a.reduction != "ratio_means":
            from .reduction import MODES
            hints[self.mode] = MODES[self.a.reduction] + " · " + (
                "Q — отношение чистых сигналов аналита и ВС по общим отсчётам с положительным ВС. "
                "C = Q пробы × C ВС пробы × C аналита эталона / (Q эталона × C ВС эталона).")
        self.hint.setText(hints[self.mode])
        if self.mode == "detection" or (self.mode == "longerich" and self.sample):
            self.compute()
        else:
            self.clear()

    def edit_uncertainties(self):
        from .uncertainty_dialog import edit_uncertainties
        edit_uncertainties(self)

    def pick_spectra(self):
        blocked = set(range(len(self.a.items))) - self.eligible
        dlg = SpectrumPicker(self.a, blocked, self, control=True)
        if dlg.exec():
            self.indices = dlg.selection
            self.clear()
        dlg.deleteLater()

    def pick_reference(self):
        try:
            channels = list(dict.fromkeys(c for i in self.indices for c in self.a.trace(i)["channels"]))
            dlg = LibraryDialog(self.a.raw, channels or list(self.owner.colors), self, choose=True, initial=self.record)
            dlg.use.setText("Выбрать для проверки")
            if dlg.exec():
                self.record = dlg.selected_record
                self.clear()
            dlg.deleteLater()
        except (ValueError, OSError) as exc:
            self.note.setText(str(exc))

    def compute(self):
        self.clear()
        if not self.calculate.isEnabled():
            return
        try:
            options = {}
            if self.mode == "quality":
                options = dict(indices=self.indices, record=self.record)
            if self.mode == "stability":
                keys = {"visible": self.owner.visible_channels, "one": [self.owner.channel],
                        "all": list(self.a.trace(self.i)["channels"])}
                options = dict(channels=keys[self.channel_set.currentData()], duration=number(self.duration, False))
            self.options = options
            worker = self.a.fork(self.a.settings)
            self.future = _WORKER.submit(worker.analytics, self.i, self.mode, options)
            self.note.setText("Выполняется расчёт…")
            self.calculate.setEnabled(False)
            self.timer.start()
        except ValueError as exc:
            self.note.setText(str(exc))

    def finish(self):
        if not self.future or not self.future.done():
            return
        self.timer.stop()
        self.calculate.setEnabled(True)
        try:
            self.report, self.checkpoint = self.future.result()
            self.note.setText(notation.channels(self.report["note"]))
            self.sheets.clear()
            for title in self.report["sheets"]:
                self.sheets.addItem(title, title)
            self.output.show()
            self.exports.setEnabled(True)
            if self.report["signal"]:
                tr = self.a.trace(self.i)
                bounds = dict(bg=self.a.items[self.i]["bg"], signal=self.report["signal"])
                self.preview.set_data(tr["time"], {c: tr["channels"][c] for c in self.options["channels"]},
                                      self.owner.colors, "Время, с", "CPS", windows=bounds, log=self.owner.log.isChecked())
                self.preview_area.show()
                self.adopt.show()
        except Exception as exc:
            self.note.setText(str(exc))

    def show_sheet(self):
        key = self.sheets.currentData()
        if self.report and key:
            previous = self.grid.model()
            self.grid.setModel(ReportModel(self.report["sheets"][key], self.grid))
            if previous:
                previous.deleteLater()
            self.grid.resizeColumnsToContents()
            widths = [min(440, max(78, self.grid.columnWidth(j))) for j in range(self.grid.model().columnCount())]
            expand = None
            if key == "Условия":
                expand = (1,)
            elif key == "Концентрации":
                # Keep the uncertainty caveats readable even on small displays.
                for j, width in enumerate((62, 80, 48, 132, 74, 74, 63)):
                    widths[j] = max(width, min(160, self.grid.sizeHintForColumn(j)+8))
                expand = (7,)
            columns(self.grid, f"analytics.{self.mode}.{key}", widths, expand, measured=True)
            self.grid.verticalHeader().setSectionResizeMode(
                QHeaderView.ResizeToContents if expand or key == "Устойчивость" else QHeaderView.Interactive)

    def apply_window(self):
        w = self.owner
        if w.a is not self.a or not self.report or not self.report["signal"]:
            self.note.setText("Исходные данные изменились. Повторите расчёт.")
            return
        try:
            w.shell.intervals(self.i, self.a.items[self.i]["bg"], self.report["signal"])
        except ValueError as exc:
            self.note.setText(str(exc))
            return
        self.accept()
        w.refresh()
        w.open_raw()
        w.inspector.setCurrentIndex(0)
        w.focus_window("signal")

    def export(self, ext):
        from .window import save_file
        if ext == "zip" and self.owner.a is not self.a:
            self.note.setText("Проект изменился. Откройте аналитику заново перед сохранением пакета.")
            return
        suggested = folders.last("export") / f"{self.mode}.{ext}"
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить аналитику", str(suggested),
                                              f"{ext.upper()} (*.{ext})")
        if not path:
            return
        try:
            tables = self.report["sheets"]
            if ext == "csv":
                data = csv_bytes(tables[self.sheets.currentData()])
            else:
                data = xlsx(tables)
                if ext == "zip":
                    files = {"analytics.xlsx": data, "calculation.json": self.checkpoint}
                    data = package(self.owner.session.history, files, dict(mode=self.mode, index=self.i, **self.options))
            save_file(path, data)
            folders.remember("export", path)
            self.note.setText("Сохранено · " + path)
        except (ValueError, OSError) as exc:
            self.note.setText(str(exc))

    def done(self, result):
        self.timer.stop()
        if self.future:
            self.future.cancel()
        super().done(result)
