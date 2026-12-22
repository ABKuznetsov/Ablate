"""Modeless region list sharing the active analysis and its undo history."""
from PySide6.QtCore import Qt, QSignalBlocker, Signal
from PySide6.QtWidgets import QAbstractItemView, QLineEdit, QTableWidgetItem, QWidget

from .controls import button, combo, label, lay, row, table
from laicp.shell import KINDS, ROLES
from laicp.notation import channels, plain


class Regions(QWidget):
    selected = Signal(int)
    included = Signal(list, bool)

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.unit = None
        self.analysis = None
        self.records = []
        self.current = -1
        self.setMinimumHeight(155)
        col = lay(self, 5, 5, True)
        self.count = label("", "teal")
        self.find = QLineEdit(placeholderText="Найти область")
        self.find.setClearButtonEnabled(True)
        self.find.setMaximumWidth(195)
        self.filter = combo({"all": "Все области", "sample": "Образцы", "reference": "Стандарты",
                             "blank": "Холостые", "comparison": "Образцы сравнения", "spot": "Точки", "profile": "Профили",
                             "auto": "Проверить", "excluded": "Вне сводки"})
        self.find.textChanged.connect(self.filter_rows)
        self.filter.currentIndexChanged.connect(self.filter_rows)
        col.addWidget(row(label("Области", "heading"), self.count, None, self.find, self.filter,
                          button("", lambda: owner.regions_b.setChecked(False), "tiny", "close", "Скрыть панель")))
        self.grid = table(["В сводке", "Область", "Роль", "Тип", "Фон, с", "Сигнал, с", "Δt, с", "N", "Проверка",
                           "Эталон", "ВС, ppm"], "regions", (81, 135, 91, 82, 114, 114, 75, 58, 103, 128, 122),
                          (1, 2, 3, 4, 5, 8, 9, 10))
        self.grid.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.grid.setWordWrap(False)
        self.grid.setStyleSheet("QTableWidget::item { padding: 0 6px }")
        self.grid.setMinimumHeight(70)
        self.grid.horizontalHeaderItem(6).setToolTip("Время между первым и последним отсчётом сигнала")
        self.grid.horizontalHeaderItem(7).setToolTip("Число отсчётов сигнала")
        self.grid.currentCellChanged.connect(self.change_row)
        self.grid.itemChanged.connect(self.change_inclusion)
        self.grid.cellDoubleClicked.connect(lambda r, c: owner.rename() if c == 1 else
                                          owner.bind_standards() if c in (9, 10) else None)
        col.addWidget(self.grid, 1)
        self.add = button("Участок записи", owner.duplicate, "flat", "plus",
                          "Добавить отдельный расчёт для другого участка этой же записи")
        self.remove = button("", owner.remove, "tiny", "trash", "Убрать область из серии · Ctrl+Z для отмены")
        self.integrate = button("Интегрирование…", owner.integration, "flat", "cal", "Интегрирование серии · Ctrl+G")
        col.addWidget(row(self.add, self.remove, self.integrate, None,
                          button("Включить", lambda: self.batch(True), "flat", hint="Включить видимые строки в сводку"),
                          button("Исключить", lambda: self.batch(False), "flat", hint="Исключить видимые строки из сводки")))

    def reset_filters(self):
        self.find.clear()
        self.filter.setCurrentIndex(0)

    def sync(self, shell, index):
        self.current = index
        grid = self.grid
        with QSignalBlocker(grid):
            unit = getattr(self.owner, "unit", "ppm")
            if self.analysis is not shell.session.analysis or self.unit != unit:
                from laicp import units, calibration
                self.unit = unit
                grid.horizontalHeaderItem(10).setText("ВС, " + units.title(unit))
                self.analysis = shell.session.analysis
                self.records = shell.regions()
                grid.setRowCount(len(self.records))
                for i, r in enumerate(self.records):
                    if unit != "ppm" and r["internal"]:
                        r["internal"] = ", ".join(f"{c} {units.convert(calibration.internal_value(self.analysis, i, c), unit) or '—'}"
                                                  for c in calibration.selected_internals(self.analysis, i))
                    def span(key):
                        pair = r[key]
                        return "—" if pair is None else f"{pair[0]:.2f} – {pair[1]:.2f}"
                    pending = self.analysis.items[i].get("unmarked")
                    status = "Без разметки" if pending else "Целиком" if r["role"] == "blank" else "Авто" if r["auto"] else "Задано"
                    if self.analysis.items[i].get("blank_range"):
                        status = "Задано"
                    role = "Образец сравнения" if self.analysis.items[i].get("comparison") else ROLES[r["role"]]
                    values = ["", r["name"], role, KINDS[r["kind"]], span("bg"), span("signal"),
                              f"{r['duration']:.5g}" if r["signal"] else "—", str(r["count"]) if r["signal"] else "—",
                              status, r["external"] or "—", channels(r["internal"] or "—")]
                    for j, text in enumerate(values):
                        cell = QTableWidgetItem(text)
                        cell.setToolTip(f"{r['source']}   ·   {r['name']}")
                        if j in (4, 5):
                            pair = r["bg" if j == 4 else "signal"]
                            if pair:
                                cell.setToolTip(f"{pair[0]:.12g} – {pair[1]:.12g} с")
                        if j in (9, 10):
                            cell.setToolTip(text + "\nДвойной щелчок открывает привязку эталонов")
                        if j == 0:
                            cell.setCheckState(Qt.CheckState.Checked if r["included"] else Qt.CheckState.Unchecked)
                            if pending:
                                cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
                                cell.setToolTip("Сначала задайте фон и сигнал.")
                            elif r["standard"]:
                                cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
                                cell.setToolTip("Выбранный эталон участвует в калибровке")
                        if j == 8 and r["auto"]:
                            font = cell.font()
                            font.setBold(True)
                            cell.setFont(font)
                            cell.setToolTip("Сначала задайте фон и сигнал." if pending else
                                            "Границы предложены автоматически. Проверьте их на графике.")
                        grid.setItem(i, j, cell)
                self.filter_rows()
            grid.setCurrentCell(index, 1)
            if not grid.isRowHidden(index):
                grid.scrollToItem(grid.item(index, 1))
        self.integrate.setEnabled(self.records[index]["role"] != "blank")
        self.add.setEnabled(self.integrate.isEnabled() and not self.analysis.items[index].get("unmarked"))
        self.remove.setEnabled(len(self.records) > 1)

    def filter_rows(self):
        key = self.filter.currentData()
        search = self.find.text().casefold().strip()
        n = 0
        with QSignalBlocker(self.grid):
            for i, item in enumerate(self.records):
                role = "comparison" if self.analysis.items[i].get("comparison") else item["role"]
                match = key in ("all", role, item["kind"]) or (
                    key == "auto" and item["auto"] or key == "excluded" and not item["included"])
                keep = match and (search in (item["name"] + " " + item["source"]).casefold()
                                  or plain(self.find.text().strip()).casefold() in (item["internal"] or "").casefold())
                self.grid.setRowHidden(i, not keep)
                n += int(keep)
        self.count.setText(f"{n} из {len(self.records)}")

    def change_row(self, i, *_):
        if i >= 0 and i != self.current:
            self.selected.emit(i)

    def change_inclusion(self, cell):
        if cell.column() == 0:
            self.included.emit([cell.row()], cell.checkState() == Qt.CheckState.Checked)

    def batch(self, enabled):
        indices = [i for i, r in enumerate(self.records)
                   if not self.grid.isRowHidden(i) and not r["standard"] and r["included"] != enabled]
        if indices:
            self.included.emit(indices, enabled)
