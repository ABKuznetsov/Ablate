"""The local Qt workbench. The only persisted scientific edits go through Session."""
from __future__ import annotations

import os
import re
from pathlib import Path


from PySide6.QtCore import QBuffer, QEvent, QTimer, QIODevice, QSaveFile, QSignalBlocker, QSize, Qt
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QShortcut, QTransform
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QFileDialog, QGridLayout, QHBoxLayout,
    QInputDialog, QLineEdit, QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea,
    QSizePolicy, QSplitter, QTabWidget, QTabBar, QTableWidgetItem, QTextBrowser, QTreeWidget, QTreeWidgetItem,
    QWidget, QHeaderView, QStyle, QStyledItemDelegate,
)

from .dialogs import Dialog
from . import command_palette, workspaces
from .controls import Calibration, ImportOptions, button, combo, frame, label, lay, number, row, shown, table, select_rows
from . import review, units
from .review_ui import ReviewActions
from . import groups
from .groups_ui import GroupActions
from .routine import Routine
from . import panels
from .results_panel import ResultsPanel
from .core_loader import ROOT
from . import CORE_VERSION, CORE_WARNING, calibration as cal
from . import trend_metrics
from .drift_plot import DriftPlot
from .plot import Plot
from .plot_workspace import PlotWorkspace, add_plot_menu
from .processing_panel import ProcessingPanel, configure_periods
from .publication import PublicationDialog
from .regions import Regions
from .session import LOCKED_INTERVALS, Session
from . import appearance, folders
from .display_options import graph_settings
from .toolbar import ResponsiveToolbar
from .shell import PERIODS, Shell, View, compose, period_options, SIGNAL_STAGES, FULL_SIGNAL_STAGES
from .style import PALETTE, icon, isotope, theme, colors, set_symbol, channel_style


USER = Qt.ItemDataRole.UserRole
_RESULT_FIELDS = ("bg", "mean", "net", "sd", "rsd", "ratio", "ppm", "two_se")
OPTIONS = {"save": ("Проект Ablate", ".acf", ""), "xlsx": ("Книга Excel", ".xlsx", ""),
           "iolite_xlsx": ("Исходные таблицы Iolite", ".xlsx", "-Iolite"),
           "drift_csv": ("Дрейф", ".csv", "-drift"), "pairs_csv": ("Калибровка", ".csv", "-pairs"),
           "csv": ("Результаты", ".csv", "-results"), "profile_csv": ("Профиль", ".csv", "-profile"),
           "fft_csv": ("Спектр", ".csv", "-FFT")}


def natural(path):
    return [int(s) if s.isdigit() else s.casefold() for s in re.split(r"(\d+)", str(path))]


def samples_text(n):
    word = "отсчётов"
    if not 11 <= n % 100 <= 14:
        if n % 10 == 1:
            word = "отсчёт"
        elif n % 10 in (2, 3, 4):
            word = "отсчёта"
    return f"{n} {word}"


def save_file(path, data):
    file = QSaveFile(str(path))
    if not file.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(file.errorString())
    if file.write(data) != len(data) or not file.commit():
        raise OSError(file.errorString())


class TracePreviews(QStyledItemDelegate):
    """Draw visible miniatures directly over the tree's normal or selected row."""
    def __init__(self, tree):
        super().__init__(tree)
        self.plots = None
        self.paths = {}

    def bind(self, plots):
        if plots is not self.plots:
            self.paths.clear()
            self.plots = plots

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        key = index.data(USER)
        if key is None:
            return
        if key not in self.paths:
            values = self.plots[key]
            low = min(values)
            span = max(values) - low or 1
            path = QPainterPath()
            for j, value in enumerate(values):
                (path.lineTo if j else path.moveTo)(j / (len(values) - 1), 1 - (value - low) / span)
            self.paths[key] = path
        box = option.rect.adjusted(3, 6, -3, -6)
        if box.isEmpty():
            return
        transform = QTransform().translate(box.x(), box.y()).scale(box.width(), box.height())
        selected = option.state & QStyle.StateFlag.State_Selected
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(self.selected if selected else self.normal, 1.25))
        painter.drawPath(transform.map(self.paths[key]))
        painter.restore()


class Workbench(GroupActions, ReviewActions, Routine, QMainWindow):
    def __init__(self, *, demo=False):
        super().__init__()
        self._before_demo = None
        self.review = review.Review()
        self._nodes = {}
        self.inspection_indices = set()
        self._tree_analysis = None
        self.unit = appearance.concentration_unit()
        self.shell = Shell(Session.demo()) if demo else Shell()
        self.session = self.shell.session
        self.index = 1 if demo else 0
        self.path = None
        self.saved = self.session.history.revision
        self.hidden = set()
        self.channel = "Sr88" if demo else ""
        self.ui_scales = appearance.scales()
        self.ui_language = appearance.language()
        self._languages = {}
        self._periodic_dialog = None
        self._comparison = self._comparison_state = None
        self._periodic_id = None
        self.guide = self.empty_guide = None
        self.guide_packs = {}
        self.refreshing = False
        self._core_dialog = None
        self._plugin_dialog = self._preferences = self._preview_dialog = None
        self._update_notice = None
        self.pending_installer = None
        self._core_caption = CORE_VERSION
        self.setAcceptDrops(True)
        self.setWindowIcon(QIcon(str(ROOT / "icon.ico")))
        self.resize(1470, 900)
        self.nav = workspaces.Navigation(self)
        self.setCentralWidget(compose(self))
        self.results_dialog.addActions([self.prev_view, self.next_view])
        self.routine_setup()
        self.storage_badge = label("", "projectState")
        self.statusBar().addPermanentWidget(self.storage_badge)
        self.status = label("", "sub")
        self.statusBar().addPermanentWidget(self.status)
        self.start = self.start_page()
        for data_label in (self.project_name, self.name, self.filename, self.result_title):
            data_label.setProperty("keepText", True)
        self.start_row = row(self.start)
        self.start_row.layout().setStretch(0, 1)
        self.centralWidget().layout().addWidget(self.start_row, 1)
        self._palette_timer = QTimer(self, singleShot=True)
        self._palette_timer.timeout.connect(self.apply_appearance)
        QApplication.styleHints().colorSchemeChanged.connect(self._palette_changed)
        self.apply_appearance()
        self.refresh()
        self.set_ui_language(appearance.language(self.available_languages()))
        if CORE_WARNING:
            self.message(CORE_WARNING)

    def component(self, node, children):
        """Qt interpretation of the application shell's component tree."""
        kind = node["type"]
        if kind == "commands":
            toolbar = QWidget()
            layout = lay(toolbar)
            self.make_toolbar(layout, toolbar)
            return toolbar
        if kind == "column":
            body = QWidget(objectName="body")
            layout = lay(body, 9, 8, True)
            for widget in children:
                if isinstance(widget, QSplitter):
                    self.pinned_bar = command_palette.make_pins(self)
                    layout.addWidget(self.pinned_bar)
                    layout.addWidget(self.make_review_bar())
                layout.addWidget(widget, int(isinstance(widget, QSplitter)))
            return body
        if kind.startswith("split_"):
            horizontal = kind == "split_horizontal"
            split = panels.Panels("workspace" if horizontal else "workspace.regions", vertical=not horizontal)
            for i, widget in enumerate(children):
                if horizontal and i == 1:
                    # The handle of a hidden QSplitter child also disappears.
                    # Keep the toggle attached to the graph in both states.
                    self.sidebar_edge = button("", self.sidebar_action.trigger, "sidebarEdge", "left",
                                               "Скрыть список измерений · Ctrl+B")
                    self.sidebar_edge.setCursor(Qt.CursorShape.PointingHandCursor)
                    widget = row(self.sidebar_edge, widget, spacing=3)
                    widget.layout().setStretch(1, 1)
                split.addWidget(widget)
            if horizontal:
                self.main_split = split
                split.setCollapsible(1, False)
                self.default_sizes = node["sizes"]
                self.sidebar_width = self.default_sizes[0]
                split.setStretchFactor(1, 1)
                split.splitterMoved.connect(self.sync_sidebar)
            else:
                self.center = split
                split.setMinimumWidth(475)
                split.setChildrenCollapsible(False)
                split.setStretchFactor(0, 3)
                split.setStretchFactor(1, 1)
            split.initialize(node["sizes"])
            return split
        return {"project": self.make_sidebar, "chart": self.make_chart,
                "results": self.make_table, "parameters": self.make_inspector}[node["id"]]()

    @property
    def a(self):
        return self.session.analysis

    @property
    def item(self):
        return self.a.items[self.index]

    @property
    def trace(self):
        return self.a.trace(self.index)

    @property
    def blank(self):
        return not self.a.items or self.item.get("role") == "blank"

    @property
    def unmarked(self):
        return bool(self.a.items and self.item.get("unmarked"))

    @property
    def visible_channels(self):
        return [k for k in self.trace["channels"] if k not in self.hidden]

    @property
    def dirty(self):
        return self.saved != self.session.history.revision

    def error(self, exc):
        QMessageBox.warning(self, "Ablate", str(exc))

    def message(self, text):
        from .language import tr
        self._status_source = text
        self.statusBar().showMessage(tr(text), 6000)

    def action(self, menu, name, fn, shortcut=None):
        act = QAction(name, self)
        act.setProperty("commandKey", name)
        if shortcut:
            act.setShortcut(QKeySequence(shortcut))
        act.triggered.connect(lambda: fn())
        self.addAction(act)
        menu.addAction(act)
        return act

    def make_toolbar(self, layout, toolbar):
        groups = []
        bar = QHBoxLayout()
        bar.setSpacing(10)
        layout.addLayout(bar)

        def group(*buttons):
            groups.append(buttons)
            f = frame("barGroup")
            line = lay(f, 3, 1)
            for b in buttons:
                line.addWidget(b)
            bar.addWidget(f)

        def key(text, name, fn, hint=""):
            return button(text, fn, "bar", name, hint or text)

        self.file_menu = self.menuBar().addMenu("Файл")
        self.action(self.file_menu, "Новый проект", self.new_project, "Ctrl+N")
        self.action(self.file_menu, "Открыть проект…", self.open_dialog, "Ctrl+O")
        self.action(self.file_menu, "Сохранить", self.save, "Ctrl+S")
        self.action(self.file_menu, "Сохранить как…", lambda: self.save(True), "Ctrl+Shift+S")
        self.rename_action = self.action(self.file_menu, "Переименовать серию…", lambda: self.rename(True))
        self.file_menu.addSeparator()
        self.action(self.file_menu, "Импортировать измерения…", self.import_dialog, "Ctrl+I")
        self.action(self.file_menu, "Импорт Iolite · RAR, ZIP, PXP…", self.iolite_dialog)
        examples = [(p.parent.name, p) for p in (ROOT / "output").glob("*/background.acf")]
        if any(path.is_file() for _, path in examples):
            samples = self.file_menu.addMenu("Примеры на данных прибора")
            for name, path in examples:
                if path.is_file():
                    self.action(samples, name, lambda path=path: self.example(path))
        self.file_menu.addSeparator()
        self.preferences_action = self.action(self.file_menu, "Настройки…", self.open_preferences, "Ctrl+,")
        self.action(self.file_menu, "Выход", self.close, "Ctrl+Q")
        project = key("Открыть", "folder", self.open_dialog, "Открыть проект · Ctrl+O")
        self.exports = key("Экспорт", "download", lambda: None)
        self.sidebar_b = key("", "hide_left", lambda: self.sidebar_action.trigger(), "Скрыть список измерений · Ctrl+B")
        group(self.sidebar_b, project, key("Сохранить", "save", self.save, "Сохранить проект · Ctrl+S"),
              button("Импорт", self.import_dialog, "blue", "upload", "Импортировать файлы · Ctrl+I"),
              self.exports)
        self.undo_b = key("", "undo", lambda: self.move_history(False), "Отменить · Ctrl+Z")
        self.redo_b = key("", "redo", lambda: self.move_history(True), "Повторить · Ctrl+Y")
        edit_menu = self.menuBar().addMenu("Обработка")
        self.undo_action = self.action(edit_menu, "Отменить", self.undo_b.click, "Ctrl+Z")
        self.redo_action = self.action(edit_menu, "Повторить", self.redo_b.click, "Ctrl+Y")
        edit_menu.addSeparator()
        self.measurement_action = self.action(edit_menu, "Параметры измерения…", self.parameters, "Ctrl+M")
        self.processing_action = self.action(edit_menu, "Обработка сигнала", self.processing, "Ctrl+Shift+O")
        self.protocol_action = self.action(edit_menu, "Методика…", self.open_protocol)
        self.qa_action = self.action(edit_menu, "Контрольные карты · QA/QC…", self.open_dashboard)
        from .inspection_ui import open_inspection
        for mode, text in (("matrix", "Матрица качества…"), ("channel", "Аналит по серии…"),
                           ("calculation", "Показать расчёт…"), ("history", "История обработки…")):
            self.action(edit_menu, text, lambda m=mode: open_inspection(self, m))
        self.action(edit_menu, "Проверка серии…", lambda: self.analysis_tool("inspect"))
        self.action(edit_menu, "Уточнить интервалы…", lambda: self.analysis_tool("refine"))
        self.action(edit_menu, "Фильтр по каналам…", lambda: self.analysis_tool("filter"))
        self.action(edit_menu, "Сравнить измерения…", lambda: self.analysis_tool("compare"))
        self.action(edit_menu, "Эталоны по элементам…", lambda: self.analysis_tool("elements"))
        self.action(edit_menu, "Журнал лазера…", lambda: self.analysis_tool("laser"))
        self.action(edit_menu, "Скопировать интервалы", self.copy_intervals)
        self.action(edit_menu, "Вставить интервалы", self.paste_intervals)
        self.profile_action = self.action(edit_menu, "Профиль…", lambda: self.inspect("profile"), "Ctrl+J")
        self.fft_action = self.action(edit_menu, "Спектр Фурье…", lambda: self.inspect("fft"), "Ctrl+F")
        self.action(edit_menu, "Коррекция дрейфа…", self.drift, "Ctrl+D")
        self.integration_action = self.action(edit_menu, "Интегрирование серии…", self.integration, "Ctrl+G")
        library_action = self.action(edit_menu, "Библиотека эталонов…", self.library, "Ctrl+Shift+K")
        create_action = self.action(edit_menu, "Создать эталон…", lambda: self.library(new=True))
        self.action(edit_menu, "Калибровка…", self.calibration)
        self.longerich_action = self.action(edit_menu, "Концентрации · Longerich (1996)…",
                                            lambda: self.analytics("longerich"))
        self.action(edit_menu, "Аналитика…", self.analytics, "Ctrl+Shift+A")
        self.action(edit_menu, "Привязка эталонов…", self.bind_standards, "Ctrl+K")
        self.action(edit_menu, "Добавить интервал", self.duplicate)
        self.action(edit_menu, "Переименовать измерение…", self.rename, "F2")
        methods_action = self.action(edit_menu, "Методы по умолчанию…", self.default_methods)
        view_menu = self.menuBar().addMenu("Вид")
        self.palette_action = self.action(view_menu, "Поиск команд…", lambda: command_palette.open_palette(self),
                                          "Ctrl+Shift+F")
        self.prev_view = self.action(view_menu, "Назад", self.nav.move, "Alt+Left")
        self.next_view = self.action(view_menu, "Вперёд", lambda: self.nav.move(True), "Alt+Right")
        self.sidebar_action = self.action(view_menu, "Список измерений", self.toggle_sidebar, "Ctrl+B")
        self.sidebar_action.setCheckable(True)
        self.sidebar_action.setChecked(True)
        view_menu.addSeparator()
        for n, title in enumerate(("Серия", "Сигнал", "Тренд")):
            self.action(view_menu, title, lambda n=n: self.tabs.setCurrentIndex(n))
        self.heat_action = self.action(view_menu, "Тепловая карта", self.show_heatmap)
        self.heat_action.setCheckable(True)
        self.trends_action = self.action(view_menu, "Показать фон на графике", self.draw, "Ctrl+H")
        self.trends_action.setCheckable(True)
        self.trends_action.setChecked(True)
        self.action(view_menu, "Разделить или наложить каналы", lambda: self.separate.toggle(), "Ctrl+L")
        self.action(view_menu, "Области", lambda: self.regions_b.toggle(), "Ctrl+R")
        self.action(view_menu, "Результаты измерения…", self.show_results, "Ctrl+T")
        self.iolite_view = self.action(view_menu, "Таблицы и стандарты Iolite…", self.iolite_tables)
        self.action(view_menu, "Сбросить масштаб и сдвиг", lambda: self.plot.reset_zoom(), "Ctrl+0")
        add_plot_menu(self, view_menu)
        self.action(view_menu, "Группы каналов…", self.channel_menu)
        self.action(view_menu, "Метки измерений…", self.tag_selection)
        self.action(view_menu, "Сохранённые фильтры…", self.filter_menu)
        spaces = view_menu.addMenu("Рабочие пространства")
        for op, caption in (("load", "Открыть раскладку…"), ("save", "Сохранить раскладку…"),
                            ("delete", "Удалить раскладку…")):
            self.action(spaces, caption, lambda op=op: workspaces.manage(self, op))
        self.action(view_menu, "Размеры панелей…", self.panel_sizes)
        self.action(view_menu, "Вернуть панели", self.restore_panels)
        self.action(view_menu, "Горячие клавиши…", self.change_shortcuts)
        self.cal_b = key("Калибровка", "cal", self.calibration)
        self.regions_b = key("Области", "timeline", lambda: None, "Показать области интегрирования · Ctrl+R")
        self.regions_b.setCheckable(True)
        self.regions_b.toggled.connect(self.show_regions)
        self.results_b = key("Результаты", "table", self.show_results, "Результаты выбранной записи · Ctrl+T")
        group(self.undo_b, self.redo_b, self.regions_b, self.cal_b, self.results_b)
        bar.addStretch(1)
        export_menu = self.export_menu = self.menuBar().addMenu("Экспорт")
        self.action(export_menu, "Вся серия · Excel", lambda: self.export("xlsx"), "Ctrl+E")
        from .origin_dialog import open_export
        self.origin_action = self.action(export_menu, "OriginPro · данные и графики…", lambda: open_export(self))
        self.iolite_export = self.action(export_menu, "Исходные таблицы Iolite · Excel", lambda: self.export("iolite_xlsx"))
        for op, text in [("csv", "Результаты серии"), ("profile_csv", "Выбранный профиль"),
                         ("drift_csv", "Тренды до и после"), ("pairs_csv", "Оценки по парам стандартов"),
                         ("fft_csv", "Спектр выбранного канала")]:
            self.action(export_menu, text + " · CSV", lambda op=op: self.export(op))
        export_menu.addSeparator()
        self.action(export_menu, "Текущий вид графика · PNG…", self.save_plot, "Ctrl+Shift+P")
        self.action(export_menu, "Рисунок для статьи · SVG, PDF, PNG…", self.publish, "Ctrl+P")
        self.action(export_menu, "Рисунок, таблицы и проект · ZIP…", self.package)
        self.plugin_menu = self.menuBar().addMenu("Плагины")
        self.plugin_action = self.action(self.plugin_menu, "Центр плагинов…", self.open_plugin_center)
        self.plugin_updates_action = self.action(self.plugin_menu, "Новые плагины и обновления…",
                                                 self.show_plugin_updates)
        self.sync_plugin_menu()
        help_menu = self.menuBar().addMenu("Справка")
        self.action(help_menu, "Методы расчёта", self.help, "F1")
        self.demo_action = self.action(help_menu, "Демонстрационный режим", self.demo)
        self.demo_action.setCheckable(True)
        tours = help_menu.addMenu("Демонстрационные сценарии")
        for code, text in (("heat", "Цветовая шкала каналов"), ("gallery", "Форма сигналов в серии"),
                           ("comparison", "До и после вычитания фона")):
            self.action(tours, text, lambda c=code: self.tour(c))
        self.action(help_menu, "О программе…", lambda: self.open_preferences("about"))
        help_menu.addSeparator()
        updates = help_menu.addMenu("Проверить обновления")
        for component, caption in (("app", "Программа…"), ("shell", "Оболочка…"), ("core", "Scientific Core…")):
            self.action(updates, caption, lambda source=component: self.check_updates(source))
        self.action(updates, "Плагины…", self.show_plugin_updates)
        self.core_action = self.action(help_menu, "Управление версиями…", self.open_core_dialog)
        popup = QMenu(self.exports)
        popup.addActions(export_menu.actions())
        self.exports.setMenu(popup)
        self.panels_b = key("Размеры панелей", "panels", self.panel_sizes, "Размеры панелей")
        self.periodic_b = key("Элементы", "periodic", self.open_periodic, "Таблица Менделеева с изотопами")
        self.periodic_b.setVisible(bool(self._periodic_id))
        self.plugins_b = key("Плагины", "plugins", self.open_plugin_center, "Центр плагинов")
        self.settings_b = key("Настройки", "settings", self.open_preferences, "Настройки · Ctrl+,")
        search_b = key("", "search", self.palette_action.trigger, "Поиск команд · Ctrl+Shift+F")
        group(search_b, self.periodic_b, self.plugins_b, self.settings_b, self.panels_b, key("Справка", "help", self.help, "Справка · F1"))
        self.toolbar_layout = ResponsiveToolbar(toolbar, groups)
        self.data_controls = [self.sidebar_b, self.panels_b, self.exports, self.rename_action,
                              *groups[1], *view_menu.actions(), *export_menu.actions(),
                              *(a for a in edit_menu.actions() if a not in (library_action, create_action, methods_action))]

    def sync_sidebar(self):
        width = self.main_split.sizes()[0]
        visible = not self.left.isHidden() and width > 0
        if visible:
            self.sidebar_width = width
        self.sidebar_action.setChecked(visible)
        hint = ("Скрыть" if visible else "Показать") + " список измерений · Ctrl+B"
        for control in (self.sidebar_b, self.sidebar_edge):
            control.setToolTip(hint)
            control.setAccessibleName(hint)
        set_symbol(self.sidebar_b, "hide_left" if visible else "show_left")
        set_symbol(self.sidebar_edge, "left" if visible else "right")

    def toggle_sidebar(self):
        show = self.sidebar_action.isChecked()
        if show:
            self.left.show()
            sizes = self.main_split.sizes()
            width = self.sidebar_width
            self.main_split.setSizes([width, max(1, sizes[0] + sizes[1] - width), sizes[2]])
            if self.tree.currentItem():
                self.tree.scrollToItem(self.tree.currentItem())
        else:
            self.sidebar_width = self.main_split.sizes()[0] or self.sidebar_width
            self.left.hide()
        self.sync_sidebar()

    def restore_panels(self):
        self.left.show()
        self.main_split.reset()
        self.center.reset()
        self.sync_sidebar()

    def panel_sizes(self):
        self.message("Потяните границу панели. Двойной щелчок вернёт исходные размеры.")
        def mark(enabled):
            for area in (self.main_split, self.center):
                area.highlight = enabled
                for n in range(1, area.count()):
                    area.handle(n).update()
        mark(True)
        QTimer.singleShot(4000, self, lambda: mark(False))

    def make_sidebar(self):
        self.left = frame()
        self.left.setMinimumWidth(156)
        col = lay(self.left, 9, 8, True)
        self.count = label("", "sub", True)
        self.project_name = label("", "heading")
        self.project_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.project_name.setMinimumWidth(0)
        project_header = row(self.project_name, button("", lambda: self.rename(True), "tiny", "edit", "Название серии"))
        project_header.layout().setStretch(0, 1)
        col.addWidget(project_header)
        self.search = QLineEdit(placeholderText="Найти измерение")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter)
        col.addWidget(self.search)
        from .state_filter import StateFilter
        self.state_filter = StateFilter()
        self.state_filter.currentIndexChanged.connect(self.filter)
        col.addWidget(self.state_filter)
        col.addWidget(self.grouping_controls())
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(12)
        self.previews = TracePreviews(self.tree)
        self.tree.setItemDelegateForColumn(1, self.previews)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.tree.setColumnWidth(1, 47)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tree.itemSelectionChanged.connect(self.sync_selection)
        self.tree.itemClicked.connect(self.click_group)
        self.tree.currentItemChanged.connect(self.switch)
        self.tree.itemDoubleClicked.connect(lambda node, _: self.rename() if node.data(0, USER) is not None else None)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.context)
        col.addWidget(self.tree, 1)
        self.batch_button = button("", self.selection_menu, "blue")
        self.batch_button.hide()
        col.addWidget(self.batch_button)
        col.addWidget(self.count)
        self.add_b = button("Участок записи", self.duplicate, "", "plus",
                            "Добавить отдельный расчёт для другого участка этой же записи")
        col.addWidget(self.add_b)
        self.badge = label("Демо  ·  синтетические данные", "flag", True)
        col.addWidget(self.badge)
        return self.left

    def make_chart(self):
        graph = frame()
        col = lay(graph, 9, 5, True)
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        for name, ic in [("Серия", "timeline"), ("Сигнал", "signal"), ("Тренд", "profile")]:
            self.tabs.addTab(icon(ic, colors()["accent_text"]), name)
        self.tabs.setCurrentIndex(1)
        self.tabs.currentChanged.connect(self.view_change)
        self.log = QCheckBox("Лог Y")
        self.log.setToolTip("Логарифмическая шкала скрывает неположительные значения")
        self.log.toggled.connect(self.draw)
        self.all_backgrounds = QCheckBox("Все фоны")
        self.all_backgrounds.setToolTip("Показать фон каждого видимого канала. Если снять отметку, "
                                        "останется фон канала, выбранного в «Обработке». "
                                        "Ctrl+H скрывает или возвращает весь пунктир.")
        self.all_backgrounds.toggled.connect(self.draw)
        self.separate = QCheckBox("По каналам")
        self.separate.setToolTip("Каждый изотоп на своей шкале с общей осью X · Ctrl+L")
        self.separate.toggled.connect(self.toggle_lanes)
        self.heatmap = QCheckBox("Тепловая карта")
        self.heatmap.setToolTip("Каналы по строкам, время по горизонтали. Цвет показывает интенсивность.")
        self.heatmap.toggled.connect(self.toggle_heat)
        self.heat_scale = combo({"channel": "По каждому каналу", "shared": "Общая шкала"})
        self.heat_scale.hide()
        from .plot import heat_key
        self.heat_key = label("")
        self.heat_key.setPixmap(heat_key())
        self.heat_key.setToolTip("Слева минимум, справа максимум. Белый цвет означает пропуск. Наведите мышь на карту для чтения значения.")
        self.heat_key.hide()
        self.heat_scale.currentIndexChanged.connect(self.draw)
        self.plot = Plot()
        self.plot.logToggleRequested.connect(self.log.toggle)
        self.plot.windowsChanged.connect(self.set_windows)
        self.plot.maskSelected.connect(self.edit_masks)
        self.plot.windowsPreviewed.connect(self.show_intervals)
        self.plot.pickChanged.connect(self.pick_changed)
        self.pick_escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self.pick_escape.setEnabled(False)
        self.pick_escape.activated.connect(self.plot.cancel_pick)
        self._previous_hint = None
        self._drag_hint = None
        self.plot.measurementSelected.connect(self.select_segment)
        self.graph_tools = row(self.all_backgrounds, self.heatmap, self.separate, self.log,
                          button("", lambda: self.plot.zoom(0.67), "tiny", "minus", "Уменьшить"),
                          button("", lambda: self.plot.zoom(1.5), "tiny", "plus", "Увеличить"),
                          button("", self.plot.reset_zoom, "tiny", "fit", "Весь диапазон"), spacing=2)
        self.drift_b = button("Коррекция дрейфа", self.drift, "flat", "cal", "До и после коррекции · Ctrl+D")
        tab_row = row(self.tabs, None, self.graph_tools, self.drift_b, spacing=2)
        col.addWidget(tab_row)
        self.legend = QScrollArea()
        self.legend.setWidgetResizable(True)
        self.legend.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.legend.setFixedHeight(39)
        self.legend.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        col.addWidget(self.channel_controls())
        self.mode = combo(SIGNAL_STAGES)
        self.axis = combo({"distance": "Путь, мкм", "time": "Время, с"})
        self.signal_average = combo({})
        self.signal_average.setAccessibleName("Скользящее среднее только на графике")
        self.signal_average.currentIndexChanged.connect(self.draw)
        self.periods = combo({})
        for box in (self.signal_average, self.periods):
            box.setProperty("translateFragments", True)
            box.setSizeAdjustPolicy(box.SizeAdjustPolicy.AdjustToContents)
        self.periods.setAccessibleName("Усреднение профиля и экспорта")
        self.periods.currentIndexChanged.connect(self.period_changed)
        self.mode.currentIndexChanged.connect(self.view_change)
        self.axis.currentIndexChanged.connect(self.draw)
        self.average_label = label("Усреднение", "sub")
        self.compare_button = button("Сравнить…", lambda: self.analysis_tool("compare"), "compare",
                                     "compare", "Открыть сравнение графиков и образцов")
        self.profile_opts = row(self.mode, self.average_label, self.signal_average, self.periods, self.axis,
                                self.compare_button, self.heat_scale, self.heat_key, None)
        self.mode.setMinimumContentsLength(9)
        self.mode.setSizeAdjustPolicy(self.mode.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.mode.setMinimumWidth(128)
        self.mode.setMaximumWidth(315)
        self.mode.currentTextChanged.connect(self.mode.setToolTip)
        self.mode.setToolTip(self.mode.currentText())
        self.profile_opts.layout().setStretch(0, 3)
        self.profile_opts.layout().setStretch(self.profile_opts.layout().count()-1, 2)
        self.trend_channel = combo({})
        self.trend_role = combo({"sample": "Образцы", "reference": "Стандарты", "all": "Все измерения"})
        self.trend_kind = combo({"": "Точки и профили", "spot": "Точки", "profile": "Профили"})
        self.trend_metric = combo(trend_metrics.TITLES)
        self.trend_metric.setAccessibleName("Нижний график тренда")
        self.trend_metric.setToolTip("Показатель нижнего графика. Верхний показывает фон всей серии.")
        self.trend_metric.setMinimumContentsLength(12)
        self.trend_metric.setSizeAdjustPolicy(self.trend_metric.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.trend_metric.setMaximumWidth(228)
        self.trend_group = combo({})
        self.trend_group.setAccessibleName("Материал эталона или внутренний стандарт")
        self.trend_group.setMinimumContentsLength(8)
        self.trend_group.setSizeAdjustPolicy(self.trend_group.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.trend_group.setMaximumWidth(210)
        self.trend_metric.currentIndexChanged.connect(self.change_trend_metric)
        self.trend_group.currentIndexChanged.connect(self.draw)
        self.series_bg = QCheckBox("Устойчивый фон")
        self.series_bg.setToolTip("Соседние окна всей серии с отсевом выбросов. Снять — вернуться к локальному фону.")
        self.series_bg.clicked.connect(self.toggle_background)
        for box in (self.trend_role, self.trend_kind, self.trend_channel):
            box.currentIndexChanged.connect(self.draw)
        self.trend_opts = row(self.trend_channel, self.trend_role, self.trend_kind,
                              self.trend_metric, self.trend_group, None, self.series_bg, spacing=4)
        self.trend_opts.layout().setStretch(3, 5)
        self.trend_opts.layout().setStretch(4, 4)
        col.addWidget(self.trend_opts)
        col.addWidget(self.profile_opts)
        self.plot_frame = frame("plotFrame")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setMinimumHeight(200)
        scroll.setWidget(self.plot)
        self.plot_scroll = scroll
        self.plots = PlotWorkspace(self, scroll)
        tab_row.layout().insertWidget(1, self.plots.gallery_button)
        self.trend_plot = DriftPlot()
        self.trend_plot.selected.connect(self.select_region)
        self.trend_plot.activated.connect(self.open_measurement)
        frame_layout = lay(self.plot_frame, 3)
        frame_layout.addWidget(self.plots)
        frame_layout.addWidget(self.trend_plot)
        col.addWidget(self.plot_frame, 1)
        self.plot_info = label("", "sub", True)
        col.addWidget(self.plot_info)
        return graph

    def make_table(self):
        results = self.results_dialog = Dialog(self, layout_key="results")
        results.setWindowTitle("Результаты аналитической серии")
        results.resize(1050, 670)
        results.setSizeGripEnabled(True)
        self.results_panel = ResultsPanel(self)
        lay(results, 10, 6, True).addWidget(self.results_panel)
        container = QWidget()
        box = lay(container, 0, 6, True)
        self.result_title = label("Результаты", "heading")
        self.selection = label("", "sub")
        self.longerich_b = button("Longerich (1996)…", self.longerich_action.trigger, "blue", "cal",
                                  "Концентрации в ppm по Longerich et al., 1996. Расчёт по парам и погрешности.")
        box.addWidget(row(self.result_title, self.selection, None, self.longerich_b,
                          button("Копировать", self.copy_table, "flat", "copy", "Скопировать таблицу")))
        self.table = table(["Канал", "Фон", "Среднее", "Чистый", "SD", "RSD, %", "К ВС", "ppm", "2SE, CPS"],
                           "measurement.results", (99, 85, 92, 92, 81, 80, 75, 80, 87))
        self.table.horizontalHeaderItem(7).setToolTip(
            "Концентрация по Longerich et al., 1996. Звёздочкой отмечены заданные значения.")
        self.table.horizontalHeaderItem(8).setToolTip(
            "Две стандартные ошибки среднего чистого сигнала при фиксированном фоне. "
            "Независимые отсчёты, без вклада калибровки.")
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.currentCellChanged.connect(self.change_channel)
        self.table.setMinimumHeight(92)
        card = frame("formula")
        details = lay(card, 11, 6, True)
        self.calc_header = label("", "heading")
        self.normalization_header = label("", "heading", True)
        self.calc_text, self.note = label("", "", True), label("", "", True)
        self.note.setProperty("keepText", True)
        sides = []
        for heading, body in ((self.calc_header, self.calc_text), (self.normalization_header, self.note)):
            side = QWidget()
            sides.append(side)
            layout = lay(side, 0, 5, True)
            layout.addWidget(heading)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.viewport().setAutoFillBackground(False)
            scroll.setWidget(body)
            body.setAutoFillBackground(False)
            body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            body.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            layout.addWidget(scroll, 1)
        self.normalization_scroll = scroll
        details.addWidget(panels.split("results.calculation", sides, [340, 610]))
        box.addWidget(panels.split("results.measurement", [self.table, card], [385, 180], vertical=True), 1)
        self.results_panel.attach_details(container)
        self.results_panel.show_details()
        self.regions = Regions(self)
        self.regions.selected.connect(self.select_region)
        self.regions.included.connect(self.include_regions)
        self.regions.hide()
        return self.regions

    def show_results(self):
        self.results_panel.refresh()
        self.results_dialog.show()
        self.results_dialog.raise_()
        self.results_dialog.activateWindow()

    def show_regions(self, show):
        self.regions.setVisible(show)
        if show:
            self.regions.sync(self.shell, self.index)
            self.center.initialize(self.center.defaults)

    def select_region(self, index):
        if not self.refreshing and self.index != index:
            self.index = index
            self.refresh()
            self.tree.scrollToItem(self.tree.currentItem())

    def include_regions(self, indices, enabled):
        indices = [i for i in indices if not self.a.items[i].get("unmarked")]
        if not indices:
            self.message("Сначала задайте фон и сигнал.")
            return
        try:
            self.shell.include_regions(indices, enabled)
            self.message(("Включено в сводку" if enabled else "Исключено из сводки") +
                         f"   ·   {len(indices)}   ·   Отмена Ctrl+Z")
        except ValueError as exc:
            self.regions.analysis = None
            self.error(exc)
        self.refresh()

    def make_inspector(self):
        self.right = QScrollArea()
        self.right.setMinimumWidth(245)
        self.right.setWidgetResizable(True)
        content = frame("rightBody")
        self.right.setWidget(content)
        col = lay(content, 12, 9, True)
        self.name = label("", "sampleTitle", True)
        col.addWidget(row(self.name, None, button("", self.rename, "tiny", "edit", "Переименовать измерение")))
        self.filename = label("", "sub", True)
        self.filename.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        col.addWidget(self.filename)
        self.binding_info = label("", "sub", True)
        self.binding_button = button("Привязка эталонов…", self.bind_standards, "flat", "ref",
                                     "Выбрать внешние эталоны, ВС и содержание в ppm · Ctrl+K")
        col.addWidget(self.binding_info)
        col.addWidget(self.binding_button)
        col.addWidget(frame("rule"))
        self.blank_note = label("Для холостой пробы используется вся запись.", "sub", True)
        col.addWidget(self.blank_note)
        self.interval_lock = QCheckBox("Защита принятых границ")
        self.interval_lock.setToolTip("Защищает фон и сигнал всех подтверждённых измерений до конца сеанса. "
                                      "Снимите флажок, чтобы снова менять границы.")
        self.interval_lock.toggled.connect(self.toggle_interval_lock)
        col.addWidget(self.interval_lock)
        self.bounds = QWidget()
        b = lay(self.bounds, 0, 10, True)
        self.auto_button = button("Авто…", self.auto_menu, "flat", "auto",
                                  "Предложить фон и сигнал для текущей записи, выделенных или всей серии")
        b.addWidget(row(label("Интервалы", "heading"), None, self.auto_button))
        self.window_list = combo({})
        self.window_list.setProperty("translateFragments", True)
        self.window_list.setSizeAdjustPolicy(self.window_list.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.window_list.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.window_list.setAccessibleName("Участок записи")
        self.window_list.setToolTip("У каждого участка свои границы фона и сигнала и отдельная строка результата.")
        self.window_list.activated.connect(self.select_window)
        b.addWidget(self.window_list)
        self.same_signal = label("Границы сигнала совпадают с другим участком. Передвиньте их или удалите копию в «Областях».",
                                 "flag", True)
        b.addWidget(self.same_signal)
        self.pick_buttons = {}
        for key, title, color in (("bg", "Выбрать фон", "#58669c"), ("signal", "Выбрать сигнал", "#047d70")):
            pick = button(title, lambda k=key: self.pick_window(k))
            pick.setCheckable(True)
            pick.setToolTip(f"{title} на графике левой кнопкой мыши. Esc — отмена.\n"
                            "Чтобы передвинуть готовое окно, потяните за его название над графиком.")
            pick.setStyleSheet(f"QPushButton {{padding:4px 5px;border-left:3px solid {color};}}"
                               f"QPushButton:checked {{background:{color};border-color:{color};color:white;}}")
            self.pick_buttons[key] = pick
        b.addWidget(row(*self.pick_buttons.values(), spacing=4))
        self.pick_buttons["mask"] = button("Исключить участок", lambda: self.pick_window("mask"), "excludeRange")
        self.pick_buttons["mask"].setCheckable(True)
        self.mask_list = button("", self.edit_masks, "flat", hint="Изменить границы или удалить исключение")
        b.addWidget(self.pick_buttons["mask"])
        b.addWidget(self.mask_list)
        self.background_alert = button("", lambda: self.processor.open_background(), symbol="warning")
        self.background_alert.setProperty("keepText", True)
        self.background_alert.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.background_alert.hide()
        b.addWidget(self.background_alert)
        self.inputs = {}
        self.durations = {}
        self.counts = {}
        self.focus_buttons = {}
        for key, title in (("bg", "Фон"), ("signal", "Сигнал")):
            card = frame("interval")
            grid = QGridLayout(card)
            grid.setContentsMargins(10, 8, 10, 10)
            grid.setHorizontalSpacing(8)
            grid.setVerticalSpacing(5)
            self.counts[key] = label("", "sub")
            self.focus_buttons[key] = button("", lambda k=key: self.focus_window(k), "tiny", "fit",
                                             "Приблизить окно на графике · " + title)
            grid.addWidget(row(label(title, key+"Window"), None, self.counts[key], self.focus_buttons[key]),
                           0, 0, 1, 2)
            for j, (field, caption) in enumerate((("start", "Начало, с"), ("end", "Конец, с"))):
                grid.setColumnStretch(j, 1)
                grid.addWidget(label(caption, "sub"), 1, j)
                edit = QLineEdit()
                edit.setAccessibleName(title + " · " + caption)
                edit.editingFinished.connect(lambda k=key, f=field, e=edit: self.set_field(k, f, e))
                self.inputs[key, j] = edit
                grid.addWidget(edit, 2, j)
            duration = QLineEdit()
            duration.setAccessibleName(title + " · Длительность, с")
            duration.setToolTip("Изменить конец окна, сохранив начало. Привязка к ближайшему отсчёту.")
            duration.editingFinished.connect(lambda k=key: self.set_field(k, "duration", self.durations[k]))
            self.durations[key] = duration
            grid.addWidget(label("Длительность, с", "sub"), 3, 0)
            grid.addWidget(duration, 3, 1)
            b.addWidget(card)
        self.proposal = label("Проверьте границы", "flag", True)
        b.addWidget(self.proposal)
        self.accept_next = button("Принять и далее", self.accept_continue, "primary", "check")
        b.addWidget(self.accept_next)
        b.addWidget(button("Интегрирование серии…", self.integration, "", "cal",
                           "Задать интервалы стандартам и образцам · Ctrl+G"))
        self.stability_button = button("Стабильность каналов", lambda: None, "flat", "down")
        self.stability_button.setCheckable(True)
        self.stability_label = label("", "sub", True)
        self.stability_label.setToolTip("Стандартная ошибка среднего исходных CPS, делённая на модуль среднего. "
                                       "Учитываются исключения сигнала. Высокое значение возможно при неоднородности.")
        self.stability_label.hide()
        self.stability_button.toggled.connect(self.stability_label.setVisible)
        self.stability_button.toggled.connect(lambda: self.update_stability())
        b.addWidget(self.stability_button)
        b.addWidget(self.stability_label)
        col.addWidget(self.bounds)
        col.addStretch(1)
        self.inspector = QTabWidget()
        self.inspector.setMinimumWidth(252)
        self.inspector.tabBar().setObjectName("inspectorTabs")
        self.inspector.tabBar().setExpanding(True)
        self.inspector.addTab(self.right, "Интервалы")
        editor = QScrollArea()
        editor.setWidgetResizable(True)
        self.processor = ProcessingPanel(self)
        self.processor.setObjectName("rightBody")
        editor.setWidget(self.processor)
        self.inspector.addTab(editor, "Обработка")
        self.sync_guide()
        self.inspector.currentChanged.connect(lambda _: self.plot.cancel_pick())
        return self.inspector

    def select_window(self, row_index):
        index = self.window_list.itemData(row_index)
        if index is not None:
            self.select_region(index)
            self.show_window_view()

    def show_window_view(self):
        self.plots.leave_gallery()
        tab = self.tabs.currentIndex()
        if tab == 2 or (tab == 1 and (self.mode.currentData() == "ppm" or self.plot._error)):
            self.open_raw()

    def open_raw(self):
        self.mode.setCurrentIndex(0)
        self.tabs.setCurrentIndex(1)

    def toggle_interval_lock(self, enabled):
        self.session.lock_intervals = enabled
        if self.a.items:
            self.plot.cancel_pick()
            self.sync_interval_lock()
            self.show_intervals()
            self.draw()

    def sync_interval_lock(self):
        locked = self.session.intervals_locked(self.index)
        with QSignalBlocker(self.interval_lock):
            self.interval_lock.setChecked(self.session.lock_intervals)
        self.plot.intervals_locked = locked
        self.auto_button.setEnabled(not self.blank and not locked)
        for key, pick in self.pick_buttons.items():
            pick.setEnabled(not self.blank and (not self.unmarked if key == "mask" else not locked))
        for key in self.durations:
            for edit in (self.inputs[key, 0], self.inputs[key, 1]):
                edit.setReadOnly(locked)
            self.durations[key].setReadOnly(locked or not self.item[key])
            self.focus_buttons[key].setEnabled(bool(self.item[key]))

    def pick_window(self, key):
        if key != "mask" and self.plot.intervals_locked:
            self.message(LOCKED_INTERVALS)
            return
        self.plots.leave_gallery()
        if self.plot.picking == key:
            self.plot.cancel_pick()
            return
        if not self.blank:
            if self.tabs.currentIndex() != 0:
                self.open_raw()
            self.plot.pick_window(key)
        if not self.plot.picking:
            self.pick_buttons[key].setChecked(False)
            self.message("Для выделения выберите запись с исходным сигналом.")

    def pick_changed(self, key, hint):
        for name, pick in self.pick_buttons.items():
            pick.setChecked(name == key)
        self.pick_escape.setEnabled(bool(key))
        if key:
            if self._previous_hint is None:
                self._previous_hint = self.plot_info.text()
            self.plot_info.setText(hint)
        elif self._previous_hint is not None:
            self.plot_info.setText(self._previous_hint)
            self._previous_hint = None
            self.show_intervals()

    def focus_window(self, key):
        self.show_window_view()
        self.plot.focus_window(key)

    def show_intervals(self, bounds=None):
        self.update_stability(bounds)
        windows = self.shell.window_info(self.index, bounds)
        for key in self.durations.keys() - windows.keys():
            self.counts[key].setText("—")
            for field in (self.inputs[key, 0], self.inputs[key, 1], self.durations[key]):
                field.clear()
                field.setToolTip("Выберите интервал на графике")
        if not self.plot.picking:
            preview = self.shell.interval_preview(self.index, self.channel, bounds)
            if preview:
                if self._drag_hint is None:
                    self._drag_hint = self.plot_info.text()
                name = "Фон" if preview["key"] == "bg" else "Сигнал"
                hint = (f"{name} · {isotope(self.channel)} · среднее исходных CPS   "
                        f"{shown(preview['before'], 6)}  →  {shown(preview['after'], 6)}")
                if preview["peak_channel"]:
                    hint += (f"   ·   Новый максимум {isotope(preview['peak_channel'])} "
                             f"×{shown(preview['peak_ratio'], 4)}")
                self.plot_info.setText(hint + "   ·   Esc — отмена")
            elif self._drag_hint is not None:
                self.plot_info.setText(self._drag_hint)
                self._drag_hint = None
        for key, values in windows.items():
            self.counts[key].setText(f'{values["count"]} отсч.')
            for attr, field in (("start", self.inputs[key, 0]), ("end", self.inputs[key, 1]),
                                ("duration", self.durations[key])):
                field.setText(f"{values[attr]:.2f}".rstrip("0").rstrip("."))
                field.setToolTip(f"{values[attr]:.15g} с" + ("\n" + LOCKED_INTERVALS if self.plot.intervals_locked else ""))
                field.setCursorPosition(0)

    def event(self, event):
        handled = super().event(event)
        if event.type() == QEvent.Type.ApplicationPaletteChange and hasattr(self, "_palette_timer"):
            self._palette_timer.start()
        return handled

    def _palette_changed(self, *_):
        # The platform may announce its scheme before Qt has installed the new palette.
        self._palette_timer.start()

    def set_ui_scales(self, text, buttons):
        self.ui_scales = (text, buttons)
        self.apply_appearance()

    def apply_appearance(self):
        palette = colors()
        css = theme(*self.ui_scales, palette=palette)
        if self.styleSheet() == css:
            return
        self.setStyleSheet(css)
        scale = self.ui_scales[1] / 100
        self.sidebar_edge.setFixedSize(round(18 * scale), round(54 * scale))
        self.previews.normal = QColor(palette["accent_text"])
        self.previews.selected = QColor(palette["selection_text"])
        if self._nodes:
            self.sync_review()
        self.tree.viewport().update()
        for widget in self.findChildren(QPushButton):
            symbol = widget.property("actionSymbol")
            if symbol:
                set_symbol(widget, symbol, palette)
        for i, symbol in enumerate(("timeline", "signal", "profile")):
            self.tabs.setTabIcon(i, icon(symbol, palette["accent_text"]))
        self.start_mark.setPixmap(icon("signal", palette["accent_text"]).pixmap(54, 54))
        self.toolbar_layout.refresh()
        self.scale_legend()

    def scale_legend(self):
        height = max(20, round(max(22*self.ui_scales[0], 20*self.ui_scales[1])/100))
        self.legend.setFixedHeight(height+19)
        for key in getattr(self, "legend_buttons", {}).values():
            key.setFixedHeight(height)

    def available_languages(self):
        return {"en": "English", **{code: pack["title"] for code, pack in self._languages.items()}}

    def set_ui_language(self, code):
        from . import language
        self.ui_language = code if code in self._languages else "en"
        pack = self._languages.get(self.ui_language, {})
        language.apply(self, self.ui_language, pack.get("translations"))
        if getattr(self, "_plugin_dialog", None) is not None:
            self._plugin_dialog.refresh_languages()
        self.toolbar_layout.set_labels(language.tr)
        command_palette.refresh_pins(self)
        if self._periodic_dialog:
            self._periodic_dialog.retranslate()
        for guide in (self.guide, self.empty_guide):
            if guide:
                guide.retranslate()
        if self.statusBar().currentMessage() and hasattr(self, "_status_source"):
            self.message(self._status_source)
        if self._comparison:
            self._comparison.sync_language()
        self.update_graph_settings("language")

    def update_graph_settings(self, key):
        options = graph_settings()
        if key == "log":
            return  # The initial scale applies to the next import.
        for widget in self.findChildren(QWidget):
            if hasattr(widget, "set_graph_settings"):
                widget.set_graph_settings(options)

    def start_page(self):
        page = QWidget()
        col = lay(page, 24, 12, True)
        col.addStretch(3)
        self.start_mark = label()
        self.start_mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        col.addWidget(self.start_mark)
        self.empty_title = label("Новый проект", "settingsHeading", True)
        self.empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        col.addWidget(self.empty_title)
        hint = label("Перетащите сюда файлы измерений или проект Ablate", "sub", True)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        col.addWidget(hint)
        col.addSpacing(5)
        col.addWidget(row(None, button("Открыть проект…", self.open_dialog, "", "folder"),
                          button("Импортировать измерения…", self.import_dialog, "primary", "upload"),
                          None, spacing=10))
        col.addWidget(row(None, label("CSV   ·   TSV   ·   TXT   ·   PXP   ·   ZIP   ·   RAR   ·   ACF", "sub"), None))
        self.guide_start = button("Гид по обработке", self.open_guide, "flat")
        self.guide_start.setVisible(bool(self.guide_packs))
        col.addWidget(row(None, self.guide_start, None))
        col.addStretch(4)
        return page

    def update_availability(self):
        has_data = bool(self.a.items)
        self.start.setVisible(not has_data)
        self.start_row.setVisible(not has_data)
        if has_data and self.empty_guide and not self.empty_guide.isHidden():
            if self.guide:
                self.guide.task.setCurrentIndex(self.empty_guide.task.currentIndex())
                self.guide.mode.setCurrentIndex(self.empty_guide.mode.currentIndex())
                self.inspector.setCurrentWidget(self.guide)
            self.empty_guide.hide()
        self.main_split.setVisible(has_data)
        self.review_bar.setVisible(has_data)
        self.protocol_action.setEnabled(has_data)
        self.qa_action.setEnabled(has_data)
        for control in self.data_controls:
            control.setEnabled(has_data)
        self.palette_action.setEnabled(True)
        self.export_menu.setEnabled(has_data)
        for action in self.plugin_menu.actions():
            if action is not self.plugin_action and not action.isSeparator() and not action.property("offlineReference"):
                action.setEnabled(has_data)

        command_palette.refresh_pins(self)

    def show_empty(self):
        self.nav.sync()
        self.plots.clear()
        self.index, self.channel, self.hidden = 0, "", set()
        self._series_raw = None
        self.colors, self.rows = {}, {}
        self.processor.stop()
        self.results_dialog.hide()
        self.review = review.Review()
        self._tree_analysis = None
        self._nodes.clear()
        self.inspection_indices.clear()
        self.state_filter.setCurrentIndex(0)
        self.state_filter.set_counts({})
        self.results_panel.refresh()
        self.tree.clear()
        self.previews.bind(self.session.plots)
        self.table.setRowCount(0)
        self.plot.cancel_pick(restore=False)
        self.plot.set_data([], {}, {}, "", "", error="")
        self.empty_title.setText(self.a.settings["name"])
        self.setWindowTitle("Ablate   ·   LA-ICP-MS   —   " + self.a.settings["name"] + (" *" if self.dirty else ""))
        self.status.setText(f"Измерений  0    ·    Scientific Core {self._core_caption}")

    def sync_averaging(self):
        s = self.item
        self.profile_periods = period_options(s, self.trace)
        self.profile_warning = configure_periods(self.periods, s, self.profile_periods)
        self._average_context = None

    def sync_display_average(self):
        series = self.tabs.currentIndex() == 0
        mode = self.mode.currentData()
        context = (series, mode == "raw")
        if self._average_context == context:
            return
        self._average_context = context
        s = self.item
        if series:
            available = set(PERIODS) - {0}
            for i, item in enumerate(self.a.items):
                if mode != "raw" and item.get("role") == "blank":
                    continue
                available.intersection_update(period_options(item, self.a.trace(i), full_record=True))
                if not available:
                    break
            else:
                if mode != "raw" and all(item.get("role") == "blank" for item in self.a.items):
                    available.clear()
        else:
            available = period_options(s, self.trace, full_record=True)
        box = self.signal_average
        with QSignalBlocker(box):
            previous = box.currentData()
            box.clear()
            box.addItem("Без усреднения", 0)
            for n in (3, 5, 11, 21):
                box.addItem(samples_text(n), n)
            for periods in sorted(available):
                box.addItem(PERIODS[periods] + " лазера", f"p{periods}")
            box.setCurrentIndex(max(0, box.findData(previous)))
        frequency = (f"Частота лазера {shown(s['laser'])} Гц." if s["laser"] else
                     "Для периодов укажите частоту лазера в параметрах измерения.")
        if series:
            frequency = ("На границе записей усреднение начинается заново. Для усреднения по периодам "
                         "частота и подходящий шаг нужны у каждой обрабатываемой записи.")
        elif s["laser"] and not available:
            frequency += " Проверьте равномерность шага и длину записи."
        box.setToolTip("Скользящее среднее только на графике. У краёв окно сужается. "
                       "Сначала усредняются чистые сигналы, затем вычисляется отношение к ВС. "
                       "Результаты и профиль не меняются. " + frequency)

    def update_storage(self):
        draft = self.session.history.draft
        if self.path:
            title, tip = "ACF", str(self.path)
        elif draft is None:
            title = tip = ""
        elif draft.error:
            title = "Только в памяти"
            tip = "Не удалось записать черновик. Сохраните проект через Ctrl+S." + "\n" + draft.error
        else:
            title = "Черновик"
            tip = "При закрытии без сохранения черновик удалится." + "\n" + str(draft.path)
        self.storage_badge.setText(title)
        self.storage_badge.setToolTip(tip)
        self.storage_badge.setVisible(bool(title))

    def refresh(self):
        self.refreshing = True
        try:
            a = self.a
            self.update_storage()
            self.update_availability()
            if self._comparison:
                self._comparison.sync_project()
            if not a.items:
                self.show_empty()
                return
            self.index = min(self.index, len(a.items)-1)
            s = self.item
            self.setWindowTitle(f"Ablate   ·   LA-ICP-MS   —   {a.settings['name']}" + (" *" if self.dirty else ""))
            keys = list(dict.fromkeys(c for tr in a.raw["traces"] for c in tr["channels"]))
            self.colors = {c: PALETTE[j % len(PALETTE)] for j, c in enumerate(keys)}
            self.bind_groups()
            if not self.visible_channels:
                self.hidden.discard(next(iter(self.trace["channels"])))
            if self.channel not in self.trace["channels"] or self.channel in self.hidden:
                self.channel = self.visible_channels[0]
            self.undo_b.setEnabled(self.session.history.can_undo)
            self.redo_b.setEnabled(self.session.history.can_redo)
            self.undo_action.setEnabled(self.session.history.can_undo)
            self.redo_action.setEnabled(self.session.history.can_redo)
            self.badge.setVisible(a.raw["demo"])
            self.project_name.setText(a.settings["name"])
            self.project_name.setToolTip(a.settings["name"])
            self.count.setText(f"Измерений  {len(a.items)}   ·   каналов  {len(keys)}")
            self.name.setText(s["name"] + ("" if self.unmarked or s.get("included", True) else "   ·   вне сводки"))
            self.filename.setText(self.trace["source"])
            self.binding_info.setText(self.binding_text(self.index))
            self.binding_info.setVisible(bool(self.binding_info.text()))
            self.binding_button.setVisible(not self.blank)
            trend_key = self.trend_channel.currentData() if self.tabs.currentIndex() == 2 else self.channel
            with QSignalBlocker(self.trend_channel):
                self.trend_channel.clear()
                for key in keys:
                    self.trend_channel.addItem(isotope(key), key)
                self.trend_channel.setCurrentIndex(max(0, self.trend_channel.findData(trend_key or self.channel)))
            self.bounds.setHidden(self.blank)
            self.sync_interval_lock()
            self.blank_note.setVisible(self.blank)
            self.window_list.clear()
            related = [(i, area) for i, area in enumerate(a.items)
                       if area["trace"] == s["trace"] and area.get("role") != "blank"]
            for n, (index, area) in enumerate(related, 1):
                span = "–".join(f"{self.trace['time'][k]:.2f}" for k in area["signal"])
                self.window_list.addItem(f"Участок {n} из {len(related)}  ·  " + (span + " с" if span else "—"), index)
                self.window_list.setItemData(n-1, area["name"], Qt.ItemDataRole.ToolTipRole)
            self.window_list.setCurrentIndex(self.window_list.findData(self.index))
            self.window_list.setVisible(len(related) > 1)
            self.same_signal.setVisible(any(i != self.index and area["signal"] == s["signal"]
                                            for i, area in related))
            self.show_intervals()
            ready = not (self.blank or self.unmarked)
            self.add_b.setEnabled(ready)
            self.processing_action.setEnabled(ready)
            if not ready and self.inspector.currentIndex() == 1:
                self.inspector.setCurrentIndex(0)
            self.inspector.setTabEnabled(1, ready)
            self.stability_button.setEnabled(ready)
            self.stability_label.setVisible(ready and self.stability_button.isChecked())
            self.integration_action.setEnabled(not self.blank)
            self.iolite_view.setEnabled(bool(a.raw.get("iolite")))
            self.iolite_export.setEnabled(bool(a.raw.get("iolite")))
            self.sync_averaging()
            self.proposal.setVisible(s["auto"])
            self.proposal.setText(("Выберите сигнал" if s["bg"] else "Выберите фон" if s["signal"] else
                                   "Задайте фон и сигнал вручную или нажмите «Авто».")
                                  if self.unmarked else "Проверьте границы")
            self.accept_next.setVisible(not self.unmarked)
            self.mask_list.setVisible(bool(s.get("masks")))
            self.mask_list.setText(f"Исключённые участки · {len(s.get('masks', []))}…")
            self.profile_action.setEnabled(ready)
            self.fft_action.setEnabled(not self.unmarked)
            if not ready and self.tabs.currentIndex() == 1:
                self.mode.setCurrentIndex(0)
            if self.tabs.currentIndex() == 2:
                a.trend_summary()
            self.fill_table()
            before_status = self.review.status(self.index) if self.review.analysis is a else None
            self.review.update(a, self.index, self.rows)
            self.guide_decisions.bind(a)
            self.review.accepted_auto = self.guide_decisions.accepted_auto
            self.fill_tree()
            if before_status and before_status != self.review.status(self.index):
                self.sync_review()
            else:
                self.accept_next.setText("Принять и далее" if self.item.get("auto") else "Далее")
                self.accept_next.setEnabled(self.item.get("included", True))
            if self.results_dialog.isVisible():
                self.results_panel.refresh()
            self.processor.sync()
            if self.regions_b.isChecked():
                self.regions.sync(self.shell, self.index)
            background = a.settings.get("drift", {}).get("background")
            self.series_bg.setChecked(background in ("robust", "poisson"))
            self.series_bg.setText("Редкий счёт" if background == "poisson" else "Устойчивый фон")
            state = "Редкий счёт по серии    ·    " if background == "poisson" else (
                "Устойчивый фон серии    ·    " if background == "robust" else
                "Коррекция дрейфа    ·    " if a.settings.get("drift") else "")
            self.status.setText(state + f"{len(self.trace['time'])} отсч.    ·    Scientific Core {self._core_caption}    ·    Ревизия {self.session.history.revision}")
        finally:
            self.refreshing = False
            for guide in (self.guide, self.empty_guide):
                if guide:
                    guide.schedule()
        self.view_change()

    def fill_tree(self):
        mode = self.grouping.currentData()
        groups_key = (mode, tuple(self.review_status()) if mode == "state" else ())
        if self._tree_analysis is self.a and self._tree_groups == groups_key:
            with QSignalBlocker(self.tree):
                if self.tree.currentItem() is not self._nodes[self.index]:
                    self.tree.setCurrentItem(self._nodes[self.index])
            self.sync_selection()
            return
        selected = self.selected_indices() if (self._tree_analysis is not None
                   and self._tree_analysis.raw is self.a.raw and len(self._nodes) == len(self.a.items)) else []
        if self._tree_analysis is not self.a:
            self.inspection_indices.clear()
            if self.state_filter.currentData() == "warnings" and self._check_options:
                # The inspection was explicitly requested. Recheck the edited series
                # with the same criteria instead of dropping the active filter.
                from .inspection import inspect_series
                self.inspection_indices = {i for i, _, _ in inspect_series(
                    self.a, self.review_status(), **self._check_options)}
        self._tree_analysis, self._tree_groups = self.a, groups_key
        blocker = QSignalBlocker(self.tree)
        self._nodes.clear()
        state = {self.tree.topLevelItem(i).data(0, USER+1): self.tree.topLevelItem(i).isExpanded()
                 for i in range(self.tree.topLevelItemCount())}
        scroll = self.tree.verticalScrollBar().value()
        self.tree.clear()
        self.previews.bind(self.session.plots)
        for kind, title, members in groups.group_rows(self.a, mode, self._marks, groups_key[1]):
            group = QTreeWidgetItem([title])
            group.setData(0, USER+1, kind)
            group.setFlags(group.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            font = group.font(0)
            font.setBold(True)
            group.setFont(0, font)
            current = None
            for i in members:
                s = self.a.items[i]
                prefix = "★ " if i in self.a.references else "" if s.get("included", True) or s.get("unmarked") else "○ "
                if self.tags_for(i).get("favorite"):
                    prefix = "♥ " + prefix
                node = QTreeWidgetItem(group, [prefix+s["name"]])
                self._nodes[i] = node
                node.setToolTip(0, (f"{s['name']}  ·  {self.a.trace(i)['source']}\n" + self.binding_text(i)).strip())
                node.setData(0, USER, i)
                node.setData(1, USER, s["trace"])
                if i == self.index:
                    current = node
            if group.childCount():
                self.tree.addTopLevelItem(group)
                group.setText(0, title+"   "+str(group.childCount()))
                group.setExpanded(state.get(kind, True) or current is not None)
                if current is not None:
                    self.tree.setCurrentItem(current)
        if len(selected) > 1:
            with QSignalBlocker(self.tree):
                for i in selected:
                    self._nodes[i].setSelected(True)
        blocker.unblock()
        self.sync_review()
        self.tree.verticalScrollBar().setValue(scroll)

    def filter(self, *, after_review=False):
        # A filter signal may arrive after switching sessions but before
        # fill_tree has replaced the previous measurement indices.
        if self._tree_analysis is not self.a:
            return
        if (self._nodes and self.grouping.currentData() == "state" and
                self._tree_groups != ("state", tuple(self.review_status()))):
            self.fill_tree()
            return
        q = self.search.text().casefold()
        status = self.state_filter.currentData()
        favorites = self.favorites_button.isChecked()
        counts = {"all": 0, "warnings": 0}
        blocker = QSignalBlocker(self.tree)
        visible = 0
        for i in range(self.tree.topLevelItemCount()):
            group = self.tree.topLevelItem(i)
            total = 0
            for j in range(group.childCount()):
                node = group.child(j)
                index = node.data(0, USER)
                state = node.data(0, USER+2)
                flagged = index in self.inspection_indices
                marks = self.tags_for(index)
                tags = [s.casefold() for s in marks.get("tags", [])]
                found = (q[1:] in tags if q.startswith("#") else
                         q in node.toolTip(0).casefold() or q in marks.get("sample", "").casefold()
                         or any(q in s for s in tags))
                match = found and (not favorites or marks.get("favorite"))
                if match:
                    counts["all"] += 1
                    counts["warnings"] += flagged
                    counts[state] = counts.get(state, 0) + 1
                node.setHidden(not match or not (status in ("all", state) or status == "warnings" and flagged))
                total += not node.isHidden()
            group.setHidden(not total)
            visible += total
            if q or status != "all" or favorites:
                group.setExpanded(True)
        blocker.unblock()
        if after_review and self.state_filter.exhausted(counts):
            # Changing the state triggers a second pass with search and favorites intact.
            self.state_filter.setCurrentIndex(0)
            return
        self.state_filter.set_counts(counts)
        n = len(self.a.items)
        self.count.setText(f"Измерений  {visible} / {n}   ·   каналов  {len(self.colors)}" if visible < n
                           else f"Измерений  {n}   ·   каналов  {len(self.colors)}")
        self.sync_selection()
        if not self.refreshing and self.plots.gallery.isVisible():
            self.plots.gallery.refresh()

    def fill_table(self):
        from .language import tr
        from .local_background_dialog import channel_tip, negative_forecast
        t = self.table
        self.result_title.setText(self.item["name"])
        self.rows = {} if self.unmarked else self.a.results(self.index)
        t.horizontalHeaderItem(7).setText(units.title(self.unit))
        if self.unmarked:
            t.setRowCount(0)
            self.selection.setText(tr("Без разметки"))
            self.show_calc()
            return
        n = len(self.trace["time"]) if self.blank else self.item["signal"][1] - self.item["signal"][0] + 1
        self.selection.setText(f"  ·  N = {n}   ·   CPS")
        if self.item.get("masks"):
            self.selection.setText(f"  ·  N = {self.rows[self.channel].get('n', n)}   ·   CPS")
        t.setRowCount(len(self.rows))
        ic = cal.primary(self.a, self.index)
        t.horizontalHeaderItem(6).setText("/ "+isotope(ic) if ic else "К ВС")
        for j, (c, data) in enumerate(self.rows.items()):
            for k, key in enumerate(("channel", *_RESULT_FIELDS)):
                value = units.convert(data.get(key), self.unit) if key == "ppm" else data.get(key)
                txt = shown(value, 5)
                if not k:
                    txt = isotope(c)
                elif k == 7 and data.get(key) is not None and (c in cal.selected_internals(self.a, self.index) or self.index in self.a.references):
                    txt += " *"
                cell = QTableWidgetItem(txt)
                if not k:
                    cell.setData(USER, c)
                    marker = QPixmap(10, 10)
                    marker.fill(QColor(self.colors[c]))
                    cell.setIcon(QIcon(marker))
                    if data.get("status") or negative_forecast(data):
                        cell.setText(txt + "  ⚠")
                    cell.setToolTip(channel_tip(c, data))
                else:
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if key == "ppm" and value is None:
                        cell.setToolTip(tr(review.missing_reason(self.a, self.index, c, data)))
                    else:
                        cell.setToolTip(str(value) if value is not None else tr("Нет расчёта"))
                t.setItem(j, k, cell)
        t.setCurrentCell(list(self.rows).index(self.channel), 0)
        self.show_calc()

    def copy_table(self):
        t = self.table
        grid = [[t.horizontalHeaderItem(i).text() for i in range(t.columnCount())]]
        for k, r in self.rows.items():
            vals = [units.convert(r.get(c), self.unit) if c == "ppm" else r.get(c) for c in _RESULT_FIELDS]
            grid.append([k]+[str(v).replace(".", ",") if v is not None else "" for v in vals])
        QApplication.clipboard().setText("\n".join("\t".join(line) for line in grid))
        self.message("Таблица скопирована")

    def change_channel(self, r, *_):
        if not self.refreshing and 0 <= r < len(self.rows):
            cell = self.table.item(r, 0)
            if cell is None or cell.data(USER) not in self.rows:
                return
            self.channel = cell.data(USER)
            if not self.blank:
                self.processor.channel.setCurrentIndex(self.processor.channel.findData(self.channel))
                self.processor.display()
            if self.tabs.currentIndex() == 2:
                self.trend_channel.setCurrentIndex(self.trend_channel.findData(self.channel))
            elif self.plots.pinned or self.all_backgrounds.isVisible() and not self.all_backgrounds.isChecked():
                self.draw()
            self.show_calc()

    def show_heatmap(self):
        if not self.a.items:
            return
        show = (self.tabs.currentIndex() == 2 or self.plots.gallery_active
                or not self.heatmap.isChecked())
        self.plots.leave_gallery()
        if self.tabs.currentIndex() == 2:
            self.tabs.setCurrentIndex(1)
        self.heatmap.setChecked(show)
        self.sync_heat_action()

    def sync_heat_action(self):
        self.heat_action.setChecked(self.heatmap.isChecked() and self.tabs.currentIndex() != 2
                                    and not self.plots.gallery_active)

    def view_change(self):
        if self.refreshing or not self.a.items:
            return
        self.plot.cancel_pick(restore=False)
        k = self.tabs.currentIndex()
        trend = k == 2
        self.graph_tools.setVisible(not trend)
        self.drift_b.setVisible(trend)
        self.channel_bar.setVisible(not trend)
        self.legend.setVisible(not trend)
        self.trend_opts.setVisible(trend)
        self.trend_plot.setVisible(trend)
        self.plots.setVisible(not trend)
        self.profile_opts.setVisible(not trend)
        if (self.blank or self.unmarked) and k == 1:
            with QSignalBlocker(self.mode):
                self.mode.setCurrentIndex(0)
        if not trend:
            self.sync_display_average()
        profile = self.mode.currentData() == "ppm"
        self.average_label.setText("Активная запись" if profile and k == 0 else "Усреднение")
        self.average_label.setVisible(not profile or k == 0 and not self.blank)
        self.processor.show_bg.setEnabled(trend or self.mode.currentData() in ("raw", "filtered"))
        self.mode.setEnabled(k == 0 or not (self.blank or self.unmarked))
        self.signal_average.setVisible(not profile)
        self.periods.setVisible(profile and not self.blank)
        self.axis.setVisible(k == 1 and profile and bool(self.item["speed"]) and self.item["kind"] == "profile")
        if trend:
            self.draw()
            return
        keys = tuple([c for c in self._pins if c in self.chart_keys] +
                     [c for c in self.chart_keys if c not in self._pins])
        if getattr(self, "_legend_keys", None) != keys:
            legend = QWidget()
            bar = lay(legend, 0, 5)
            self._legend_keys = keys
            self.legend_buttons = {}
            self._legend_styles = {}
            for c in keys:
                key = button(("• " if c in self._pins else "") + isotope(c), lambda c=c: self.toggle(c))
                key.setFixedHeight(22)
                key.setToolTip(isotope(c) + " · Shift / Alt — один канал, повторно — вернуть набор. "
                               "Правой кнопкой — закрепить.")
                key.setContextMenuPolicy(Qt.CustomContextMenu)
                key.customContextMenuRequested.connect(lambda pos, k=c: self.channel_menu(k))
                self.legend_buttons[c] = key
                bar.addWidget(key)
            self.legend_all = button("Все", lambda: self.toggle(None), "tiny")
            bar.addWidget(self.legend_all)
            bar.addStretch()
            old = self.legend.takeWidget()
            if old is not None:
                old.deleteLater()
            self.legend.setWidget(legend)
            self.scale_legend()
            self.search_channels()
        for c, key in self.legend_buttons.items():
            color, on = self.colors[c], c not in self.hidden
            if self._legend_styles.get(c) != (color, on):
                key.setStyleSheet(channel_style(color, on))
                self._legend_styles[c] = (color, on)
        self.legend_all.setText("Все" if self.hidden.intersection(keys) else "Один")
        self.draw()

    def toggle(self, c, *, solo=False):
        keys = set(self.chart_keys)
        if c and (solo or QApplication.keyboardModifiers() & (Qt.ShiftModifier | Qt.AltModifier)):
            if self._solo and self._solo[:2] == (c, keys):
                _, _, self.hidden, active = self._solo
                self._solo = None
                if active in self.rows:
                    self.table.setCurrentCell(list(self.rows).index(active), 0)
            else:
                self._solo = (c, keys, self.hidden.copy(), self.channel)
                self.hidden = (self.hidden | keys) - {c}
            self.finish_toggle()
            return
        self._solo = None
        if not c:
            if self.hidden & keys:
                self.hidden -= keys
            else:
                self.hidden |= keys - {self.channel}
        elif c in self.hidden:
            self.hidden.discard(c)
        elif len(keys - self.hidden)>1:
            self.hidden.add(c)
        self.finish_toggle()

    def finish_toggle(self):
        if self.channel in self.hidden:
            shown_keys = [key for key in self.visible_channels]
            if shown_keys:
                if self.unmarked:
                    self.channel = shown_keys[0]
                else:
                    self.table.setCurrentCell(list(self.rows).index(shown_keys[0]), 0)
        if not self._solo:
            self.save_visibility()
        self.view_change()

    @property
    def chart_keys(self):
        return self.colors if self.tabs.currentIndex() == 0 else self.trace["channels"]

    def select_segment(self, index):
        if self.tabs.currentIndex() == 0:
            self.select_region(index)

    def change_trend_metric(self):
        fixed = self.trend_metric.currentData() == "sensitivity"
        with QSignalBlocker(self.trend_role):
            if fixed and self.trend_role.isEnabled():
                self._previous_role = self.trend_role.currentIndex()
                self.trend_role.setCurrentIndex(self.trend_role.findData("reference"))
            elif not fixed and not self.trend_role.isEnabled():
                self.trend_role.setCurrentIndex(self._previous_role)
            self.trend_role.setEnabled(not fixed)
        self.draw()

    def draw_trend(self):
        c = self.trend_channel.currentData()
        kind, role = self.trend_kind.currentData(), self.trend_role.currentData()
        chart = self.shell.chart(View(self.index, c or "", (), "trend", role=role, kind=kind))
        metric = self.trend_metric.currentData()
        groups = trend_metrics.choices(chart["rows"], metric)
        with QSignalBlocker(self.trend_group):
            choice = self.trend_group.currentData()
            self.trend_group.clear()
            for key, title in groups.items():
                self.trend_group.addItem(title, key)
            self.trend_group.setCurrentIndex(max(0, self.trend_group.findData(choice)))
            self.trend_group.setVisible(bool(groups))
            self.trend_group.setToolTip(self.trend_group.currentText())
        rows = chart["rows"] = trend_metrics.select(chart["rows"], metric, self.trend_group.currentData())
        self.trend_plot.set_rows(**chart, metric=metric, show_model=self.trends_action.isChecked())
        warnings = sum(bool(r["status"]) for r in rows)
        note = f"Проверьте поправки у {warnings} измерений" if warnings else (
            "Коррекция включена" if self.a.settings.get("drift") else "Без коррекции")
        count = sum(any(r.get(k) is not None for k in trend_metrics.FIELDS[metric])
                    for r in self.trend_plot._net_rows)
        self.plot_info.setText(f"Фон всей серии  {len(chart['background_rows'])}   ·   Сигнал по фильтру  {count}   ·   {note}")
        self.show_calc()

    def signal_labels(self, view, chart):
        """Describe the visible curves both below the graph and in its PNG title."""
        mode = view.mode
        title = self.mode.currentText()
        notes = []
        if mode == "raw_net":
            notes.append("Вся запись · исходный сигнал − фон")
        if mode == "net":
            notes.append("Вся запись · чистый сигнал после поправок")
        if view.periods or view.smooth or mode in ("ratio", "net"):
            # Shell.chart already requested this exact snapshot from CoreAnalysis.
            data = self.a.full_signal(self.index, view.periods or 0, view.smooth)
            if mode == "net" and data.get("gain_unavailable"):
                notes.append("Без поправки чувствительности · " + ", ".join(data["gain_unavailable"]))
            if mode == "ratio" and data["internal"]:
                title = "Отношение к " + isotope(data["internal"])
            if data["width"] > 1:
                t = chart["x"]
                duration = (t[-1] - t[0]) * data["width"] / (len(t)-1)
                mean = f"Среднее за {samples_text(data['width'])} (≈ {shown(duration, 3)} с)"
                notes.append(mean + " · только график")
                title += " · " + mean
            if mode == "ratio" and data["internal"] in self.trace["channels"]:
                ic = isotope(data["internal"])
                notes.append("Деление на " + ic + (" после усреднения" if data["width"] > 1 else " после вычета фона"))
                if data["invalid"]:
                    notes.append(f"ВС ≤ 0 · пропусков {data['invalid']}")
        if chart["error"]:
            notes.append(chart["error"])
        elif self.unmarked:
            notes.append("Задайте фон и сигнал вручную или нажмите «Авто».")
        elif not (self.blank or view.periods or view.smooth or mode == "ratio"):
            notes.append(LOCKED_INTERVALS if self.plot.intervals_locked else
                         "Тяните за название окна для переноса, за край для изменения размера")
        if not notes:
            notes.append("Вся холостая запись")
        return title, "   ·   ".join(notes)

    def draw(self):
        if self.refreshing or not self.a.items:
            return
        k = self.tabs.currentIndex()
        gallery = self.plots.begin(k)
        self.nav.sync()
        self.sync_heat_action()
        if gallery:
            return
        if k == 2:
            self.draw_trend()
            return
        mode = "timeline" if k == 0 else self.mode.currentData()
        self._plot_caption = self.tabs.tabText(k)
        full = self.mode.currentData() in FULL_SIGNAL_STAGES
        average = self.signal_average.currentData() if full else 0
        periods = int(average[1:]) if isinstance(average, str) else 0
        view = View(self.index, self.channel, tuple(c for c in self.chart_keys if c not in self.hidden), mode,
                    self.axis.currentData() == "distance", self.log.isChecked(), self.separate.isChecked(),
                    self.trends_action.isChecked(), full_record=full,
                    periods=periods if full else None, smooth=0 if periods else average,
                    timeline_mode=self.mode.currentData())
        try:
            chart = self.shell.chart(view)
        except ValueError as exc:
            self.plot.set_data([], {}, {}, "", "", error=str(exc))
            self.plots.update_charts(view)
            self.plot_info.setText(str(exc))
            return
        missing = chart.pop("missing")
        overlay = chart.get("trends", {})
        multiple = len(overlay) > 1 and not view.separate
        self.all_backgrounds.setVisible(multiple and not self.heatmap.isChecked())
        if multiple and not self.all_backgrounds.isChecked():
            active = self.channel if self.channel in overlay else next(iter(overlay))
            chart["trends"] = overlay = {active: overlay[active]}
        if self.mode.currentData() == "ppm" and self.unit != "ppm":
            chart["ylabel"] = chart["ylabel"].replace("ppm", units.title(self.unit))
            chart["series"] = {key: [units.convert(v, self.unit) for v in values]
                               for key, values in chart["series"].items()}
        old_zoom = self.plot._zoom if k == 1 and not self.plot._segments else None
        keep_zoom = old_zoom and self.plot._xlabel == chart["xlabel"] and self.plot._ylabel == chart["ylabel"]
        self.plot.set_data(colors=self.colors, heatmap=self.heatmap.isChecked(),
                           shared_scale=self.heat_scale.currentData() == "shared",
                           masks=self.item.get("masks"), **chart)
        if keep_zoom and not self.plot._error:
            left, right = self.plot._extent
            if left <= old_zoom[0] < old_zoom[1] <= right:
                self.plot._zoom = old_zoom
        self.plots.update_charts(view)
        if mode == "timeline":
            self._plot_caption += " · " + self.mode.currentText()
            notes = [f"{len(chart['segments'])} измерений"]
            if chart["error"]:
                notes.append(chart["error"])
            elif view.timeline_mode == "ppm":
                notes.append("Только окна сигнала · усреднение профиля у каждой записи своё")
            elif view.timeline_mode == "ratio":
                notes.append("Свой ВС у каждой записи · пропуски при ВС ≤ 0")
            elif view.timeline_mode in ("net", "raw_net", "background_net"):
                notes.append("Полные записи за вычетом фона")
            else:
                notes.append(LOCKED_INTERVALS if self.plot.intervals_locked else
                             "Тяните за название окна для переноса, за край для изменения размера")
            if average:
                mean = "Среднее за " + self.signal_average.currentText()
                self._plot_caption += " · " + mean
                notes.append(mean + " · только график")
            if missing and not chart["error"]:
                notes.append(f"Без данных в этом режиме · {len(missing)}")
            hint = "   ·   ".join(notes)
        elif full:
            self._plot_caption, hint = self.signal_labels(view, chart)
        else:
            self._plot_caption = "Профиль " + units.title(self.unit) + " · " + self.periods.currentText()
            hint = ("Усреднение профиля сохраняется в проекте и влияет на экспорт. "
                    "Учитываются только полные интервалы." if self.periods.currentData() else
                    "Профиль по каждому отсчёту в окне сигнала.")
            if self.profile_warning:
                hint += " " + self.profile_warning
            if missing:
                hint += " Нет значений для " + ", ".join(map(isotope, missing))
        if overlay and any(overlay.values()) and not self.heatmap.isChecked():
            caption = "Пунктир — фон " + (isotope(next(iter(overlay))) if len(overlay) == 1 else "по каналам")
            hint = caption + "   ·   " + hint
            self._plot_caption += " · " + caption
        if view.log:
            self._plot_caption += " · Лог Y"
            hint += "   ·   Лог Y скрывает значения ≤ 0"
        if self.heatmap.isChecked():
            hint = "Тёмный — минимум, светлый — максимум в видимом диапазоне. " + hint
            self._plot_caption += " · " + self.heat_scale.currentText()
        self.plot_info.setText(hint)
        self.show_calc()

    def show_calc(self):
        from . import result_normalization
        if self.unmarked:
            self.calc_header.setText("Без разметки")
            self.calc_text.setText("Задайте фон и сигнал вручную или нажмите «Авто».")
            self.normalization_header.clear()
            self.note.clear()
            return
        if self.item.get("masks") and self.channel in self.rows:
            self.selection.setText(f"  ·  N = {self.rows[self.channel].get('n', '—')}   ·   CPS")
        c = self.channel
        r = self.rows[c]
        self.calc_header.setText("Расчёт  ·  "+isotope(c))
        if self.blank:
            text = f"Среднее  {shown(r['mean'])} CPS\nSD  {shown(r['sd'])} CPS"
        else:
            method = {"median": "медиана", "linear": "линейный тренд"}.get(
                r.get("local_background", self.item.get("background")), "среднее")
            text = (f"Среднее   {shown(r['mean'])}\n− Фон ({method})  {shown(r['bg'])}\n"
                    f"= {shown(r['net'])} CPS")
            if r["bg"] is None:
                text = f"Без вычитания фона\nСреднее   {shown(r['mean'])} CPS"
            if self.item.get("despike"):
                text += f"\nЗаменено выбросов   {r.get('replaced',0)}"
            if self.a.settings.get("drift"):
                text = (f"Чистый до поправки   {shown(r['net_before'])} CPS\nФон   {shown(r['bg'])} CPS"
                        f"   ·   Коэффициент   × {shown(r['gain'])}\nПосле   {shown(r['net'])} CPS")
                if r.get("status"):
                    text += "\n" + r["status"]
            if r.get("local_background"):
                from .local_background_dialog import _METHODS as local_modes, forecast
                text += "\n" + local_modes[r["local_background"]]
                if "local_slope" in r:
                    text += "   ·   " + shown(r["local_slope"], 4) + " CPS/с   ·   " + forecast(r) + " CPS"
            ic = cal.primary(self.a, self.index)
            if ic:
                text += f"\nКанал / {isotope(ic)}   {shown(r['ratio'])}"
            if r["ppm"] is not None:
                concentration = shown(units.convert(r["ppm"], self.unit)) + " " + units.title(self.unit)
                if c in cal.selected_internals(self.a, self.index) or self.index in self.a.references:
                    text += f"\nЗадано  {concentration} *"
                elif "pairs" in r:
                    n = sum(p["ppm"] is not None for p in r["pairs"])
                    text += f"\nМедиана   {concentration}   ·   пар {n}"
                else:
                    text += f"  ×  {shown(units.convert(r['factor'], self.unit))}\n= {concentration}"
        self.calc_text.setText(text)
        title, note = result_normalization.describe(self.a, self.index, c, self.unit, r)
        self.normalization_header.setText(title)
        if self.note.text() != note:
            self.note.setText(note)
            self.normalization_scroll.verticalScrollBar().setValue(0)

    def switch(self, node, previous=None):
        if self.refreshing or node is None or node.data(0, USER) is None:
            return
        i = node.data(0, USER)
        if i != self.index:
            self.index = i
            self.refresh()

    def context(self, pos):
        node = self.tree.itemAt(pos)
        if not node:
            return
        if node.data(0, USER) is None:
            self.click_group(node)
            self.selection_menu(self.tree.viewport().mapToGlobal(pos))
            return
        if node.isSelected() and len(self.selected_indices()) > 1:
            self.selection_menu(self.tree.viewport().mapToGlobal(pos))
            return
        self.switch(node)
        menu = QMenu(self)
        menu.addAction("Параметры измерения…", self.parameters)
        menu.addAction("Привязка эталонов…", self.bind_standards)
        menu.addAction("Переименовать", lambda: self.rename())
        self.group_actions(menu, [self.index])
        if not self.blank and not self.unmarked:
            menu.addAction("Добавить интервал", self.duplicate)
        if len(self.a.items) > 1:
            menu.addAction("Убрать из серии", self.remove)
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def apply(self, modify, index=None, *, removed=None):
        settings = self.session.history.settings
        try:
            modify(settings["items"][self.index], settings)
            if settings != self.a.settings:
                self.session.edit(settings, removed=removed)
            if index is not None:
                self.index = index
        except ValueError as exc:
            self.error(exc)
            return False
        finally:
            self.refresh()
        return True

    def parameters(self):
        from .measurement_dialog import MeasurementDialog
        dlg = MeasurementDialog(self.shell, self.index, self)
        if dlg.exec():
            self.refresh()
        dlg.deleteLater()

    def integration(self, indices=None):
        if indices or not self.blank:
            from .integration_dialog import IntegrationDialog
            dlg = IntegrationDialog(self.shell, indices[0] if indices else self.index, self)
            if indices:
                dlg.set_scope(indices)
            if dlg.exec():
                self.refresh()
                self.message(dlg.summary.text() + "   ·   Отмена Ctrl+Z")
            dlg.deleteLater()

    def processing(self):
        if not self.blank:
            sizes = self.main_split.sizes()
            if not sizes[2]:
                width = self.default_sizes[2]
                self.main_split.setSizes([sizes[0], max(1, sizes[1]-width), width])
            self.inspector.setCurrentIndex(1)

    def library(self, new=False):
        from .library_dialog import LibraryDialog
        try:
            dialog = LibraryDialog(self.session.raw, list(self.colors), self)
            if new:
                dialog.new()
            dialog.exec()
            dialog.deleteLater()
        except (ValueError, OSError) as exc:
            self.error(exc)

    def period_changed(self):
        if not self.refreshing:
            k = self.periods.currentData()
            try:
                self.a.profile(self.index, k)
            except ValueError as exc:
                with QSignalBlocker(self.periods):
                    self.periods.setCurrentIndex(self.periods.findData(self.item.get("periods", 0)))
                self.message(str(exc))
                return
            self.apply(lambda s, p: s.update(periods=k))

    def set_field(self, key, field, editor):
        if self.refreshing or not editor.isModified() or self.blank:
            return
        editor.setModified(False)
        try:
            if self.item[key]:
                self.shell.change_interval(self.index, key, field, number(editor, False))
            else:
                pair = [number(self.inputs[key, j]) for j in (0, 1)]
                if None in pair:
                    return
                self.shell.create_interval(self.index, key, *pair)
        except ValueError as exc:
            self.show_intervals()
            self.error(exc)
            return
        self.refresh()

    def set_windows(self, bounds):
        if self.session.intervals_locked(self.index):
            self.message(LOCKED_INTERVALS)
            self.draw()
            return
        try:
            self.shell.intervals(self.index, bounds.get("bg", []), bounds.get("signal", []))
        except ValueError as exc:
            if self.plot.picking:
                self.plot.retry_pick(str(exc))
                return
            self.error(exc)
        self.refresh()

    def auto_menu(self):
        from .language import tr
        items = self.a.items
        selected = self.selected_indices()
        all_ids = [i for i, item in enumerate(items) if item.get("role") != "blank"]
        pending = [i for i in all_ids if items[i].get("unmarked") and not items[i]["bg"] and not items[i]["signal"]]
        menu = QMenu(self.auto_button)
        menu.addAction(tr("Текущее измерение") + f"  ·  №{self.index+1}", self.auto).setEnabled(
            not self.blank and not self.session.intervals_locked(self.index))
        menu.addAction(tr("Выделенные") + f"  ·  {len(selected)}",
                       lambda: self.auto_batch(selected)).setEnabled(bool(selected))
        if pending:
            menu.addAction(tr("Только без разметки") + f"  ·  {len(pending)}", lambda: self.auto_batch(pending))
        menu.addSeparator()
        menu.addAction(tr("Вся серия") + f"  ·  {len(all_ids)}", lambda: self.auto_batch(all_ids))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.auto_button.mapToGlobal(self.auto_button.rect().bottomLeft()))

    def auto_batch(self, indices):
        from .dialogs import settings
        from .language import tr
        if settings().value("commands/intervals", "", type=str):
            self.message("Плагин разметки работает с одной записью. Выберите текущее измерение или встроенный метод.")
            return
        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                applied, skipped = self.session.auto_many(indices)
            finally:
                QApplication.restoreOverrideCursor()
        except ValueError as exc:
            self.error(exc)
            return
        if applied:
            self.refresh()
        message = tr("Предложены интервалы") + f" · {len(applied)}"
        if skipped:
            message += "   ·   " + tr("Пропущено") + f" · {len(skipped)}"
        if applied:
            message += "   ·   " + tr("Отмена") + " Ctrl+Z"
        self.message(message)

    def auto(self):
        if self.blank:
            return
        if self.session.intervals_locked(self.index):
            self.message(LOCKED_INTERVALS)
            return
        from .plugin_commands import dispatch
        if dispatch(self, "intervals"):
            return
        try:
            self.session.auto(self.index)
        except ValueError as exc:
            self.error(exc)
        self.refresh()

    def analytics(self, mode="detection"):
        if self.unmarked:
            self.message("Сначала задайте фон и сигнал.")
            return
        from .analytics_dialog import AnalyticsDialog
        dialog = AnalyticsDialog(self, mode)
        dialog.exec()
        dialog.deleteLater()

    def calibration(self, *, tab=None):
        dlg = Calibration(self.session, self.index, self)
        if tab is not None:
            dlg.tabs.setCurrentIndex(tab)
        if dlg.exec():
            self.refresh()
            if dlg.follow_up == "drift":
                self.drift()
        dlg.deleteLater()

    def binding_text(self, i):
        a = self.a
        if i in a.references:
            return "Внешний эталон  ·  " + (a.materials[i] or a.items[i]["name"])
        if a.items[i].get("role", "sample") != "sample":
            return ""
        names = [f"№{j+1} {a.materials[j] or a.items[j]['name']}" for j in cal.assigned(a, i)]
        standards = [f"{isotope(c)}  {shown(units.convert(cal.internal_value(a, i, c), self.unit))} {units.title(self.unit)}"
                     for c in cal.selected_internals(a, i)]
        auto = "reference_ids" not in a.items[i]
        if not names and auto and a.references and a.cal.get("reference_mode") == "kind":
            names = ["Нет эталона для профиля" if a.items[i]["kind"] == "profile" else "Нет эталона для точки"]
        if not names and not standards:
            return "Без калибровки"
        prefix = review.automatic_label(a) + "  ·  " if names and auto else "Эталон  ·  "
        return prefix + (", ".join(names) or "не задан") + "\nВС  ·  " + (", ".join(standards) or "не задан")

    def bind_standards(self, indices=None):
        from .binding_dialog import BindingDialog
        dialog = BindingDialog(self.session, self.index, self)
        if indices:
            select_rows(dialog.grid, [r for r, i in enumerate(dialog.sample_ids) if i in indices])
        if dialog.exec():
            self.refresh()
        dialog.deleteLater()

    def toggle_background(self, checked):
        config = dict(self.a.settings.get("drift", {}), background="robust" if checked else "local")
        config.pop("pool", None)
        self.shell.drift(config, commit=True)
        self.refresh()

    def drift(self):
        from .drift_dialog import DriftDialog
        channel = self.trend_channel.currentData() if self.tabs.currentIndex() == 2 else self.channel
        dialog = DriftDialog(self.shell, self.index, channel, self)
        if self.tabs.currentIndex() == 2:
            dialog.role.setCurrentIndex(max(0, dialog.role.findData(self.trend_role.currentData())))
            dialog.kind.setCurrentIndex(dialog.kind.findData(self.trend_kind.currentData()))
        if dialog.exec():
            self.refresh()
        dialog.deleteLater()

    def inspect(self, mode):
        if self.unmarked:
            self.message("Сначала задайте фон и сигнал.")
            return
        from .analysis_dialog import AnalysisDialog
        dlg = AnalysisDialog(self, mode)
        dlg.exec()
        dlg.deleteLater()

    def rename(self, project=False):
        old = self.a.settings["name"] if project else self.item["name"]
        text, ok = QInputDialog.getText(self, "Название серии" if project else "Имя измерения", "Название", text=old)
        if ok:
            self.apply(lambda s, p: (p if project else s).update(name=text.strip()))

    def duplicate(self):
        if self.blank or self.unmarked:
            return
        def copy(s, p):
            names = {x["name"] for x in p["items"] if x["trace"] == s["trace"]}
            stem = re.sub(r" · (?:окно|участок) \d+$", "", s["name"])[:142]
            n = 2
            while f"{stem} · участок {n}" in names:
                n += 1
            p["items"].append({**s, "name": f"{stem} · участок {n}", "auto": s["auto"] or self.session.lock_intervals})
        if self.apply(copy, len(self.a.items)):
            if self.tabs.currentIndex() != 0:
                self.show_window_view()
                self.plot.reset_zoom()
            self.tree.scrollToItem(self.tree.currentItem())
            self.message("Добавлен участок той же записи. Задайте его границы сигнала.")

    def remove(self):
        if any(self.index in refs for item in self.a.items for refs in item.get("element_references", {}).values()):
            if QMessageBox.question(self, "Эталоны по элементам",
                    "После удаления измерения часть поэлементных привязок будет потеряна. "
                    "Каналы без назначенных эталонов вернутся к общей привязке образца. Продолжить?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        self.apply(lambda s, p: cal.remove_item(p, self.index), removed=self.index)

    def move_history(self, redo):
        try:
            (self.session.redo if redo else self.session.undo)()
        except ValueError as exc:
            self.error(exc)
        self.refresh()

    def publication_dialog(self):
        mode = ["timeline", self.mode.currentData(), "trend"][self.tabs.currentIndex()]
        if mode in ("filtered", "background_net", "raw_net"):
            self.message("Для снимка этой стадии используйте экспорт текущего вида в PNG.")
            mode = "raw"
        separate = self.separate.isChecked() and mode != "trend"
        if mode == "raw" and self.item.get("role") == "sample" and not separate and not self.unmarked:
            mode = "spots" if self.item["kind"] == "spot" else "net"
        selected = [c for c in self.chart_keys if c not in self.hidden]
        if mode == "trend":
            selected = [self.trend_channel.currentData()]
        dlg = PublicationDialog(self.a, self.index, self.channel, self.item.get("periods", 0),
                                self.colors, selected, mode, self)
        if mode == "trend":
            dlg.trend_role = self.trend_role.currentData()
            dlg.trend_kind = self.trend_kind.currentData()
            dlg.set_trend_metric(self.trend_metric.currentData(), self.trend_group.currentData() or "")
        if separate and len(selected) <= 3:
            dlg.separate.setChecked(True)
        dlg.log_check.setChecked(self.log.isChecked() and mode != "trend")
        dlg.distance_check.setChecked(self.axis.currentData() == "distance")
        dlg.refresh()
        dlg.resize(dlg.size().boundedTo(self.screen().availableGeometry().size() - QSize(40, 90)))
        return dlg

    def publish(self):
        dlg = self.publication_dialog()
        pack = button("Пакет ZIP", lambda: self.package(dlg), "", "save")
        dlg.footer.insertWidget(2, pack)
        dlg.exec()
        dlg.deleteLater()

    def export(self, op, path=None):
        label_, ext, suffix = OPTIONS[op]
        prompt = path is None
        numerical = op not in ("save", "iolite_xlsx")
        if path is None:
            name = self.a.settings["name"] if op in ("xlsx","save","csv","iolite_xlsx","pairs_csv","drift_csv") else self.item["name"]
            clean = re.sub(r'[\\/:*?"<>|]', "-", name)
            if self.a.raw["demo"]:
                clean = "DEMO-"+clean
            directory = self.path.parent if self.path else folders.last("project", folders.last("import", self.data_dir()))
            if op != "save":
                directory = folders.last("export", directory)
            path, _ = QFileDialog.getSaveFileName(self, label_, str(directory / (clean+suffix+ext)),
                                                  f"{label_} (*{ext})")
            if not path:
                return False
        if prompt and numerical and not self.confirm_export():
            return False
        path = Path(path)
        if path.suffix.casefold() != ext:
            path = (path.with_suffix(ext) if op == "save" and path.suffix.casefold() == ".ablate"
                    else Path(str(path)+ext))
            if prompt and path.exists() and QMessageBox.question(
                    self, "Сохранение", f"Файл «{path.name}» уже существует. Заменить его?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return False
        try:
            periods = self.item.get("periods", 0) if self.a.items else 0
            options = dict(result_label=self.result_label(), unit=self.unit) if numerical else {}
            save_file(path, self.session.export(op, self.index, self.channel, periods, **options))
        except (ValueError, OSError) as exc:
            self.error(exc)
            return False
        if op == "save":
            self.path = path
            self.saved = self.session.history.revision
            self.discard_draft()
            self.refresh()
        folders.remember("project" if op == "save" else "export", path)
        self.message(f"Сохранено   {path}")
        return True

    def save(self, choose=False):
        legacy = self.path and self.path.suffix.casefold() == ".ablate"
        return self.export("save", None if choose or legacy else self.path)

    def save_plot(self):
        stem = re.sub(r'[\\/:*?"<>|]', "-", self.item["name"])
        view = ("timeline", self.mode.currentData(), "trend")[self.tabs.currentIndex()]
        if view in ("timeline", "trend"):
            stem = re.sub(r'[\\/:*?"<>|]', "-", self.a.settings["name"])
        directory = folders.last("figures", self.path.parent if self.path else self.data_dir())
        name, _ = QFileDialog.getSaveFileName(self, "Текущий вид графика", str(directory / f"{stem}-{view}.png"), "PNG (*.png)")
        if not name:
            return
        path = Path(name)
        if path.suffix.casefold() != ".png":
            path = Path(str(path)+".png")
        try:
            if view == "trend":
                image = QPixmap(self.trend_plot.size()*3)
                image.fill(Qt.GlobalColor.white)
                painter = QPainter(image)
                painter.scale(3, 3)
                self.trend_plot.render(painter, self.trend_plot.rect().topLeft())
                painter.end()
            else:
                title = (self.a.settings if view == "timeline" else self.item)["name"] + "   ·   " + self._plot_caption
                if self.a.raw["demo"]:
                    title += "   ·   Демо"
                image = self.plots.snapshot(title)
            buf = QBuffer()
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            if not image.save(buf, "PNG"):
                raise OSError("Не удалось создать PNG.")
            save_file(path, bytes(buf.data()))
            folders.remember("figures", path)
            self.message("График сохранён   " + str(path))
        except (OSError, ValueError) as exc:
            self.error(exc)

    def discard_draft(self):
        draft = self.session.history.draft
        if not self.session.history.discard_draft():
            self.error("Не удалось удалить временный проект." + "\n" + str(draft.path))

    def allow_close(self):
        if not self.dirty:
            return True
        b = QMessageBox.StandardButton
        reply = QMessageBox.question(self, "Ablate", "Сохранить текущий проект?", b.Save | b.Discard | b.Cancel, b.Save)
        return reply == b.Discard or (reply == b.Save and self.save())

    def closeEvent(self, event):
        if any(d and d.is_busy() for d in (self._core_dialog, self._update_notice, self._plugin_dialog)):
            self.message("Дождитесь завершения операции с компонентами.")
            event.ignore()
            return
        if self._before_demo is not None and not self.end_demo():
            event.ignore()
            return
        if not self.allow_close():
            event.ignore()
        else:
            if self._update_notice is not None:
                self._update_notice.reject()
            for dialog in (self._preview_dialog, self._preferences, self._periodic_dialog, self._plugin_dialog,
                           self._core_dialog, self._extra_plot, self._comparison):
                if dialog:
                    dialog.reject()
            self.processor.stop()
            self.results_dialog.close()
            self.discard_draft()

    @staticmethod
    def data_dir():
        return Path(os.environ.get("ABLATE_DATA_DIR") or Path.home())

    def open_dialog(self):
        directory = folders.last("project", folders.last("import", self.data_dir()))
        file, _ = QFileDialog.getOpenFileName(self, "Открыть проект", str(directory),
                                              "Проекты (*.acf *.rar *.zip *.pxp);;Ablate (*.acf);;Iolite (*.rar *.zip *.pxp)")
        if file:
            self.load_paths([Path(file)])

    def import_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Импортировать серию", str(folders.last("import")),
                                               "Данные ICP-MS (*.csv *.tsv *.txt *.rar *.zip *.pxp);;Все файлы (*)")
        if files:
            self.load_paths([Path(f) for f in files])

    def iolite_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Импорт Iolite", str(folders.last("import")), "Iolite (*.rar *.zip *.pxp)")
        if path:
            self.load_paths([Path(path)])

    def iolite_tables(self):
        from .table_dialog import TablesDialog
        dlg = TablesDialog(self.a.raw["iolite"], lambda: self.export("iolite_xlsx"), self)
        dlg.exec()
        dlg.deleteLater()

    def new_project(self):
        if self._before_demo is not None and not self.end_demo():
            return
        if self.allow_close():
            self.discard_draft()
            self.shell = Shell()
            self.session = self.shell.session
            self.changed_series()

    def tour(self, code):
        if self._before_demo is None:
            self.demo()
        self.plots.leave_gallery()
        self.open_raw()
        if code == "heat":
            self.heatmap.setChecked(True)
            self.message("Для сравнения интенсивностей выберите общую шкалу. Наведите мышь на строку канала.")
        elif code == "gallery":
            self.plots.show_gallery()
            self.message("Дважды щёлкните по карточке измерения, чтобы открыть сигнал.")
        elif code == "comparison":
            self.plots.set_count(2)
            panel = self.plots.panels[0]
            panel.channel.setCurrentIndex(panel.channel.findData(self.channel))
            panel.mode.setCurrentIndex(panel.mode.findData("background_net"))
            self.message("Слева исходный сигнал, справа тот же канал после вычитания фона. Масштаб времени общий.")

    def demo(self):
        if self._before_demo is not None:
            self.end_demo()
            return
        self._before_demo = (self.shell, self.path, self.saved, self.index, self.channel, self.hidden.copy(),
                             self.tabs.currentIndex(), self.mode.currentData(), self.log.isChecked(),
                             self.separate.isChecked(), self.search.text(), workspaces.snapshot(self))
        self.processor.stop()
        self.results_dialog.hide()
        self.shell = Shell(Session.demo())
        self.session = self.shell.session
        self.demo_action.setChecked(True)
        self.changed_series()
        self.message("Демонстрационный режим. Чтобы вернуться к проекту, снимите галочку в меню «Справка».")

    def end_demo(self):
        if not self.allow_close():
            self.demo_action.setChecked(True)
            return False
        self.processor.stop()
        self.results_dialog.hide()
        self.discard_draft()
        (self.shell, self.path, self.saved, self.index, self.channel, self.hidden,
         tab, mode, log, separate, search, state) = self._before_demo
        self._before_demo = None
        self.demo_action.setChecked(False)
        self.session = self.shell.session
        self.refreshing = True
        self.tabs.setCurrentIndex(tab)
        self.mode.setCurrentIndex(self.mode.findData(mode))
        self.log.setChecked(log)
        self.separate.setChecked(separate)
        self.search.setText(search)
        self.refreshing = False
        self.plot.reset_zoom()
        self.refresh()
        if self.a.items:
            workspaces.restore(self, state)
        else:
            self.plots.restore(state['charts'])
        self.statusBar().clearMessage()
        return True

    def example(self, path):
        if self.load_paths([path], example=True):
            keys = ("Cr52", "Mn55", "Fe57") if "Cr52" in self.trace["channels"] else ("Fe57", "Ni60", "Cu65")
            if set(keys) <= self.trace["channels"].keys():
                self.hidden = set(self.colors) - set(keys)
                self.channel = keys[0]
                self.refresh()
            self.tabs.setCurrentIndex(0)
            self.separate.setChecked(True)

    def load_paths(self, paths, options=None, *, example=False):
        paths = sorted(map(Path, paths), key=natural)
        if self._before_demo is not None and not self.end_demo():
            return False
        if not paths or not self.allow_close():
            return False
        try:
            # Stage the new document first. Cancel, bad data and failed reads must
            # never retire the previous journal or leave the active session half-loaded.
            incoming = Session()
            project = len(paths) == 1 and paths[0].suffix.casefold() in (".acf", ".ablate")
            if project:
                incoming.load(paths[0].read_bytes())
            elif any(p.suffix.casefold() in (".pxp", ".rar", ".zip") for p in paths):
                if len(paths) != 1:
                    raise ValueError("Открывайте один архив или проект Iolite за раз.")
                QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                try:
                    incoming.import_iolite(paths[0], **{"auto_mark": example, **(options or {})})
                finally:
                    QApplication.restoreOverrideCursor()
            else:
                if options is None:
                    dlg = ImportOptions(len(paths), self)
                    if not dlg.exec():
                        return False
                    options = dlg.options
                incoming.import_files([(p.name, p.read_bytes()) for p in paths], **{"auto_mark": example, **options})
        except (ValueError, OSError) as exc:
            self.error(exc)
            return False
        if not project or example:
            incoming.history.start_draft()
        self.processor.stop()
        self.results_dialog.hide()
        self.discard_draft()
        self.session = incoming
        self.shell = Shell(incoming)
        self.changed_series(paths[0] if project and not example else None, imported=not project)
        if not example:
            folders.remember("project" if project else "import", paths[0])
        if incoming.history.draft and incoming.history.draft.error:
            self.message("Не удалось записать черновик. Сохраните проект через Ctrl+S.")
        elif not project and self.a.raw.get("iolite"):
            self.message("Готовые таблицы доступны в меню «Вид → Таблицы и стандарты Iolite»")
        return True

    def changed_series(self, path=None, imported=False):
        if self._comparison:
            self._comparison.reject()
        self._comparison_state = None
        self.path = path
        self.saved = None if imported else self.session.history.revision
        if not self.a.items:
            self.refresh()
            return
        self.index = next((i for i, s in enumerate(self.a.items) if s.get("role","sample") == "sample"), 0)
        self.refreshing = True
        self.search.clear()
        self.state_filter.setCurrentIndex(0)
        self.regions.reset_filters()
        self.tabs.setCurrentIndex(1)
        self.trend_channel.clear()
        self.trend_metric.setCurrentIndex(0)
        self.trend_group.clear()
        self.trend_kind.setCurrentIndex(0)
        self.trend_role.setCurrentIndex(0)
        self.heatmap.setChecked(False)
        self.separate.setChecked(False)
        self.mode.setCurrentIndex(0)
        self.signal_average.setCurrentIndex(0)
        scale = graph_settings()["log"]
        self.log.setChecked(scale == "log" or (scale == "auto" and len(self.trace["channels"]) > 8))
        self.hidden = set(list(self.trace["channels"])[8:])
        self.channel = "Cr52" if "Cr52" in self.trace["channels"] else next(iter(self.trace["channels"]))
        self.refreshing = False
        self.plot.reset_zoom()
        self.refresh()
        self.tree.scrollToItem(self.tree.currentItem())

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = []
        for url in e.mimeData().urls():
            if url.isLocalFile():
                p = Path(url.toLocalFile())
                if p.is_dir():
                    paths.extend(f for f in p.iterdir() if f.suffix.casefold() in (".csv", ".txt", ".tsv"))
                else:
                    paths.append(p)
        if paths:
            e.acceptProposedAction()
            self.load_paths(paths)

    def sync_guide(self):
        if not hasattr(self, "inspector"):
            return
        from .language import tr
        from .guide_panel import GuidePanel
        selected = self.guide and self.inspector.currentWidget() is self.guide
        if self.guide:
            self.inspector.removeTab(self.inspector.indexOf(self.guide))
        for panel in (self.guide, self.empty_guide):
            if panel:
                panel.hide()
                panel.deleteLater()
        self.guide = self.empty_guide = None
        if hasattr(self, "guide_start"):
            self.guide_start.setVisible(bool(self.guide_packs))
        if self.guide_packs:
            self.guide = GuidePanel(self, self.guide_packs)
            self.inspector.addTab(self.guide, tr("Гид"))
            if selected:
                self.inspector.setCurrentWidget(self.guide)

    def open_guide(self):
        if not self.guide:
            return
        if self.a.items:
            self.inspector.setCurrentWidget(self.guide)
        elif self.empty_guide:
            self.empty_guide.setVisible(self.empty_guide.isHidden())
        else:
            from .guide_panel import GuidePanel
            self.empty_guide = GuidePanel(self, self.guide_packs)
            self.empty_guide.setMinimumWidth(295)
            self.empty_guide.setMaximumWidth(375)
            self.start_row.layout().addWidget(self.empty_guide)
            self.empty_guide.show()

    def sync_plugin_menu(self):
        from .extensions import controller
        packs, buttons, periodic, guides = {}, [], None, {}
        self.plugin_menu.clear()
        self.plugin_menu.addAction(self.plugin_action)
        self.plugin_menu.addAction(self.plugin_updates_action)
        separator = self.plugin_menu.addSeparator()
        separator.setVisible(False)
        try:
            manager = controller()
            for name in manager.center.inventory():
                if manager.center.allowed(name, "ui.guide"):
                    guides[name] = manager.host.details[name]
                    continue
                if manager.center.allowed(name, "ui.periodic"):
                    if periodic is None or name == "periodic-table":
                        periodic = (name, manager.host.pins[name].sha256)
                    continue
                if manager.center.allowed(name, "ui.language"):
                    pack = manager.host.details[name]
                    packs.setdefault(pack["language"], pack)
                    continue
                if not manager.center.allowed(name, "ui.menu"):
                    continue
                from .sci_runtime import rights
                obj = manager.host.scientific.get(name)
                for code in manager.host.details[name]["methods"]:
                    spec = (manager.schema["methods"].get(code) or manager.schema["scientific"][code])
                    required = rights(obj) if obj else spec["requires"]
                    if all(manager.center.allowed(name, feature) for feature in required):
                        separator.setVisible(True)
                        title = manager.host.details[name]["title"].replace("&", "&&")
                        command = title if title == spec["label"] else title + " · " + spec["label"]
                        action = self.plugin_menu.addAction(command)
                        action.setProperty("commandKey", f"plugin:{name}:{code}")
                        action.setEnabled(bool(self.a.items))
                        action.triggered.connect(lambda checked=False, key=name, m=code: self.run_extension(key, m))
                        if obj and manager.center.allowed(name, "ui.button"):
                            buttons.append((name, code, title, spec["label"]))
        except (ValueError, OSError):
            pass
        if guides:
            separator.setVisible(True)
            action = self.plugin_menu.addAction("Гид по обработке")
            action.setProperty("offlineReference", True)
            action.setProperty("commandKey", "plugin:guide")
            action.triggered.connect(self.open_guide)
        if self.guide_packs != guides:
            self.guide_packs = guides
            self.sync_guide()
        if periodic:
            separator.setVisible(True)
            action = self.plugin_menu.addAction("Таблица Менделеева с изотопами")
            action.setProperty("offlineReference", True)
            action.setProperty("commandKey", "plugin:periodic")
            action.triggered.connect(self.open_periodic)
        if periodic != self._periodic_id and self._periodic_dialog:
            self._periodic_dialog.reject()
        self._periodic_id = periodic
        if hasattr(self, "periodic_b"):
            self.periodic_b.setVisible(bool(periodic))
        self.plugin_buttons = buttons
        if hasattr(self, "processor"):
            self.processor.set_plugin_commands(buttons)
        self._languages = packs
        if hasattr(self, "_translator"):
            self.set_ui_language(appearance.language(self.available_languages()))

    def default_methods(self):
        self.open_preferences("methods")

    def show_tool(self, attribute, make, modal=False):
        dlg = getattr(self, attribute)
        if dlg is None:
            try:
                dlg = make()
            except (OSError, ValueError) as exc:
                self.error(exc)
                return
            setattr(self, attribute, dlg)

            def finish():
                setattr(self, attribute, None)
                dlg.deleteLater()

            dlg.finished.connect(finish)
            if modal:
                dlg.open()
            else:
                dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def open_periodic(self):
        from .extensions import controller
        from .periodic_dialog import PeriodicDialog
        if not self._periodic_id:
            return
        name, digest = self._periodic_id
        try:
            manager = controller()
            manager.require(name, "ui.periodic")
            if manager.host.verify(name).sha256 != digest:
                raise ValueError("Плагин изменился. Откройте центр плагинов.")
        except (ValueError, OSError) as exc:
            self.sync_plugin_menu()
            self.message(str(exc))
            return
        self.show_tool("_periodic_dialog", lambda: PeriodicDialog(self, manager.host.details[name]))

    def open_plugin_center(self):
        from .plugin_dialog import PluginCenter
        self.show_tool("_plugin_dialog", lambda: PluginCenter(self))

    def open_preferences(self, section="appearance", identifier="", parent=None):
        from .plugin_dialog import Preferences
        def make():
            dialog = Preferences(self, section, identifier, parent)
            if self._plugin_dialog:
                dialog.finished.connect(lambda: self._plugin_dialog and self._plugin_dialog.plugins.reload(identifier))
            return dialog
        self.show_tool("_preferences", make, modal=True)

    def run_extension(self, identifier=None, method=None, parent=None):
        if not self.a.items:
            self.message("Сначала импортируйте измерения.")
            return
        from .sci_contracts import CONTRACTS
        if self.unmarked and method not in CONTRACTS:
            self.message("Сначала задайте фон и сигнал.")
            return
        if method in CONTRACTS:
            from .sci_analysis_dialog import AnalysisPlugin
            dlg = AnalysisPlugin(self, identifier, method)
            dlg.exec()
            dlg.deleteLater()
            return
        from .plugin_dialog import Preview
        self.show_tool("_preview_dialog", lambda: Preview(self, identifier, method, parent), modal=True)

    def check_updates(self, source):
        from .update_notice import check_now
        check_now(self, source)

    def show_plugin_updates(self, offers=None):
        self.open_plugin_center()
        if self._plugin_dialog:
            if offers is None:
                self._plugin_dialog.check_updates()
            else:
                self._plugin_dialog.show_offers(offers)

    def offer_updates(self, shell, core, core_notes="", *, app=None, plugins=()):
        from .update_notice import offer_updates
        offer_updates(self, shell, core, core_notes, app=app, plugins=plugins)

    def open_core_dialog(self):
        from .update_dialog import ComponentsDialog
        if self._update_notice is not None:
            if self._update_notice.is_busy():
                self.message("Дождитесь завершения обновления.")
                return
            self._update_notice.reject()
        if self._core_dialog is None:
            try:
                self._core_dialog = ComponentsDialog(self)
            except (OSError, ValueError) as exc:
                self.error(exc)
                return
            self._core_dialog.changed.connect(self.core_changed)
            self._core_dialog.finished.connect(self._core_closed)
        self._core_dialog.show()
        self._core_dialog.raise_()
        self._core_dialog.activateWindow()

    def _core_closed(self):
        self._core_dialog.deleteLater()
        self._core_dialog = None

    def core_changed(self):
        selected = self._core_dialog.data["selected"]
        caption = CORE_VERSION if selected == CORE_VERSION else f"{CORE_VERSION} → {selected} после перезапуска"
        self.status.setText(self.status.text().replace("Scientific Core " + self._core_caption, "Scientific Core " + caption))
        self._core_caption = caption

    def help(self):
        from .language import tr
        dlg = Dialog(self, layout_key="help")
        dlg.setWindowTitle("Как работает Ablate")
        dlg.resize(700, 600)
        col = lay(dlg, 12, 8, True)
        box = QTextBrowser()
        box.setOpenExternalLinks(True)
        files = [ROOT / "docs" / file for file in ("methods.md", "standards.md")]
        pages = [path.read_text(encoding="utf-8") for path in files if path.is_file()]
        box.setMarkdown("\n\n".join(pages) or tr("Поиск команд — Ctrl+Shift+F. Тепловая карта — H. Привязка эталонов — Ctrl+K."))
        col.addWidget(box)
        col.addWidget(row(None, button("Закрыть", dlg.accept)))
        dlg.exec()

    def package(self, dlg=None):
        if dlg is None:
            self.publish()
            return
        if not self.confirm_export():
            return
        dlg.refresh()
        if not dlg.svg:
            self.error("Нужен корректный рисунок для пакета.")
            return
        directory = folders.last("export", self.path.parent if self.path else self.data_dir())
        name, _ = QFileDialog.getSaveFileName(dlg, "Пакет для статьи", str(directory / "Ablate.zip"), "ZIP (*.zip)")
        if not name:
            return
        path = Path(name)
        try:
            save_file(path, self.shell.publish(self.index, dlg.fft_channel.currentData(), dlg.spec,
                                               result_label=self.result_label(), unit=self.unit))
            folders.remember("export", path)
            dlg.status.setText("Сохранено — "+path.name)
        except (ValueError, OSError) as exc:
            self.error(exc)
