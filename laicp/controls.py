"""Qt controls shared by the workbench, import and calibration dialogs."""
import csv
from decimal import Decimal, DecimalException, localcontext
from math import isfinite
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QSize, QSignalBlocker, QItemSelection, QItemSelectionModel
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QInputDialog,
    QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget, QTabWidget, QListWidget, QListWidgetItem,
)

from .dialogs import Dialog
from . import calibration, folders, internal_import, units, standards_workflow
from .language import tr
from .notation import formula, shown
from .panels import split
from .columns import columns
from .style import isotope, set_symbol


def label(text="", name="", wrap=False):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def button(text, fn, name="", symbol=None, hint=""):
    w = QPushButton(text)
    w.setAutoDefault(False)
    w.setObjectName(name)
    if symbol:
        set_symbol(w, symbol)
        w.setIconSize(QSize(17, 17))
    if hint:
        w.setToolTip(hint)
        w.setAccessibleName(hint)
    w.clicked.connect(lambda: fn())
    return w


def lay(widget=None, margin=0, spacing=6, vertical=False):
    layout = QVBoxLayout(widget) if vertical else QHBoxLayout(widget)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(spacing)
    return layout


def row(*widgets, spacing=6):
    w = QWidget()
    layout = lay(w, spacing=spacing)
    for child in widgets:
        if child is None:
            layout.addStretch(1)
        elif isinstance(child, str):
            layout.addWidget(label(child))
        else:
            layout.addWidget(child)
    return w


def frame(name="panel"):
    w = QFrame()
    w.setObjectName(name)
    return w


def combo(mapping, current=None):
    box = QComboBox()
    for data, text in mapping.items():
        box.addItem(text, data)
    if current is not None:
        box.setCurrentIndex(box.findData(current))
    return box


def number(field, optional=True):
    s = field.text().strip().replace(",", ".")
    if not s and optional:
        return None
    try:
        v = float(s)
        if isfinite(v):
            return v
    except ValueError:
        pass
    raise ValueError("Введите число. Десятичный разделитель — точка или запятая.")


def table(headers, key="", widths=(), expand=None):
    w = QTableWidget(0, len(headers))
    w.setHorizontalHeaderLabels(headers)
    w.setShowGrid(False)
    w.setAlternatingRowColors(True)
    w.verticalHeader().hide()
    w.verticalHeader().setDefaultSectionSize(28)
    columns(w, key, widths, expand)
    w.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    w.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    return w


def select_rows(grid, rows):
    """Replace a row selection in one operation without triggering cell edits."""
    selection = QItemSelection()
    model = grid.model()
    for r in rows:
        selection.select(model.index(r, 0), model.index(r, grid.columnCount() - 1))
    grid.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)
    if rows:
        grid.setCurrentCell(rows[0], 0, QItemSelectionModel.SelectionFlag.NoUpdate)


def gas_fields(form, settings):
    from . import gases
    boxes = {}
    for key, (title, _) in gases.FIELDS.items():
        current = settings.get("gases", {}).get(key, "")
        boxes[key] = combo(gases.choices(key, tr("Не указан")), current)
        form.addRow(tr(title), boxes[key])
    return boxes


class ImportOptions(Dialog):
    def __init__(self, count, parent, *, archive=False):
        super().__init__(parent)
        self.setWindowTitle("Импорт измерений")
        self.setMinimumWidth(420)
        col = lay(self, 18, 12, True)
        col.addWidget(label(f"Новая серия  ·  файлов {count}", "heading"))
        self.archive = archive
        col.addWidget(label("Импорт проекта Iolite" if archive else
                            "Первая колонка — время, остальные — каналы в CPS. "
                            "Для колонок без единиц принимаются секунды и CPS. "
                            "После импорта выберите фон и сигнал вручную или нажмите «Авто».", "sub", True))
        form = QFormLayout()
        self.kind = combo({"auto": "По меткам point / line", "spot": "Точки", "profile": "Профили"})
        self.laser = QLineEdit(placeholderText="Не задана")
        self.speed = QLineEdit(placeholderText="Не задана")
        self.kind.currentIndexChanged.connect(lambda: self.speed.setEnabled(self.kind.currentData() != "spot"))
        form.addRow("Тип измерений", self.kind)
        self.background = combo({"local": "Локальный", "robust": "Устойчивый по серии",
                                 "poisson": "Редкий счёт · Пуассон", "series": "Окна одного типа",
                                 "linear": "Линейный по окну"})
        if not archive:
            form.addRow("Модель фона", self.background)
        form.addRow("Частота лазера, Гц", self.laser)
        form.addRow("Скорость, мкм/с", self.speed)
        self.gas_boxes = gas_fields(form, {})
        col.addLayout(form)
        col.addWidget(label("Газы серии можно указать позже в параметрах измерения. Они нужны для поиска возможных наложений.", "sub", True))
        col.addWidget(row(None, button("Отмена", self.reject), button("Импортировать", self.accept, "primary")))

    def accept(self):
        try:
            self.options = dict(kind=self.kind.currentData(), laser=number(self.laser),
                                gases={k: box.currentData() for k, box in self.gas_boxes.items()},
                                speed=number(self.speed) if self.speed.isEnabled() else None)
            if not self.archive:
                self.options["background"] = self.background.currentData()
            if any(v is not None and v <= 0 for v in (self.options["speed"], self.options["laser"])):
                raise ValueError("Частота и скорость должны быть положительными.")
            super().accept()
        except ValueError as exc:
            QMessageBox.warning(self, "Параметры", str(exc))


class _Concentration(str):
    """Keep comparisons at full precision. Only the table text is rounded."""
    def __new__(cls, ppm, unit):
        amount = Decimal(str(ppm)) * Decimal(str(units.FACTORS[unit]))
        value = super().__new__(cls, format(amount.normalize(), "f"))
        value.ppm = ppm
        with localcontext(prec=13):
            rounded = amount.normalize()
        value.display = format(rounded, "f" if -5 <= rounded.adjusted() < 13 else "e")
        value.hint = f"{value} {units.title(unit)}"
        if unit != "ppm":
            value.hint += f"  ·  {ppm} ppm"
        return value


def _display_amount(entry):
    return entry.display if isinstance(entry, _Concentration) else entry


def _internal_ppm(entry, unit):
    """Keep the original ppm when redisplaying a cell, and round new input only once."""
    if isinstance(entry, _Concentration):
        return entry.ppm
    if not entry.strip():
        return None
    try:
        amount = Decimal(entry.strip().replace(",", "."))
        if amount.is_finite():
            ppm = float(amount / Decimal(str(units.FACTORS[unit])))
            if 0 < ppm <= 1e15:
                return ppm
    except (DecimalException, OverflowError):
        pass
    raise ValueError("Введите положительное содержание ВС или очистите поле.")


def _internal_units(unit):
    box = combo(units.UNITS, unit)
    box.setAccessibleName("Единицы ввода ВС")
    box.setToolTip("Пересчитать содержания ВС в этом окне. Единицы результатов сохраняются.")
    return box


class Calibration(Dialog):
    """Keep calibration edits together before opening related project settings."""

    def __init__(self, session, i, parent):
        super().__init__(parent)
        self.setWindowTitle("Стандарты")
        self.resize(930, 600)
        self.session, self.i, self.a = session, i, session.analysis
        self.unit = getattr(parent, "unit", "ppm")
        self.unit_name = units.title(self.unit)
        self.internal_unit = self.unit
        self.follow_up = ""
        cal = self.a.cal
        self.channels = list(dict.fromkeys(c for tr in session.raw["traces"] for c in tr["channels"]))
        self.internals = calibration.internals(cal)
        self.values = {}
        for j, item in enumerate(self.a.items):
            amounts = dict(item.get("internal_values", {}))
            if cal["internal"] and item["internal_ppm"] is not None:
                amounts[cal["internal"]] = item["internal_ppm"]
            self.values[j] = {k: _Concentration(v, self.unit) for k, v in amounts.items()}

        refs, self.materials, self.sources, self.comparisons = standards_workflow.draft(self.a)
        self.initial_refs = set(refs)
        self.comparison_mode = False
        self._reviewed_channels = {}
        self.references = list(self.materials)
        self.known = {j: {c: _Concentration(v, self.unit) for c, v in ppm.items()}
                      for j, ppm in refs.items()}

        col = lay(self, 16, 10, True)
        pending = sum(bool(s.get("unmarked")) for s in self.a.items)
        title = label("Стандарты", "sampleTitle")
        if pending:
            col.addWidget(row(title, None, label(tr("Без разметки") + f" · {pending}", "sub")))
        else:
            col.addWidget(title)
        self.tabs = QTabWidget()
        col.addWidget(self.tabs, 1)
        self.external_tab()
        self.internal_tab()
        self.drift_tab()
        self.comparison_page = QWidget()
        self.comparison_layout = lay(self.comparison_page, 12, 10, True)
        self.comparison_only = QCheckBox("Автопривязка проб только к образцам сравнения")
        self.comparison_only.setChecked(cal.get("comparison_only", False))
        self.comparison_only.setToolTip("Ручные привязки сохраняются.")
        self.comparison_only.toggled.connect(self.match_preview)
        self.calculate_comparison = button("Рассчитать по эталонам…", self.comparison_preview)
        self.comparison_layout.addWidget(row(self.calculate_comparison, None, self.comparison_only))
        self.comparison_layout.addWidget(label("Выберите готовый состав из библиотеки или укажите содержание ВС и рассчитайте недостающие значения.", "sub", True))
        self.tabs.addTab(self.comparison_page, "Образцы сравнения")
        self.tabs.currentChanged.connect(self._reference_tab)
        self.note = label("", "flag", True)
        self.note.hide()
        col.addWidget(self.note)
        self.apply_button = button("Применить", self.apply, "primary")
        col.addWidget(row(label("Расчёт по Longerich et al., 1996. Для нескольких пар берётся медиана оценок.", "sub", True),
                          None, button("Отмена", self.reject), self.apply_button))
        self.refresh_references([i] if i in self.references else self.references[:1])
        self.refresh_samples()
        if i in self.comparisons:
            self.tabs.setCurrentWidget(self.comparison_page)
        if pending and not self.candidates:
            self.empty.setText(tr("Сначала задайте фон и сигнал."))
            self.tabs.setEnabled(False)
            self.apply_button.setEnabled(False)
            self.error(tr("Сначала задайте фон и сигнал."))

    def title(self, j):
        return f"№ {j+1}  ·  {self.a.items[j]['name']}"

    def drift_tab(self):
        from .series import DEFAULT_COUNT_POOL

        config = self.a.settings.get("drift", {})
        background = config.get("background", "local")
        methods = {"local": "В своём окне", "linear": "Линейный тренд", "series": "Между окнами одного типа",
                   "robust": "Устойчивый по всей серии", "poisson": "Редкий счёт · Пуассон"}
        page = QWidget()
        self.tabs.addTab(page, "Дрейф")
        body = lay(page, 14, 12, True)
        body.addWidget(label("Сохранённые настройки дрейфа", "heading"))
        card = frame()
        form = QFormLayout(card)
        form.setSpacing(14)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.addRow(label("Модель фона", "sub"), label(methods[background], "heading"))
        if background == "poisson":
            pool = config.get("pool", DEFAULT_COUNT_POOL)
            form.addRow(label("Число фоновых окон", "sub"), label(str(pool) if pool else "Вся серия"))
        for key, title in (("spot", "Чувствительность · точки"), ("profile", "Чувствительность · профили")):
            material = config.get(key, "")
            value = label(material or "Без коррекции", wrap=True)
            value.setProperty("keepText", bool(material))
            form.addRow(label(title, "sub"), value)
        form.addRow(label("Выравнивание точек", "sub"),
                    label("К началу окна" if config.get("level_spots") else "Отключено"))
        body.addWidget(card)
        body.addWidget(label("Для поправки чувствительности используют повторные измерения одного материала. "
                             "Проверьте результаты по каналам в окне коррекции дрейфа.", "sub", True))
        body.addStretch(1)
        self.drift_button = button("Применить и открыть коррекцию дрейфа…",
                                   lambda: self.apply("drift"), "primary")
        body.addWidget(row(None, self.drift_button))

    def reference_title(self, j):
        kind = tr("Профиль" if self.a.items[j]["kind"] == "profile" else "Точка")
        return kind + "  ·  " + self.title(j)

    @staticmethod
    def _panes(key, left, right, sizes):
        cards = []
        for layout in (left, right):
            panel = frame("calibrationPane")
            layout.setContentsMargins(10, 9, 10, 9)
            panel.setLayout(layout)
            cards.append(panel)
        panes = split(key, cards, sizes, stretch=1)
        panes.setHandleWidth(13)
        return panes

    def external_tab(self):
        page = QWidget()
        self.tabs.addTab(page, "Внешние стандарты")
        body = lay(page, 12, 12)
        left = lay(spacing=8, vertical=True)
        self.candidates = {j for j, s in enumerate(self.a.items)
                           if (s.get("unmarked") or s.get("included", True)) and s.get("role") != "blank"}
        self.library_button = button("Из библиотеки…", lambda: self.choose_library())
        self.library_button.setToolTip("Выделите несколько строк с Ctrl или Shift, чтобы назначить общий материал.")
        self.spectra_title = label("Спектры эталонов", "heading")
        left.addWidget(row(self.spectra_title, None, self.library_button))
        self.ref_list = table(["Спектр", "Материал"], "calibration.materials", (193, 148), (0, 1))
        self.ref_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.ref_list.verticalHeader().setDefaultSectionSize(36)
        self.ref_list.itemSelectionChanged.connect(self.update_selection)
        self.ref_list.cellDoubleClicked.connect(lambda r, c: self.choose_library() if c == 0 else None)
        left.addWidget(self.ref_list, 1)
        self.multiple = button("Добавить спектры…", self.add_multiple)
        self.remove_selected = button("Убрать выбранные", self.remove_selection)
        self.comparison_actions = row(self.multiple, None, self.remove_selected)
        self.comparison_actions.hide()
        left.addWidget(self.comparison_actions)
        self.match_kind = QCheckBox("Подбирать эталоны по типу измерения")
        self._match_choice = self.a.cal.get("reference_mode")
        self.match_kind.setChecked(self._match_choice == "kind" or
                                   (self._match_choice is None and not self.a.references))
        self.match_kind.clicked.connect(self._choose_matching)
        left.addWidget(self.match_kind)
        right = lay(spacing=8, vertical=True)
        composition_heading = label("Состав эталонов, " + self.unit_name, "heading")
        composition_heading.setMinimumHeight(self.library_button.sizeHint().height())
        right.addWidget(composition_heading)
        self.grid = self.matrix("calibration.external")
        self.grid.cellChanged.connect(self.record_known)
        right.addWidget(self.grid, 1)
        self.empty = label("", "sub", True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right.addWidget(self.empty, 1)
        right.addWidget(label("Укажите содержание элементов. Оксиды пересчитайте на элементы. "
                              "Оставьте неизвестные значения пустыми.", "sub", True))
        self.external_layout = body
        self.ref_panes = self._panes("calibration.external", left, right, [413, 490])
        body.addWidget(self.ref_panes)

    def _reference_tab(self, index):
        comparison = self.tabs.currentWidget() == self.comparison_page
        if (index != 0 and not comparison) or self.comparison_mode == comparison:
            return
        self.comparison_mode = comparison
        target = self.comparison_layout if comparison else self.external_layout
        target.addWidget(self.ref_panes, 1)
        self.ref_panes.show()
        self.comparison_actions.setVisible(comparison)
        self.spectra_title.setText(tr("Образцы сравнения" if comparison else "Спектры эталонов"))
        self._show_group([self.i])

    def _show_group(self, selected):
        active = []
        for r, j in enumerate(self.references):
            hide = (j in self.comparisons) != self.comparison_mode
            self.ref_list.setRowHidden(r, hide)
            if not hide:
                active.append(r)
        self.grid.setVisible(bool(active))
        self.empty.setText(tr("Добавьте спектры образцов сравнения." if self.comparison_mode else
                              "В дереве измерений выберите «Переместить в → Внешние стандарты»."))
        self.empty.setVisible(not active)
        self.ref_list.clearSelection()
        chosen = [r for r in active if self.references[r] in selected]
        select_rows(self.ref_list, chosen or (active[:1] if selected else []))
        self.update_selection()
        self._show_compositions()

    def _show_compositions(self):
        for col, group in enumerate(self.groups, 1):
            self.grid.setColumnHidden(col, all((j in self.comparisons) != self.comparison_mode for j in group))

    def internal_tab(self):
        page = QWidget()
        self.tabs.addTab(page, "Внутренние стандарты")
        body = lay(page, 12, 12)
        left = lay(spacing=8, vertical=True)
        left.addWidget(label("Каналы", "heading"))
        self.internal = QListWidget()
        self.internal.setAlternatingRowColors(True)
        self.internal.setMinimumWidth(128)
        for c in self.channels:
            item = QListWidgetItem(isotope(c))
            item.setData(Qt.ItemDataRole.UserRole, c)
            item.setSizeHint(QSize(90, 29))
            item.setCheckState(Qt.CheckState.Checked if c in self.internals else Qt.CheckState.Unchecked)
            self.internal.addItem(item)
        self.internal.itemChanged.connect(self.toggle_internal)
        left.addWidget(self.internal)
        right = lay(spacing=8, vertical=True)
        self.import_button = button("Импорт ВС…", self.import_values)
        self.import_button.setToolTip("CSV, TSV или XLSX. Первый столбец — имя пробы, остальные — коды ВС "
                                      "в выбранных единицах или формулы оксидов в мас. %.")
        self.unit_box = _internal_units(self.internal_unit)
        self.unit_box.currentIndexChanged.connect(self.change_internal_unit)
        heading = row(label("Содержание ВС в пробах", "heading", True), self.unit_box, self.import_button)
        heading.layout().setStretch(0, 1)
        right.addWidget(heading)
        self.samples = self.matrix("calibration.internal")
        self.samples.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.samples.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.samples.cellChanged.connect(self.record_sample)
        right.addWidget(self.samples, 1)
        self.bulk_channel = QComboBox()
        self.bulk_channel.setMinimumWidth(95)
        self.concentration = QLineEdit(placeholderText="Содержание, " + self.unit_name)
        self.bulk = button("Задать всем пробам", self.fill_samples)
        self.bulk_selected = button("Выделенным", lambda: self.fill_samples(selected=True))
        self.samples.itemSelectionChanged.connect(self.update_bulk)
        self.bulk_channel.currentIndexChanged.connect(self.update_bulk)
        right.addWidget(row("Канал", self.bulk_channel, self.concentration, self.bulk_selected, self.bulk))
        right.addWidget(label("Выделите пробы с Ctrl или Shift. Ввод заменит только выбранный столбец. "
                              "Прочерк означает, что канал не измерен.", "sub", True))
        body.addWidget(self._panes("calibration.internal", left, right, [175, 725]))

    @staticmethod
    def matrix(key):
        grid = table([], key, (160,))
        grid.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        grid.horizontalHeader().setTextElideMode(Qt.TextElideMode.ElideRight)
        grid.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers &
                             ~QAbstractItemView.EditTrigger.CurrentChanged)
        return grid

    @staticmethod
    def cell(text, editable=True, hint=""):
        item = QTableWidgetItem(_display_amount(text))
        if not editable:
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        else:
            item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if isinstance(text, _Concentration):
            item.setToolTip((hint + "\n" if hint else "") + text.hint)
        else:
            item.setToolTip(hint or text)
        return item

    def _choose_matching(self, checked):
        self._match_choice = "kind" if checked else "all"
        self.match_preview()

    def match_preview(self):
        if not self.match_kind.isChecked():
            self.match_kind.setToolTip(tr("Авто · образцы сравнения" if self.comparison_only.isChecked() else
                                           "Для автоматического расчёта выбраны все эталоны."))
            return
        automatic = {s["kind"] for i, s in enumerate(self.a.items) if i not in self.references
                     and s.get("included", True) and s.get("role", "sample") == "sample"
                     and "reference_ids" not in s}
        parts, details = [], []
        for kind, title in (("spot", "Точки"), ("profile", "Профили")):
            ids = [j for j in self.references if self.a.items[j]["kind"] == kind
                   and (not self.comparison_only.isChecked() or j in self.comparisons)]
            if not ids and kind not in automatic:
                continue
            text = str(len(ids)) if ids else tr("нет эталона")
            parts.append(tr(title) + " · " + text)
            details.extend(self.reference_title(j) for j in ids)
        hint = tr("Точки калибруются по точкам, профили по профилям. Ручной выбор сохраняется.")
        self.match_kind.setToolTip("\n".join([hint, "     ".join(parts), *details]))

    def selected_references(self) -> list[int]:
        rows = sorted(idx.row() for idx in self.ref_list.selectionModel().selectedRows())
        return [self.ref_list.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in rows if not self.ref_list.isRowHidden(r)]

    def update_selection(self):
        n = len(self.selected_references())
        self.library_button.setEnabled(n > 0)
        self.remove_selected.setEnabled(n > 0)
        self.calculate_comparison.setEnabled(n > 0 and self.comparison_mode)

    def add_multiple(self):
        from .spectrum_picker import SpectrumPicker
        dialog = SpectrumPicker(self.a, self.references, self, comparison=True)
        if dialog.exec():
            self.add_references(dialog.selection)
        dialog.deleteLater()

    def add_references(self, indices):
        available = self.candidates.difference(self.references)
        added = list(dict.fromkeys(j for j in indices if j in available))
        if not added:
            if indices and all(j in self.references for j in indices):
                self._show_group(indices)
            return
        for j in added:
            self.known.setdefault(j, {})
            self.materials.setdefault(j, "")
        self.references.extend(added)
        if self.comparison_mode:
            self.comparisons.update(added)
        # Existing ACF files retain their original calculation until a new
        # reference is selected. An explicit choice of all types is sticky.
        if self._match_choice is None:
            self.match_kind.setChecked(True)
        self.refresh_references(added)
        self.ref_list.scrollToBottom()
        self.refresh_samples()

    def remove_reference(self, j):
        self.remove_references([j])

    def remove_selection(self):
        self.remove_references(self.selected_references())

    def remove_references(self, indices):
        removed = set(indices)
        self.comparisons.difference_update(removed)
        if not self.comparisons:
            self.comparison_only.setChecked(False)
        self.references = [j for j in self.references if j not in removed]
        self.refresh_references([j for j in self.selected_references() if j not in removed])
        self.refresh_samples()

    def refresh_references(self, selected=None):
        selected = set(self.selected_references() if selected is None else selected)
        self.multiple.setEnabled(bool(self.candidates.difference(self.references)))
        self.match_preview()
        self.tabs.setTabText(0, f"Внешние стандарты  ·  {len(self.references)-len(self.comparisons)}")
        self.tabs.setTabText(3, f"Образцы сравнения  ·  {len(self.comparisons)}")
        self.ref_list.clearSelection()
        self.ref_list.setRowCount(0)
        self.ref_list.setRowCount(len(self.references))
        self.editors = {}
        for r, j in enumerate(self.references):
            title = self.cell(self.reference_title(j), False)
            title.setData(Qt.ItemDataRole.UserRole, j)
            self.ref_list.setItem(r, 0, title)
            box = QComboBox()
            box.setEditable(True)
            box.setCompleter(None)
            box.lineEdit().setPlaceholderText("Название")
            box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            self.editors[j] = box
            box.setProperty("spectrumRow", r)
            box.installEventFilter(self)
            box.activated.connect(lambda _, idx=j: self.assign_material(idx))
            box.lineEdit().editingFinished.connect(lambda idx=j: self.assign_material(idx))
            self.ref_list.setCellWidget(r, 1, box)
        self.refresh_compositions()
        self._show_group(selected)

    def eventFilter(self, widget, event):
        if event.type() == QEvent.Type.FocusIn and isinstance(widget, QComboBox):
            r = widget.property("spectrumRow")
            if r is not None and not self.ref_list.isRowHidden(r) and not self.ref_list.selectionModel().isRowSelected(r):
                select_rows(self.ref_list, [r])
        return super().eventFilter(widget, event)

    def comparison_preview(self):
        from . import comparison_standard
        ids = self.selected_references()
        try:
            settings = self.session.history.settings
            settings["cal"] = self.calibration()
            standards_workflow.finalize(settings, self.initial_refs, self.comparisons)
            report = comparison_standard.preview(self.a, settings, ids)
        except ValueError as exc:
            self.error(tr(str(exc)))
            return
        dlg = Dialog(self, layout_key="comparison.characterise")
        dlg.setWindowTitle("Расчёт состава по внешним эталонам")
        dlg.resize(695, 510)
        col = lay(dlg, 14, 9, True)
        name = QLineEdit(report["name"])
        name.setMaxLength(160)
        col.addWidget(row("Материал", name))
        heading = label(" · ".join(self.title(j) for j in ids), "heading", True)
        heading.setProperty("keepText", True)
        col.addWidget(heading)
        col.addWidget(label("Медиана по выделенным повторам. Заданные значения сохранены. Состав фиксируется на момент расчёта.", "sub", True))
        grid = table(["Канал", "ppm", "Повторы", "Внешние стандарты"], "comparison.characterise",
                     (105, 124, 92, 192), (3,))
        grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        grid.setRowCount(len(report["rows"]))
        for r, entry in enumerate(report["rows"]):
            refs = ", ".join(f"№{j+1}" for j in entry["refs"])
            values = (isotope(entry["channel"]), shown(entry["ppm"]) if entry["ppm"] else "—",
                      str(entry["count"] or "—"), tr("Задано") if entry["given"] else refs or tr("Нет расчёта"))
            for k, text in enumerate(values):
                cell = QTableWidgetItem(text)
                cell.setToolTip(report["source"] if k == 3 and refs else text)
                grid.setItem(r, k, cell)
        col.addWidget(grid, 1)
        save = QCheckBox("Сохранить в «Мои эталоны»")
        note = label("", "flag", True)
        col.addWidget(note)
        def accept():
            try:
                doc = comparison_standard.adopt(report, name.text(), self.materials.values(), save.isChecked())
            except (ValueError, OSError) as exc:
                note.setText(tr(str(exc)))
                return
            values = {c: _Concentration(v, self.unit) for c, v in doc["values"].items()}
            for j in ids:
                self.materials[j], self.known[j] = doc["name"], values
            self.sources[doc["name"]] = doc
            self.refresh_references(ids)
            self.note.hide()
            dlg.accept()
        col.addWidget(row(save, None, button("Отмена", dlg.reject), button("Применить состав", accept, "primary")))
        dlg.exec()
        dlg.deleteLater()

    def choose_library(self):
        from .library_dialog import LibraryDialog
        indices = self.selected_references()
        if not indices:
            return
        keys = list(dict.fromkeys(c for j in indices for c in self.a.trace(j)["channels"]))
        initial = self.sources.get(self.materials[indices[0]])
        try:
            dialog = LibraryDialog(self.session.raw, keys, self, choose=True, initial=initial,
                                   targets=[self.title(j) for j in indices])
            if dialog.exec():
                self.apply_record(dialog.selected_record, indices)
            dialog.deleteLater()
        except (ValueError, OSError) as exc:
            self.error(str(exc))

    def apply_record(self, record, indices):
        from .standard_library import match
        from .standards import validate_record
        doc = validate_record(record)
        name = doc["name"]
        repeats = [j for j in self.references if self.materials[j].casefold() == name.casefold()]
        group = list(dict.fromkeys([*indices, *repeats]))
        keys = list(dict.fromkeys(c for j in group for c in self.a.trace(j)["channels"]))
        ppm = match(doc, keys)
        missing = [self.title(j) for j in group if not ppm.keys() & self.a.trace(j)["channels"].keys()]
        if missing:
            raise ValueError("Нет совпадающих каналов у " + ", ".join(missing) + ". Состав сохранён без изменений.")
        values = {k: _Concentration(v, self.unit) for k, v in ppm.items()}
        if any(self.known[j] and self.known[j] != values for j in group) or len(group) > len(indices):
            answer = QMessageBox.question(
                self, "Общий состав материала",
                f"Применить «{name}» ко всем {len(group)} спектрам, включая повторы? "
                f"Совпало каналов — {len(ppm)} из {len(keys)}. Прежние значения будут заменены, "
                "каналы без совпадений останутся пустыми.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        for j in group:
            self.materials[j], self.known[j] = name, values
        self.sources[name] = doc
        self._reviewed_channels[name] = set(keys)
        self.note.hide()
        self.refresh_references(group)

    def assign_material(self, j):
        if j not in self.editors:
            return
        box = self.editors[j]
        name = box.currentText().strip()
        if name == self.materials[j]:
            return
        other = next((k for k in self.references if k != j and name and
                      self.materials[k].casefold() == name.casefold()), None)
        if other is not None:
            name = self.materials[other]
            source, target = self.known[j], self.known[other]
            record = self.sources.get(name)
            additions = {}
            if record:
                # Only a newly measured channel can inherit a value here.
                # A blank in an already reviewed column may be deliberate.
                seen = self._reviewed_channels.get(name, set())
                keys = [c for c in self.a.trace(j)["channels"] if c not in seen and c not in target]
                if keys:
                    from .standard_library import match
                    try:
                        additions = {c: _Concentration(v, self.unit) for c, v in match(record, keys).items()}
                    except (ValueError, OSError) as exc:
                        box.setCurrentText(self.materials[j])
                        self.error(str(exc))
                        return
            if source and (target or record) and source != (target | additions):
                answer = QMessageBox.question(
                    self, "Состав материала",
                    f"Для «{name}» уже задан другой состав. Заменить значения спектра "
                    f"№ {j+1} общим составом «{name}»?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No)
                if answer != QMessageBox.StandardButton.Yes:
                    box.setCurrentText(self.materials[j])
                    return
            if record:
                target.update(additions)
            elif not target:
                target.update(source)
            self.known[j] = target
        else:
            # Renaming a repeat detaches it from the previous material's draft.
            self.known[j] = self.known[j].copy()
        if name and other is None and self.materials[j] in self.sources:
            self.sources[name] = self.sources[self.materials[j]]
            self._reviewed_channels[name] = self._reviewed_channels[self.materials[j]].copy()
        self.materials[j] = name
        self.refresh_compositions()

    def refresh_compositions(self):
        options = list(dict.fromkeys(self.materials[j] for j in self.references if self.materials[j]))
        groups = {}
        channels = set()
        for j, box in self.editors.items():
            name = self.materials[j]
            with QSignalBlocker(box):
                box.clear()
                box.addItems(options)
                box.setCurrentIndex(-1)
                box.setEditText(name)
                box.lineEdit().setCursorPosition(0)
                box.setToolTip(name or "Впишите название или выберите материал из списка")
            # Keep conflicting compositions from an imported file separate until resolved.
            key = (name.casefold() or j, tuple(sorted(self.known[j].items())))
            group = groups.setdefault(key, [])
            group.append(j)
            self.known[j] = self.known[group[0]]
            if name in self.sources:
                seen = self._reviewed_channels.setdefault(name, set())
                seen.update(self.a.trace(j)["channels"])
                seen.update(self.known[j])
            channels.update(self.a.trace(j)["channels"])
            channels.update(self.known[j])
        self.groups = list(groups.values())
        self.keys = [c for c in self.channels if c in channels]
        with QSignalBlocker(self.grid):
            self.grid.clear()
            self.grid.setColumnCount(1 + len(self.groups))
            self.grid.setRowCount(len(self.keys))
            headers = [self.materials[g[0]] or self.title(g[0]) for g in self.groups]
            self.grid.setHorizontalHeaderLabels(["Канал", *headers])
            for r, c in enumerate(self.keys):
                self.grid.setItem(r, 0, self.cell(isotope(c), False))
            for col, group in enumerate(self.groups, 1):
                source = self.sources.get(self.materials[group[0]], {}).get("source", "")
                self.grid.horizontalHeaderItem(col).setToolTip(
                    "\n".join(filter(None, [headers[col-1], source, *map(self.title, group)])))
                known = self.known[group[0]]
                for r, c in enumerate(self.keys):
                    enabled = c in known or any(c in self.a.trace(j)["channels"] for j in group)
                    hint = f"{headers[col-1]} · {isotope(c)}" if enabled else "Канал не измерен"
                    cell = self.cell(known.get(c, "") if enabled else "—", enabled, hint)
                    self.grid.setItem(r, col, cell)
        self._show_compositions()

    def record_known(self, r, col):
        if col:
            c, text = self.keys[r], self.grid.item(r, col).text().strip()
            known = self.known[self.groups[col-1][0]]
            if _display_amount(known.get(c)) == text:
                return
            with QSignalBlocker(self.grid):
                self.grid.item(r, col).setToolTip(f"{self.grid.horizontalHeaderItem(col).text()} · {isotope(c)}")
            if text:
                known[c] = text
            else:
                known.pop(c, None)

    def toggle_internal(self, item):
        c = item.data(Qt.ItemDataRole.UserRole)
        if item.checkState() == Qt.CheckState.Checked and c not in self.internals:
            self.internals.append(c)
        elif item.checkState() == Qt.CheckState.Unchecked and c in self.internals:
            self.internals.remove(c)
        else:
            return
        self.refresh_samples()

    def refresh_samples(self):
        self.tabs.setTabText(1, f"Внутренние стандарты  ·  {len(self.internals)}")
        selected = self.bulk_channel.currentData()
        with QSignalBlocker(self.bulk_channel):
            self.bulk_channel.clear()
            for c in self.internals:
                self.bulk_channel.addItem(isotope(c), c)
            if selected in self.internals:
                self.bulk_channel.setCurrentIndex(self.internals.index(selected))
        self.rows = [j for j, s in enumerate(self.a.items)
                     if j not in self.references and s.get("role", "sample") == "sample" and not s.get("unmarked")]
        for w in (self.bulk_channel, self.concentration, self.bulk, self.import_button):
            w.setEnabled(bool(self.rows and self.internals))
        with QSignalBlocker(self.samples):
            self.samples.clear()
            self.samples.setColumnCount(1 + len(self.internals))
            self.samples.setRowCount(len(self.rows))
            self.samples.setHorizontalHeaderLabels(["Проба", *map(isotope, self.internals)])
            for r, j in enumerate(self.rows):
                self.samples.setItem(r, 0, self.cell(self.title(j), False))
                for col, c in enumerate(self.internals, 1):
                    enabled = c in self.a.trace(j)["channels"]
                    text = self.values[j].get(c, "") if enabled else "—"
                    hint = f"{self.title(j)} · {isotope(c)}" if enabled else "Канал не измерен"
                    cell = self.cell(text, enabled, hint)
                    self.samples.setItem(r, col, cell)
            if self.i in self.rows:
                self.samples.setCurrentCell(self.rows.index(self.i), 0)
        self.update_bulk()

    def record_sample(self, r, col):
        if col:
            values, c = self.values[self.rows[r]], self.internals[col-1]
            text = self.samples.item(r, col).text().strip()
            if _display_amount(values.get(c)) != text:
                values[c] = text
                with QSignalBlocker(self.samples):
                    self.samples.item(r, col).setToolTip(f"{self.title(self.rows[r])} · {isotope(c)}")

    def change_internal_unit(self):
        new = self.unit_box.currentData()
        if not new or new == self.internal_unit:
            return
        # Stage all edits first, including disabled channels, and leave the
        # current cells, row selection and pending bulk input intact on error.
        converted = {}
        context = tr("Задать всем пробам")
        try:
            bulk = _internal_ppm(self.concentration.text(), self.internal_unit)
            for j, amounts in self.values.items():
                converted[j] = {}
                for c, entry in amounts.items():
                    context = self.title(j) + " · " + isotope(c)
                    ppm = _internal_ppm(entry, self.internal_unit)
                    if ppm is not None:
                        converted[j][c] = _Concentration(ppm, new)
        except ValueError as exc:
            with QSignalBlocker(self.unit_box):
                self.unit_box.setCurrentIndex(self.unit_box.findData(self.internal_unit))
            self.error(context + " · " + tr(str(exc)))
            return
        self.internal_unit = new
        self.values = converted
        with QSignalBlocker(self.samples):
            for r, j in enumerate(self.rows):
                for col, c in enumerate(self.internals, 1):
                    cell = self.samples.item(r, col)
                    if not cell.flags() & Qt.ItemFlag.ItemIsEditable:
                        continue
                    entry = self.values[j].get(c)
                    cell.setText(_display_amount(entry) if entry else "")
                    hint = self.title(j) + " · " + isotope(c)
                    cell.setToolTip(hint + "\n" + entry.hint if entry else hint)
        self.concentration.setPlaceholderText(tr("Содержание, " + units.title(new)))
        if bulk is not None:
            self.concentration.setText(str(_Concentration(bulk, new)))
        self.note.hide()

    def sample_targets(self, selected):
        col = self.bulk_channel.currentIndex() + 1
        if not col:
            return []
        rows = ([idx.row() for idx in self.samples.selectionModel().selectedRows()]
                if selected else range(len(self.rows)))
        return [cell for r in rows if (cell := self.samples.item(r, col)).flags() & Qt.ItemFlag.ItemIsEditable]

    def update_bulk(self):
        count = len(self.sample_targets(True))
        self.bulk_selected.setText(f"Выделенным · {count}" if count else "Выделенным")
        self.bulk_selected.setEnabled(count > 0)
        self.bulk.setEnabled(bool(self.sample_targets(False)))

    def fill_samples(self, selected=False):
        try:
            if _internal_ppm(self.concentration.text(), self.internal_unit) is None:
                raise ValueError("Содержание должно быть положительным.")
        except ValueError as exc:
            self.error(str(exc))
            return
        self.note.hide()
        for cell in self.sample_targets(selected):
            cell.setText(self.concentration.text().strip())
        self.concentration.clear()

    def _assign_columns(self, header, options):
        dialog = Dialog(self, layout_key="calibration.oxide")
        dialog.setWindowTitle("Оксиды EPMA и внутренние стандарты")
        dialog.resize(680, 390)
        col = lay(dialog, 14, 8, True)
        col.addWidget(label("Выберите каналы ВС. Для оксидов введите массовые проценты числом, "
                            "например 20 для 20 %. Excel передаёт число без форматирования. "
                            "Пересчёт в элемент выполняется без нормировки.", "sub", True))
        grid = table(["Столбец", "Единицы файла", "Доля элемента", "Канал ВС"], "calibration.oxide")
        grid.setRowCount(len(options))
        grid.verticalHeader().setDefaultSectionSize(35)
        selectors = {}
        for r, (n, (oxide, candidates)) in enumerate(options.items()):
            grid.setItem(r, 0, self.cell(internal_import.column_label(header[n], oxide, candidates), False))
            unit = "wt" if oxide else self.internal_unit
            grid.setItem(r, 1, self.cell(tr(units.title(unit)) if candidates or oxide else "—", False))
            grid.setItem(r, 2, self.cell(f"{internal_import.fraction(oxide):.9g}" if oxide else "—", False))
            choices = {"": "Пропустить", **{c: isotope(c) for c in candidates}}
            selectors[n] = combo(choices)
            selectors[n].setEnabled(bool(candidates))
            grid.setCellWidget(r, 3, selectors[n])
        col.addWidget(grid, 1)
        col.addWidget(label("Массы атомов по CIAAW 2024. В списке доступны только отмеченные ВС "
                            "соответствующего элемента.", "sub", True))
        accept = button("Показать пересчёт", dialog.accept, "primary")
        accept.setEnabled(False)
        def validate():
            accept.setEnabled(any(box.currentData() for box in selectors.values()))
        for box in selectors.values():
            box.currentIndexChanged.connect(validate)
        col.addWidget(row(None, button("Отмена", dialog.reject), accept))
        if dialog.exec() == Dialog.DialogCode.Accepted:
            return {n: box.currentData() for n, box in selectors.items() if box.currentData()}
        return None

    def _confirm_import(self, entries):
        preview = Dialog(self, layout_key="calibration.import")
        preview.setWindowTitle("Импорт содержаний ВС")
        oxides = any(entry.oxide for entry in entries)
        preview.resize(820 if oxides else 660, 420)
        col = lay(preview, 14, 8, True)
        col.addWidget(label("Проверьте единицы и значения. Пустые ячейки файла пропускаются.", "sub", True))
        unit = units.title(self.internal_unit)
        headers = ["Проба", "Канал", "Сейчас, " + unit, "После, " + unit]
        if oxides:
            headers.extend(["Оксид, мас. %", "Элемент, ppm"])
        grid = table(headers, "calibration.import", (140, 78, 140, 145, 130, 145))
        grid.setRowCount(len(entries))
        for r, entry in enumerate(entries):
            i, c = entry.index, entry.channel
            values = [self.title(i), isotope(c), self.values[i].get(c) or "—", _Concentration(entry.ppm, self.internal_unit)]
            if oxides:
                values.extend([f"{formula(entry.oxide)} · {entry.value}" if entry.oxide else "—",
                               _Concentration(entry.ppm, "ppm")])
            for n, value in enumerate(values):
                grid.setItem(r, n, self.cell(value, False))
        col.addWidget(grid, 1)
        if oxides:
            col.addWidget(label("Оксид, мас. % × доля элемента × 10 000 = элемент, ppm. "
                                "Атомные массы CIAAW 2024.", "sub", True))
        col.addWidget(row(None, button("Отмена", preview.reject),
                          button("Перенести в таблицу", preview.accept, "primary")))
        return preview.exec() == Dialog.DialogCode.Accepted

    def import_values(self):
        path, _ = QFileDialog.getOpenFileName(self, "Импорт содержаний ВС",
                                              str(folders.last("standards")), "CSV / TSV / Excel (*.csv *.tsv *.xlsx)")
        if not path:
            return
        folders.remember("standards", path)
        try:
            with Path(path).open("rb") as source:
                tables = internal_import.sheets(source.read(internal_import.LIMIT + 1))
            key = next(iter(tables))
            if len(tables) > 1:
                key, ok = QInputDialog.getItem(self, "Импорт содержаний ВС", "Лист книги", list(tables), 0, False)
                if not ok:
                    return
            data = tables[key]
            options = internal_import.columns(data[0], self.internals)
            targets = None
            if any(oxide for oxide, _ in options.values()):
                targets = self._assign_columns(data[0], options)
                if not targets:
                    return
            entries = internal_import.plan(self.a, self.rows, self.internals, self.internal_unit, data, targets)
        except (ValueError, OSError, csv.Error) as exc:
            self.error(str(exc))
            return
        if self._confirm_import(entries):
            for entry in entries:
                self.values[entry.index][entry.channel] = _Concentration(entry.ppm, self.internal_unit)
            self.note.hide()
            self.refresh_samples()

    def error(self, text):
        self.note.setText(text)
        self.note.show()

    def amounts(self, grid, pairs):
        amounts = {}
        for c, r, col in pairs:
            cell = grid.item(r, col)
            if not (cell.flags() & Qt.ItemFlag.ItemIsEditable):
                continue
            try:
                draft = (self.known[self.groups[col-1][0]] if grid is self.grid else self.values[self.rows[r]])
                entry = draft.get(c)
                if isinstance(entry, _Concentration) and entry.display == cell.text().strip():
                    value = entry.ppm
                elif grid is self.samples:
                    value = _internal_ppm(cell.text(), self.internal_unit)
                else:
                    value = units.from_display(number(cell), self.unit)
                if value is not None:
                    if not isfinite(value) or value <= 0:
                        raise ValueError
                    amounts[c] = value
            except ValueError:
                tab = 3 if grid is self.grid and self.groups[col-1][0] in self.comparisons else 0
                self.tabs.setCurrentIndex(tab if grid is self.grid else 1)
                grid.setCurrentCell(r, col)
                grid.setFocus()
                raise ValueError(f"{grid.item(r, 0).text()} · {grid.horizontalHeaderItem(col).text()} — "
                                 "введите положительное число или очистите ячейку.") from None
        return amounts

    def calibration(self):
        spectra, materials = {}, {}
        for col, group in enumerate(self.groups, 1):
            ppm = self.amounts(self.grid, ((c, r, col) for r, c in enumerate(self.keys)))
            name = self.materials[group[0]]
            ref = dict(ppm=ppm)
            if name:
                if materials.setdefault(name.casefold(), ppm) != ppm:
                    raise ValueError(f"У материала «{name}» разные составы. Сверьте значения "
                                     "или укажите разные названия материалов.")
                ref["material"] = name
            for j in group:
                spectra[j] = ref
        first = self.references[0] if self.references else None
        cal = dict(standard=first, internal=self.internals[0] if self.internals else "",
                   **spectra.get(first, {"ppm": {}}))
        if self.comparison_only.isChecked():
            cal["comparison_only"] = True
        if self.match_kind.isChecked() and (self.references or self._match_choice is not None):
            cal["reference_mode"] = "kind"
        elif not self.match_kind.isChecked() and self._match_choice is not None:
            cal["reference_mode"] = "all"
        if len(self.references) > 1:
            cal["references"] = [dict(index=j, **spectra[j]) for j in self.references[1:]]
        if len(self.internals) > 1:
            cal["internals"] = self.internals[1:]
        sources = {k: v for k,v in self.sources.items() if k in calibration.materials(cal).values()}
        if sources:
            cal["library"] = sources
        return cal

    def apply(self, follow_up=""):
        if not self.apply_button.isEnabled():
            return
        try:
            settings = self.session.history.settings
            if self.comparison_only.isChecked() and not self.comparisons:
                self.tabs.setCurrentWidget(self.comparison_page)
                self.error(tr("Добавьте спектры образцов сравнения."))
                return
            settings["cal"] = cal = self.calibration()
            standards_workflow.finalize(settings, self.initial_refs, self.comparisons)
            items = settings["items"]
            sample_rows = {j: r for r, j in enumerate(self.rows)}
            affected = set()
            lost_elements = False
            for j, item in enumerate(items):
                if j in sample_rows:
                    values = self.amounts(self.samples, ((c, sample_rows[j], col)
                                          for col, c in enumerate(self.internals, 1)))
                elif item.get("unmarked"):
                    # Preserve existing amounts by isotope if the primary IS changes.
                    values = {c: v.ppm for c, v in self.values[j].items() if c in self.internals}
                else:
                    values = {}
                item["internal_ppm"] = values.pop(cal["internal"], None)
                item.pop("internal_values", None)
                if values:
                    item["internal_values"] = values
                for key, keep in (("reference_ids", self.references), ("internal_ids", self.internals)):
                    if key in item:
                        filtered = [v for v in item[key] if v in keep]
                        if filtered != item[key]:
                            affected.add(j)
                            item[key] = filtered
                if calibration.prune_elements(item):
                    lost_elements = True
            if affected:
                extra = ("Часть поэлементных привязок будет потеряна. Каналы без назначенных эталонов "
                         "вернутся к общей привязке образца. " if lost_elements else "")
                answer = QMessageBox.question(
                    self, "Снять привязки к стандартам?",
                    f"Удаляемые стандарты назначены вручную. Затронуто спектров — {len(affected)}. "
                    "Пробы без назначенных внешних или внутренних стандартов останутся без калибровки. "
                    f"{extra}Удалить эти привязки и применить изменения?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No)
                if answer != QMessageBox.StandardButton.Yes:
                    return
            if settings != self.a.settings:
                self.session.edit(settings)
            self.follow_up = follow_up
            self.accept()
        except ValueError as exc:
            self.error(str(exc))

