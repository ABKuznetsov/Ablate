"""Run a signed analysis on an explicit channel selection."""
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer
from PySide6.QtWidgets import QAbstractItemView, QCheckBox, QFileDialog, QLineEdit, QListWidget, QListWidgetItem, QTableView

from laicp import extensions, folders, sci_analysis, sci_contracts, gases
from .columns import columns
from .controls import button, combo, label, lay, row, shown
from .core_dialog import _WORKER
from .dialogs import Dialog
from laicp.language import tr
from laicp.notation import isotope, species, channels, plain, ion_hint, isotope_hint
from .panels import split


class _Results(QAbstractTableModel):
    def __init__(self, rows):
        super().__init__()
        self.rows = rows

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)-1

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows[0])

    def headerData(self, i, orientation, role):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return tr(channels(self.rows[0][i]))

    def data(self, idx, role):
        if idx.isValid() and role in (Qt.DisplayRole, Qt.ToolTipRole):
            v = self.rows[idx.row()+1][idx.column()]
            if type(v) is str:
                if self.rows[0][idx.column()] == "Возможный ион":
                    return species(v)
                return tr(isotope(v))
            return shown(v, 12 if role == Qt.ToolTipRole else 7)


class AnalysisPlugin(Dialog):
    def __init__(self, owner, name, method):
        super().__init__(owner, layout_key="sci.analysis." + method)
        self.owner, self.name, self.method = owner, name, method
        self.manager = extensions.controller()
        self.a, self.index = owner.a, owner.index
        self.future = self.proposal = self.model = None
        self.timer = QTimer(self, interval=60)
        self.timer.timeout.connect(self.finish)
        title, scope, _ = sci_contracts.CONTRACTS[method]
        self.setWindowTitle(tr(title))
        self.resize(960, 600)
        col = lay(self, 15, 9, True)
        obj = self.manager.host.scientific.get(name)
        if not obj or obj.manifest["method"] != method:
            col.addWidget(label("Плагин изменился. Откройте центр плагинов."))
            return
        batch = scope in sci_contracts.BATCH
        col.addWidget(label(obj.manifest["title"] + "  ·  " + obj.version, "heading", True))
        col.addWidget(label(obj.manifest["passport"]["purpose"], "sub", True))
        target = tr("Вся серия") if batch else self.a.items[self.index]["name"]
        col.addWidget(label(tr(sci_contracts.SCOPES[scope]) + "  ·  " + target, "teal", True))
        left = lay(vertical=True)
        self.keys = QListWidget()
        self.keys.setAlternatingRowColors(True)
        keys = owner.colors if batch else self.a.trace(self.index)["channels"]
        for key in keys:
            item = QListWidgetItem(isotope(key), self.keys)
            item.setData(Qt.UserRole, key)
            item.setToolTip(isotope_hint(key, getattr(owner, "ui_language", "ru")))
            item.setCheckState(Qt.Unchecked if key in owner.hidden else Qt.Checked)
        left.addWidget(self.keys, 1)
        left.addWidget(row(button("Все", lambda: self.select(Qt.Checked)),
                           button("Снять выбор", lambda: self.select(Qt.Unchecked))))
        self.grid = QTableView()
        self.grid.setAlternatingRowColors(True)
        self.grid.setShowGrid(False)
        self.grid.verticalHeader().hide()
        self.grid.setSelectionBehavior(QAbstractItemView.SelectRows)
        if method == "overlap":
            self.search = QLineEdit()
            self.search.setClearButtonEnabled(True)
            self.search.setPlaceholderText(tr("Канал или ион"))
            self.kind = combo({"": tr("Все помехи"), **{k: tr(v) for k, v in sci_contracts.KINDS.items()}})
            self.with_monitor = QCheckBox(tr("Монитор выбран"))
            self.count = label("", "sub")
            right = lay(vertical=True)
            right.addWidget(row(self.search, self.kind, self.with_monitor, self.count))
            gas_options = gases.filters(self.a.settings)
            self.gas = None
            if gas_options:
                self.gas = combo({"": tr("Все ионы"), **gas_options})
                self.gas.currentIndexChanged.connect(self.filter_rows)
                right.addWidget(row(tr("Газы серии"), self.gas,
                                    label(tr("Фильтр по элементу в формуле иона"), "sub"), None))
            right.addWidget(self.grid, 1)
            self.ion_info = label("", "teal", True)
            right.addWidget(self.ion_info)
            self.kind.currentIndexChanged.connect(self.filter_rows)
            self.search.textChanged.connect(self.filter_rows)
            self.with_monitor.toggled.connect(self.filter_rows)
        else:
            right = self.grid
        col.addWidget(split("scientific.analysis", [left, right], [185, 738], stretch=1), 1)
        self.note = label("", "sub", True)
        col.addWidget(self.note)
        self.run = button("Рассчитать", self.calculate, "primary")
        self.save = button("Экспорт расчёта…", self.export)
        self.apply = button("Применить интервалы", self.commit)
        self.apply.setVisible(method == "intervals")
        self.compare = button("Вычесть вклад…", self.compare_overlap)
        self.compare.setVisible(method == "overlap")
        self.grid.setSelectionMode(QAbstractItemView.SingleSelection)
        col.addWidget(row(self.run, self.save, None, self.compare, self.apply, button("Закрыть", self.reject)))
        self.keys.itemChanged.connect(self.clear)
        self.clear()

    def select(self, state):
        for i in range(self.keys.count()):
            self.keys.item(i).setCheckState(state)

    def clear(self):
        self.grid.setModel(None)
        self.proposal = self.model = None
        self.compare.setEnabled(False)
        self.apply.setEnabled(False)
        self.save.setEnabled(False)
        if self.method == "overlap":
            self.count.clear()
            self.ion_info.clear()
            self.save.setToolTip(tr("Экспортирует все строки расчёта независимо от фильтра."))
        self.note.setToolTip("")
        self.note.setText(tr("Только обозначения изотопов") if self.method == "overlap"
                          else tr("Метод получит только отмеченные каналы. Результат откроется для проверки."))

    def calculate(self):
        if self.future:
            return
        self.clear()
        keys = [self.keys.item(i).data(Qt.UserRole) for i in range(self.keys.count())
                if self.keys.item(i).checkState() == Qt.Checked]
        if not keys:
            self.note.setText(tr("Выберите каналы для расчёта."))
            return
        self.keys.parentWidget().setEnabled(False)
        self.run.setEnabled(False)
        self.note.setText(tr("Выполняется расчёт…"))
        self.future = _WORKER.submit(sci_analysis.preview, self.manager, self.a, self.index, self.name,
                                     self.method, keys, menu=True)
        self.timer.start()

    def finish(self):
        if not self.future.done():
            return
        self.timer.stop()
        job, self.future = self.future, None
        self.keys.parentWidget().setEnabled(True)
        self.run.setEnabled(True)
        try:
            self.proposal = job.result()
            self.model = _Results(self.proposal.rows)
            self.grid.setModel(self.model)
            widths = [80, 146, 136, 125, 141] if self.method == "overlap" else [148] * self.model.columnCount()
            columns(self.grid, "scientific." + self.method, widths)
            can = self.manager.center.allowed
            self.save.setEnabled(can(self.name, "export.csv"))
            self.apply.setEnabled(self.method == "intervals" and can(self.name, "project.apply"))
            notes = self.proposal.meta["diagnostics"]
            self.note.setText(tr("Предварительные результаты") + "  ·  " + tr("Строк") +
                              f"  {self.model.rowCount()}   " + " · ".join(notes)[:360])
            if self.method == "overlap":
                self.grid.selectionModel().currentRowChanged.connect(self.show_ion)
                self.filter_rows()
                self.note.setText(tr("Совпадение по номинальному m/z не доказывает помеху. Выберите строку для проверки вклада.")
                                  if self.proposal.result else tr("Для выбранных каналов в справочнике совпадений нет."))
                if notes:
                    warning = [s for s in notes if s != "Nominal m/z only. No intensities used or corrected. The list is not exhaustive."]
                    if warning:
                        self.note.setText(self.note.text() + "  ·  " + " · ".join(warning)[:360])
            self.note.setToolTip("\n".join(notes))
        except Exception as exc:
            self.note.setText(tr(str(exc)))

    def filter_rows(self, *_):
        if not self.proposal:
            return
        word = plain(self.search.text().strip()).casefold()
        kind = self.kind.currentData()
        element = self.gas.currentData() if self.gas is not None else ""
        selected = {self.keys.item(i).data(Qt.UserRole) for i in range(self.keys.count())
                    if self.keys.item(i).checkState() == Qt.Checked}
        matches = []
        for i, risk in enumerate(self.proposal.result):
            text = " ".join((risk["channel"], risk["species"], risk["monitor"] or "",
                             plain(species(risk["species"])), plain(isotope(risk["channel"])),
                             isotope(risk["channel"]).translate(str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹","0123456789"))))
            show = (word in text.casefold() and (not kind or kind == risk["kind"])
                    and gases.matches(risk["species"], element)
                    and (not self.with_monitor.isChecked() or risk["monitor"] in selected))
            self.grid.setRowHidden(i, not show)
            if show:
                matches.append(i)
        self.count.setText(f"{len(matches)} / {len(self.proposal.result)}")
        self.compare.setEnabled(bool(matches))
        if matches and self.grid.currentIndex().row() not in matches:
            self.grid.selectRow(matches[0])
        self.show_ion()

    def show_ion(self, *_):
        idx = self.grid.currentIndex()
        if not self.proposal or not idx.isValid() or self.grid.isRowHidden(idx.row()):
            self.ion_info.clear()
            return
        risk = self.proposal.result[idx.row()]
        info = ion_hint(risk["species"], getattr(self.owner, "ui_language", "ru"))
        self.ion_info.setText(isotope(risk["channel"]) + "   ←   " + info)

    def authorize_export(self):
        sci_analysis.authorize(self.manager, self.proposal, self.owner.a, "export.csv")

    def compare_overlap(self):
        from .overlap_dialog import OverlapCorrection
        if (not self.proposal or self.method != "overlap" or not self.grid.currentIndex().isValid()
                or self.grid.isRowHidden(self.grid.currentIndex().row())):
            return
        try:
            sci_analysis.authorize(self.manager, self.proposal, self.owner.a, "ui.menu")
            finding = self.proposal.result[self.grid.currentIndex().row()]
            dlg = OverlapCorrection(self, self.a, self.index, finding,
                                    can_export=self.manager.center.allowed(self.name, "export.csv"))
            dlg.exec()
            dlg.deleteLater()
        except (ValueError, OSError) as exc:
            self.note.setText(tr(str(exc)))

    def commit(self):
        try:
            sci_analysis.apply_intervals(self.manager, self.proposal, self.owner.session)
        except (ValueError, OSError) as exc:
            self.note.setText(tr(str(exc)))
            return
        self.owner.refresh()
        self.accept()

    def export(self):
        from .window import save_file
        suggested = folders.last("export") / (self.name + ".zip")
        path, _ = QFileDialog.getSaveFileName(self, tr("Экспорт расчёта"), str(suggested), "ZIP (*.zip)")
        if not path:
            return
        try:
            if not path.lower().endswith(".zip"):
                path += ".zip"
                if Path(path).exists():
                    raise ValueError("Файл уже существует. Выберите полное имя с расширением.")
            save_file(Path(path), sci_analysis.archive(self.manager, self.proposal, self.owner.a,
                                                       "Предварительные результаты"))
            folders.remember("export", path)
            self.note.setText(tr("Сохранено") + " · " + path)
        except (OSError, ValueError) as exc:
            self.note.setText(tr(str(exc)))

    def reject(self):
        if self.future:
            self.timer.stop()
            self.future.cancel()
        super().reject()
