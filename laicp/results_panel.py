"""Series results and links back to the existing single-measurement inspector."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QFileDialog,
                               QStackedWidget, QTableView, QWidget)

from . import folders, language, notation, units
from .controls import button, combo, label, lay, row, shown
from .columns import columns
from .export import csv_bytes
from .quality import eligible_indices
from .result_tools import ResultProxy, ResultTools, copy_rows
from .series_results import VIEWS, display_rows, marked_rows
from .workbook import xlsx


_WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ablate-results")


def _compute(a, view, options):
    data, checkpoint = a.batch("series_sheet", 0, None, 0, view=view, options=options)
    return json.loads(data), checkpoint


class _Grid(QAbstractTableModel):
    def __init__(self, report, statuses, parent):
        super().__init__(parent)
        self.report, self.statuses = report, statuses
        self.rows = display_rows(report)
        self.headers = [*self.rows[0], "Проверка измерений"]

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows) - 1

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, i, orientation, role):
        if role == Qt.DisplayRole:
            if orientation == Qt.Horizontal:
                return language.tr(notation.channels(self.headers[i]))
            return str(i + 1)

    def data(self, index, role):
        if not index.isValid() or role not in (Qt.DisplayRole, Qt.ToolTipRole, Qt.TextAlignmentRole, Qt.UserRole):
            return None
        n, col = index.row(), index.column()
        if role == Qt.ToolTipRole and col == 1 and self.report.get("coverage"):
            from .review import coverage_text
            detail = self.report["coverage"].get(str(self.report["ids"][n][0]))
            if detail:
                return self.rows[n+1][col] + "\n" + language.tr(notation.channels(coverage_text(detail)))
        if col == len(self.headers) - 1:
            val = " · ".join(dict.fromkeys(self.statuses[i] for i in self.report["ids"][n]))
        else:
            val = self.rows[n + 1][col]
        if role == Qt.UserRole:
            return val
        if role == Qt.TextAlignmentRole:
            if type(val) in (float, int):
                return Qt.AlignRight | Qt.AlignVCenter
            return None
        if role == Qt.ToolTipRole:
            note = self.report.get("cell_notes", {}).get(f"{n}-{col}")
            if note:
                value = str(val) if val is not None else language.tr(self.report["missing"].get(f"{n}-{col}", "—"))
                return self.headerData(col, Qt.Horizontal, Qt.DisplayRole) + "  " + value + "\n" + language.tr(note)
        if val is None:
            reason = self.report.get("missing", {}).get(f"{n}-{col}")
            if reason:
                return language.tr(reason)
            return "—"
        if isinstance(val, float) and role == Qt.DisplayRole:
            return shown(val, 6)
        if self.headers[col] in ("Канал", "ВС", "Канал отношения", "Заданные значения",
                                 "Требуемые аналиты", "Без расчёта", "Замечания к расчёту"):
            val = notation.channels(str(val))
        if self.headers[col] in ("Проверка измерений", "Роль", "Тип", "Статус", "Примечание", "Выдача", "Применено",
                                  "Полнота расчёта", "Замечания к расчёту",
                                  "Предупреждение", "Вклады", "Тип измерения", "Источник ppm",
                                  "Выбран для калибровки", "Условия для u"):
            return language.tr(str(val))
        return str(val)


class ResultsPanel(QWidget):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.a = self.report = self.future = self.checkpoint = None
        self.cache = {}
        self.indices = []
        self._return_cell = None
        self.group = []
        self.record = None
        self.timer = QTimer(self, interval=40)
        self.timer.timeout.connect(self._finish)
        col = lay(self, 0, 8, True)
        self.views = combo(VIEWS, "ppm")
        self.views.setAccessibleName("Лист результатов")
        self.status = label("", "teal", True)
        self.unit_box = combo(units.UNITS, getattr(owner, "unit", "ppm"))
        self.unit_box.setMaximumWidth(110)
        self.unit_box.setAccessibleName("Единицы концентрации")
        self.unit_box.activated.connect(lambda: owner.change_unit(self.unit_box.currentData()))
        self.review_bg = button("", self.review_background, symbol="warning")
        self.review_bg.setProperty("keepText", True)
        self.review_bg.hide()
        col.addWidget(row(self.views, self.unit_box, self.status, self.review_bg))
        self.stack = QStackedWidget()
        col.addWidget(self.stack, 1)
        page = QWidget()
        self.stack.addWidget(page)
        box = lay(page, 0, 7, True)
        self.pick = button("Выбрать измерения…", self.pick_spectra)
        self.card = button("Карточка эталона…", self.pick_card)
        self.repeat = QCheckBox("Повторяемость")
        self.qc = row(self.pick, self.card, None, self.repeat)
        box.addWidget(self.qc)
        self.pairs = QCheckBox("Показать расчёт по парам стандартов")
        box.addWidget(self.pairs)
        self.hint = label("", "sub", True)
        box.addWidget(self.hint)
        self.grid = QTableView()
        self.grid.setAlternatingRowColors(True)
        self.grid.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        self.grid.setSortingEnabled(True)
        self.grid.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.grid.horizontalHeader().setResizeContentsPrecision(60)
        self.grid.horizontalHeader().setMinimumSectionSize(46)
        self.grid.verticalHeader().hide()
        self.grid.doubleClicked.connect(self._open)
        box.addWidget(self.grid, 1)
        self.note = label("", "sub", True)
        box.addWidget(self.note)
        self.group_button = button("Сводка выделенных…", self.group_selected)
        self.group_button.setToolTip("Выделите повторы одного образца. Точки и профили будут рассчитаны отдельно.")
        self.reset = button("Все образцы", self.all_samples)
        self.copy = button("Копировать лист", lambda: self.export("copy"), "flat", "copy")
        self.csv = button("CSV…", lambda: self.export("csv"))
        self.excel = button("Excel…", lambda: self.export("xlsx"), "primary", "download")
        self.origin = button("OriginPro…", self.export_origin)
        self.exports = row(self.copy, self.csv, self.origin, self.excel)
        box.addWidget(row(self.group_button, self.reset, None, self.exports))
        self.tools = ResultTools(self)
        col.insertWidget(1, self.tools.bar)
        self.repeat.toggled.connect(self.refresh)
        self.pairs.toggled.connect(self.refresh)
        self.views.currentIndexChanged.connect(self.refresh)
        self.exports.setEnabled(False)

    @property
    def view(self):
        return self.views.currentData()

    def attach_details(self, container):
        self.stack.addWidget(container)
        self.views.addItem("Выбранное измерение", "measurement")
        if hasattr(self.owner, "table"):
            self.tools.attach(self.owner.table)

    def set_view(self, key):
        i = self.views.findData(key)
        if i >= 0:
            self.views.setCurrentIndex(i)

    def show_details(self):
        self.set_view("measurement")

    def target(self, index):
        source = self.grid.model().mapToSource(index)
        r, c = source.row(), source.column()
        members = self.report["ids"][r]
        headers = self.report["rows"][0]
        channel = None
        if self.view in ("ppm", "net") and 4 <= c < len(headers)-1:
            channel = headers[c].split(",")[0]
        elif "Канал" in headers:
            channel = self.report["rows"][r+1][headers.index("Канал")]
        return (members[0] if len(members) == 1 else None), channel

    def _open(self, index):
        if self._current():
            member, channel = self.target(index)
            if member is not None:
                if hasattr(self.owner, "open_measurement"):
                    record = getattr(getattr(self.owner, "nav", None), "record_cell", None)
                    if record:
                        record(self.capture_cell(index))
                    self.owner.open_measurement(member, channel)
                else:
                    self.owner.select_region(member)
                    self.show_details()

    def capture_cell(self, index):
        """Store a source row, never a sorted proxy index or a Qt object."""
        proxy = self.grid.model()
        member, channel = self.target(index)
        return dict(view=self.view, row=proxy.mapToSource(index).row(), column=index.column(),
                    member=member, channel=channel, series=id(self.a.raw),
                    trace=self.a.items[member]["trace"] if member is not None else None,
                    sort=proxy.sortColumn(), descending=proxy.sortOrder() == Qt.DescendingOrder,
                    filter=self.tools.search.text(), field=self.tools.column.currentIndex(),
                    pairs=self.pairs.isChecked(), repeat=self.repeat.isChecked(),
                    group=self.group.copy(), indices=self.indices.copy(), record=self.record)

    def restore_cell(self, state):
        if not state or state["series"] != id(self.owner.a.raw):
            return
        self._return_cell = None
        with QSignalBlocker(self.views), QSignalBlocker(self.pairs), QSignalBlocker(self.repeat):
            self.set_view(state["view"])
            self.pairs.setChecked(state["pairs"])
            self.repeat.setChecked(state["repeat"])
            self.group, self.indices, self.record = state["group"].copy(), state["indices"].copy(), state["record"]
        self.refresh()
        self._return_cell = state
        if not self.future:
            self._restore_ready()

    def _restore_ready(self):
        state, self._return_cell = self._return_cell, None
        proxy = self.grid.model()
        if not state or not proxy or state["view"] != self.view or state["series"] != id(self.a.raw):
            return
        with QSignalBlocker(self.tools.search), QSignalBlocker(self.tools.column):
            self.tools.search.setText(state["filter"])
            self.tools.column.setCurrentIndex(state["field"])
        self.tools.filter()
        self.grid.sortByColumn(state["sort"], Qt.DescendingOrder if state["descending"] else Qt.AscendingOrder)
        source = proxy.sourceModel()
        idx = proxy.mapFromSource(source.index(state["row"], state["column"]))
        if (idx.isValid() and state["member"] is not None
                and self.target(idx) == (state["member"], state["channel"])
                and self.a.items[state["member"]]["trace"] == state["trace"]):
            self.grid.setCurrentIndex(idx)
            self.grid.scrollTo(idx, QAbstractItemView.EnsureVisible)
            self.grid.setFocus()
        else:
            self.note.setText(language.tr("Исходная ячейка недоступна после изменений."))

    def group_selected(self):
        if not self._current():
            return
        self.group = list(dict.fromkeys(self.target(idx)[0] for idx in self.grid.selectedIndexes()))
        if not self.group or any(i in self.a.references or self.a.items[i].get("role", "sample") != "sample"
                                 for i in self.group):
            self.group = []
            self.note.setText("Для сводки выберите только включённые образцы.")
            return
        self.set_view("summary")

    def all_samples(self):
        self.group = []
        self.refresh()

    def pick_spectra(self):
        from .spectrum_picker import SpectrumPicker
        a = self.a
        blocked = set(range(len(a.items))) - set(eligible_indices(a))
        dlg = SpectrumPicker(a, blocked, self, control=True)
        if dlg.exec() and a is self.owner.a:
            self.indices = list(dlg.selection)
            self.refresh()
        dlg.deleteLater()

    def pick_card(self):
        from .library_dialog import LibraryDialog
        a = self.a
        try:
            channels = list(dict.fromkeys(c for i in self.indices for c in a.trace(i)["channels"]))
            dlg = LibraryDialog(a.raw, channels or list(self.owner.colors), self, choose=True, initial=self.record)
            dlg.use.setText("Выбрать для проверки")
            if dlg.exec() and a is self.owner.a:
                self.record = dlg.selected_record
                self.refresh()
            dlg.deleteLater()
        except (OSError, ValueError) as exc:
            self.note.setText(str(exc))

    def _clear(self):
        self.timer.stop()
        self._return_cell = None
        if self.future:
            self.future.cancel()
        self.future = self.report = self.checkpoint = None
        self.exports.setEnabled(False)
        self.group_button.setEnabled(False)
        old = self.grid.model()
        self.grid.setModel(None)
        if old is not None:
            old.deleteLater()
        self.hint.clear()
        self.note.clear()
        self.tools.bar.setEnabled(False)

    def review_background(self):
        from .local_background_dialog import open_background
        open_background(self.owner, from_results=True)

    def refresh(self):
        from .local_background_dialog import affected, background_tip
        a, view = self.owner.a, self.view
        alerts = affected(a, self.owner)
        self.review_bg.setVisible(bool(alerts))
        if alerts:
            self.review_bg.setText(language.tr("Проверить фон") + f" · {len(alerts)}")
            cached = getattr(a, "_rows", None)
            tips = [f"№{i+1}\n" + background_tip(cached[i] if cached is not None else self.owner.rows,
                                                alerts[i], limit=2)
                    for i in list(alerts)[:3]]
            if len(alerts) > 3:
                tips.append("… +" + str(len(alerts)-3) + "  " + language.tr("Откройте измерение для проверки фона."))
            self.review_bg.setToolTip("\n\n".join(tips))
        else:
            self.review_bg.setToolTip("")
        if a is not self.a:
            self._clear()
            self.cache.clear()
            self.a, self.record, self.indices, self.group = a, None, [], []
        self.status.setText(self.owner.result_label() if a.items else "")
        if a.items and view == "measurement" and hasattr(self.owner, "review"):
            from .review import coverage_text
            detail = self.owner.review.details.get(self.owner.index)
            if detail:
                self.status.setText(self.status.text() + "  ·  " + language.tr(coverage_text(detail)))
        self.stack.setCurrentIndex(int(view == "measurement"))
        self.qc.setVisible(view == "quality")
        self.pairs.setVisible(view == "details")
        self.group_button.setVisible(view in ("ppm", "net"))
        self.reset.setVisible(view == "summary" and bool(self.group))
        pending = sum(bool(item.get("unmarked")) for item in a.items)
        self.qc.setEnabled(True)
        if pending:
            ready = [item for item in a.items if item.get("included", True)]
            # Blank runs have whole-record diagnostics even before the first integration.
            if view == "measurement":
                wait = a.items[self.owner.index].get("unmarked")
            else:
                wait = not ready or (view not in ("detection", "limits", "details", "blanks")
                                     and all(item.get("role") == "blank" for item in ready))
            if wait:
                self._clear()
                self.qc.setEnabled(False)
                self.status.setText(language.tr("Сначала задайте фон и сигнал."))
                return
            self.status.setText(self.status.text() + "   ·   " + language.tr("Без разметки") + f" · {pending}")
        if not a.items or view == "measurement":
            self._clear()
            self.tools.bind()
            return
        options = {}
        if view == "quality":
            self.pick.setText(f"Выбрано измерений · {len(self.indices)}" if self.indices else "Выбрать измерения…")
            self.card.setText(self.record["name"][:30] if self.record else "Карточка эталона…")
            if not self.indices or not self.record:
                self._clear()
                self.hint.setText("Выберите отложенные измерения одного материала и независимую проверочную карточку.")
                return
            options = dict(indices=self.indices, record=self.record, repeatability=self.repeat.isChecked())
        elif view == "details":
            options = dict(pairs=self.pairs.isChecked())
        elif view == "summary":
            options = dict(indices=self.group)
        key = (view, json.dumps(options, sort_keys=True))
        if self.future and key == self.key:
            return
        if self.report and key == self.key:
            if self.grid.model():
                self.grid.model().sourceModel().statuses = self._statuses()
                self.grid.viewport().update()
                if self.tools.search.text():
                    self.tools.filter()
            return
        self._clear()
        self.key = key
        if view in self.cache and self.cache[view][0] == key:
            self._show(*self.cache[view][1:])
        else:
            self.note.setText("Расчёт по всей серии…")
            self.future = _WORKER.submit(_compute, a, view, options)
            self.timer.start()

    def _statuses(self):
        from .review import LABELS
        return [LABELS[state] for state in self.owner.review_status()]

    def _finish(self):
        if not self.future or not self.future.done():
            return
        self.timer.stop()
        future, self.future = self.future, None
        if self.a is not self.owner.a:
            self.refresh()
            return
        try:
            report, checkpoint = future.result()
            self.cache[self.view] = self.key, report, checkpoint
            self._show(report, checkpoint)
            if self.view == "ppm" and self.a is self.owner.a:
                self.owner.results_ready(report["calculated"])
                self.refresh()
        except Exception as exc:
            self._clear()
            self.note.setText(str(exc))

    def _show(self, report, checkpoint):
        unit = getattr(self.owner, "unit", "ppm")
        if unit != "ppm":
            report = dict(report, rows=units.headers_and_rows(report["rows"], unit),
                          note=report["note"].replace("ppm", units.title(unit)))
        self.report, self.checkpoint = report, checkpoint
        hint = language.tr(notation.channels(report["note"]))
        if report.get("coverage"):
            details = report["coverage"].values()
            total = sum(len(d["required"]) for d in details)
            done = total - sum(len(d["missing"]) for d in details)
            if total:
                hint = language.tr("Каналов рассчитано") + f"  {done}/{total}   ·   " + hint
        self.hint.setText(hint)
        if len(report["rows"]) < 2:
            self.note.setText("На листе нет данных для экспорта.")
            return
        model = ResultProxy(self.grid)
        model.setSourceModel(_Grid(report, self._statuses(), model))
        old = self.grid.model()
        self.grid.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        self.grid.setModel(model)
        if old is not None:
            old.deleteLater()
        self.grid.resizeColumnsToContents()
        key = self.view
        if key == "details" and self.pairs.isChecked():
            key += ".pairs"
        if key == "quality" and self.repeat.isChecked():
            key += ".repeatability"
        widths = [min(self.grid.columnWidth(i) + 10, 480) for i in range(model.columnCount())]
        columns(self.grid, "results." + key, widths, measured=True)
        self.note.setText(f"Строк · {model.rowCount()}")
        self.exports.setEnabled(True)
        self.group_button.setEnabled(True)
        self.tools.bind()
        self._restore_ready()

    def _current(self):
        if self.a is not self.owner.a:
            self.refresh()
            self.note.setText("Проект изменился. Дождитесь нового расчёта.")
            return False
        return bool(self.report and self.exports.isEnabled())

    def export_origin(self):
        if self._current():
            from .origin_dialog import open_export
            rows = marked_rows(self.report, self._statuses(), self.owner.result_label(),
                               self.a.settings["name"], self.a.raw.get("demo"))
            open_export(self.owner, list(rows))

    def export(self, kind):
        if not self._current():
            return
        a, report, view = self.a, self.report, self.view
        label = self.owner.result_label()
        statuses = self._statuses()
        if not self.owner.confirm_export():
            return
        if kind != "copy":
            dest = folders.last("export") / f"results-{view}.{kind}"
            name, _ = QFileDialog.getSaveFileName(self, "Сохранить лист", str(dest),
                                                  f"{kind.upper()} (*.{kind})")
            if not name:
                return
        if (a is not self.owner.a or report is not self.report or label != self.owner.result_label()
                or statuses != self._statuses()):
            self.refresh()
            self.note.setText("Проект изменился. Повторите экспорт.")
            return
        try:
            rows = marked_rows(report, statuses, label, a.settings["name"], a.raw.get("demo"))
            if kind == "copy":
                copy_rows(rows)
                self.note.setText("Лист скопирован.")
            else:
                from .window import save_file
                path = Path(name)
                if path.suffix.casefold() != "." + kind:
                    path = Path(name + "." + kind)
                    if path.exists():
                        raise ValueError("Файл уже существует. Выберите полное имя с расширением.")
                title = VIEWS[view].replace("ppm", units.title(getattr(self.owner, "unit", "ppm"))).replace("/", "-")
                data = xlsx({title: rows}) if kind == "xlsx" else csv_bytes(rows)
                save_file(path, data)
                folders.remember("export", path)
                self.note.setText("Сохранено · " + str(path))
        except (ValueError, OSError) as exc:
            self.note.setText(str(exc))
