"""Independent Qt views for the plugin list, method selection and permissions."""
from PySide6.QtCore import QSignalBlocker, Signal, Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QGridLayout, QHBoxLayout,
                               QHeaderView, QLabel, QMenu, QPushButton, QSizePolicy, QSpinBox,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)
from laicp import plugin_ui
from .controls import menu_action


def _line(*widgets):
    layout = QHBoxLayout()
    for widget in widgets:
        if widget is None:
            layout.addStretch()
        else:
            layout.addWidget(widget)
    return layout


def _label(text="", role="sub"):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(role)
    widget.setWordWrap(True)
    return widget


def _center(widget, stretch=False):
    container = QWidget()
    layout = _line(widget) if stretch else _line(None, widget, None)
    layout.setContentsMargins(3, 0, 3, 0)
    container.setLayout(layout)
    return container


def _details(controller, key):
    return getattr(controller.host, "details", {}).get(key, {})


class Panel(QWidget):
    """Show packages and their activation state, leaving navigation to the host."""
    action = Signal(str, str)
    changed = Signal()

    def __init__(self, controller):
        super().__init__()
        self.controller, self.schema = controller, controller.schema
        self.catalog = None
        col = QVBoxLayout(self)
        col.setContentsMargins(6, 6, 6, 6)
        col.setSpacing(8)
        table = self.table = QTableWidget(0, 5)
        table.setProperty("translateStatusColumns", [3, 4])
        table.setHorizontalHeaderLabels(["Плагин", "Вкл.", "Разрешения", "Текущая версия", "Доступная версия"])
        table.verticalHeader().hide()
        table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        table.verticalHeader().setDefaultSectionSize(36)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setMinimumSectionSize(44)
        table.horizontalHeaderItem(0).setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for column, width in enumerate((58, 145, 136, 154), 1):
            table.setColumnWidth(column, width)
        table.setWordWrap(False)
        table.setShowGrid(False)
        table.setAlternatingRowColors(True)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.currentCellChanged.connect(self.display)
        table.setMinimumHeight(155)
        col.addWidget(table, 1)
        self.message = self.info = _label()
        self.message.setWordWrap(False)
        self.message.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        col.addWidget(self.message)

        self.packages = QPushButton("Пакеты и обновления…")
        menu = QMenu(self.packages)
        self.packages.setMenu(menu)
        self.check = self._action(menu, "Проверить версии", "catalog")
        self.offer = self._action(menu, "Обновить…", "offer")
        self.add = self._action(menu, "Установить из файла…", "add")
        menu.addSeparator()
        self.package_actions = {code: self._action(menu, text[0], code)
                                for code, text in plugin_ui.ACTIONS.items() if code != "diagnostics"}
        self.rollback = self.package_actions["rollback"]
        self.copy = self.package_actions["export"]
        self.remove = self.package_actions["remove"]
        menu.addSeparator()
        self.log = self.package_actions["diagnostics"] = self._action(menu, plugin_ui.ACTIONS["diagnostics"][0], "diagnostics")
        self.scan = QPushButton("Проверить папку…")
        self.scan.setToolTip("Повторно прочитать список установленных плагинов")
        self.scan.clicked.connect(self.rescan)
        self.sdk = QPushButton("Экспорт SDK")
        sdk_menu = QMenu(self.sdk)
        self.sdk.setMenu(sdk_menu)
        self.mini = self._action(sdk_menu, "Mini SDK", "mini")
        self.full = self._action(sdk_menu, "Full SDK", "full")
        self.close_button = QPushButton("Закрыть")
        self.close_button.clicked.connect(lambda: self.action.emit("close", ""))
        col.addLayout(_line(self.packages, self.scan, self.sdk, None, self.close_button))
        self.reload()

    def _action(self, menu, text, code):
        return menu_action(menu, text, lambda: self.action.emit(code, self.selected()))

    def selected(self):
        item = self.table.item(self.table.currentRow(), 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else ""

    def set_catalog(self, assets):
        self.catalog = assets
        self.reload()

    def title(self, key):
        return _details(self.controller, key).get("title", key)

    def rescan(self):
        try:
            self.reload()
            self.changed.emit()
            self.message.setText(f"Установлено плагинов — {len(self.installed)}. "
                                 f"Ошибок — {len(self.controller.errors)}.")
        except (OSError, ValueError) as exc:
            self.message.setText(str(exc))

    def reload(self, wanted=None):
        wanted = wanted or self.selected()
        self.controller.reload()
        self.installed = self.controller.center.inventory()
        self.switches, self.permissions = {}, {}
        keys = self.controller.packages()
        keys.extend(k for k in (self.catalog or {}) if k not in keys)
        with QSignalBlocker(self.table):
            self.table.setRowCount(0)
            self.row_index = {key: i for i, key in enumerate(keys)}
            self.table.setRowCount(len(keys))
            for key, row in self.row_index.items():
                self._row(row, key)
            if keys:
                self.table.setCurrentCell(self.row_index.get(wanted, 0), 0)
        self.display()

    def _row(self, row, key):
        info = self.installed.get(key)
        asset = (self.catalog or {}).get(key)
        title = self.title(key) if info else key
        description = (_details(self.controller, key).get("description", "") if info else
                       self.controller.errors.get(key) or (asset.summary if asset else ""))
        tooltip = "\n".join(filter(None, (key, description))).replace("<", "‹")
        current = info["version"] if info else "Ошибка" if key in self.controller.errors else "—"
        available = asset.version if asset else "Нет в каталоге" if self.catalog is not None else "Не проверена"
        for column, text in ((0, title), (3, current), (4, available)):
            cell = QTableWidgetItem(text)
            cell.setData(Qt.ItemDataRole.UserRole, key)
            cell.setToolTip(tooltip)
            if column:
                cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, column, cell)
        if not info:
            return
        policy = self.controller.center.policy(key)
        toggle = self.switches[key] = QCheckBox()
        toggle.setChecked(policy["active"])
        toggle.setAccessibleName("Включить " + title)
        toggle.setToolTip("При отключении плагина разрешения сохраняются")
        toggle.clicked.connect(lambda on: self.toggle(key, on))
        rights = self.permissions[key] = QPushButton(f'{len(policy["grants"])} из {len(info["features"])}…')
        rights.setAccessibleName("Разрешения · " + title)
        rights.clicked.connect(lambda: self.edit(key))
        self.table.setCellWidget(row, 1, _center(toggle))
        self.table.setCellWidget(row, 2, _center(rights, stretch=True))

    def display(self):
        key = self.selected()
        info = self.installed.get(key)
        asset = (self.catalog or {}).get(key)
        actions = plugin_ui.package_actions(self.controller, key)
        for code, action in self.package_actions.items():
            action.setEnabled(bool(actions.get(code)))
            if code == "reset":
                action.setVisible(bool(actions.get(code)))
        self.offer.setText("Обновить…" if info else "Установить…")
        self.offer.setEnabled(bool(asset and (not info or tuple(map(int, asset.version.split("."))) >
                                              tuple(map(int, info["version"].split("."))))))
        if info:
            text = " ".join(self.controller.center.issues(key))
            if not text and self.switches[key].isChecked() and not self.controller.center.policy(key)["grants"]:
                text = "Выдайте разрешения для запуска плагина."
        elif key:
            text = self.controller.errors.get(key, "")
        else:
            text = "Плагины не установлены."
        self.message.setText(" ".join(text.splitlines()))

    def toggle(self, key, active):
        self.table.setCurrentCell(self.row_index[key], 0)
        policy = self.controller.center.policy(key)
        try:
            self.controller.configure(key, active, policy["grants"], policy["settings"])
            self.display()
            self.changed.emit()
        except (ValueError, OSError) as exc:
            self.switches[key].setChecked(policy["active"])
            self.message.setText(str(exc))

    def edit(self, key):
        self.table.setCurrentCell(self.row_index[key], 0)
        self.action.emit("permissions", key)


class Methods(QWidget):
    """Select a separate authorized provider for each processing step."""
    action = Signal(str, str)
    changed = Signal()

    def __init__(self, controller):
        super().__init__()
        self.controller, self.schema = controller, controller.schema
        self.methods = {}
        col = QVBoxLayout(self)
        col.setSpacing(12)
        col.addWidget(_label("Выберите исполнителя каждого этапа. В списках доступны включённые "
                             "плагины с выданными правами на данные и расчёт."))
        for code, spec in self.schema["methods"].items():
            box = self.methods[code] = QComboBox()
            box.setAccessibleName(spec["label"])
            box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumWidth(280)
            box.currentIndexChanged.connect(lambda _, m=code: self.choose(m))
            col.addLayout(_line(_label(spec["label"], ""), None, box))
        col.addWidget(_label(self.schema.get("native", "")))
        col.addStretch()
        self.message = _label()
        col.addWidget(self.message)
        self.run = QPushButton("Сравнить с текущим расчётом…")
        self.run.setObjectName("primary")
        self.run.clicked.connect(lambda: self.action.emit("preview", ""))
        col.addLayout(_line(self.run, None))
        self.refresh_methods()

    def refresh_methods(self):
        center = self.controller.center
        installed = center.inventory()
        for code, box in self.methods.items():
            with QSignalBlocker(box):
                box.clear()
                box.addItem("Встроенный метод", "")
                for key in installed:
                    if all(center.allowed(key, f) for f in self.schema["methods"][code]["requires"]):
                        name = _details(self.controller, key).get("title", key)
                        box.addItem(name + " · " + key if name != key else key, key)
                box.setCurrentIndex(max(0, box.findData(center.selected(code))))

    def choose(self, method):
        try:
            self.controller.center.select(method, self.methods[method].currentData())
            self.message.clear()
            self.changed.emit()
        except (ValueError, OSError) as exc:
            self.message.setText(str(exc))
            self.refresh_methods()


class Permissions(QWidget):
    """Edit a single recipe's grants and limits without toggling its master switch."""
    changed = Signal()
    cancelled = Signal()

    def __init__(self, controller, key):
        super().__init__()
        self.controller, self.schema, self.key = controller, controller.schema, key
        self.grants, self.settings = {}, {}
        policy = controller.center.policy(key)
        self.active = policy["active"]
        col = QVBoxLayout(self)
        col.setSpacing(8)
        col.addWidget(_label(_details(controller, key).get("title", key), "heading"))
        requested = controller.center.inventory()[key]["features"]
        calculates = any(set(spec["requires"]).issubset(requested) for spec in self.schema["methods"].values())
        if calculates:
            col.addWidget(_label("Для каждого этапа нужны доступ к данным и разрешение на обработку."))
        elif "language" in _details(controller, key):
            col.addWidget(_label("Языковой пакет может менять только текст интерфейса."))
        groups = {}
        for code in requested:
            spec = self.schema["features"][code]
            groups.setdefault(spec["group"], []).append((code, spec["label"]))
        grid = QGridLayout()
        grid.setHorizontalSpacing(22)
        grid.setVerticalSpacing(9)
        for i, (name, features) in enumerate(groups.items()):
            group = QVBoxLayout()
            group.addWidget(_label(name, "teal"))
            for code, text in features:
                check = self.grants[code] = QCheckBox(text)
                check.setChecked(code in policy["grants"])
                group.addWidget(check)
                check.toggled.connect(self.explain)
            group.addStretch()
            grid.addLayout(group, i // 2, i % 2)
        if calculates:
            limits = QVBoxLayout()
            limits.addWidget(_label("Ресурсы", "teal"))
            for code, spec in self.schema["resources"].items():
                spin = self.settings[code] = QSpinBox()
                spin.setAccessibleName(spec["label"])
                spin.setRange(spec["min"], spec["max"])
                spin.setValue(policy["settings"][code])
                limits.addLayout(_line(_label(spec["label"], ""), spin, None))
            grid.addLayout(limits, len(groups) // 2, len(groups) % 2)
        col.addLayout(grid)
        self.status = _label()
        col.addWidget(self.status)
        self.explain()
        col.addStretch()
        if calculates:
            col.addWidget(_label(self.schema.get("restrictions", "")))
        self.message = _label()
        self.message.hide()
        col.addWidget(self.message)
        self.save = QPushButton("Сохранить")
        self.save.setObjectName("primary")
        self.save.clicked.connect(self.apply)
        self.cancel = QPushButton("Отмена")
        self.cancel.clicked.connect(self.cancelled.emit)
        none = QPushButton("Снять все")
        none.clicked.connect(self.clear)
        col.addLayout(_line(none, None, self.cancel, self.save))

    def clear(self):
        for box in self.grants.values():
            box.setChecked(False)

    def explain(self):
        lines = []
        if not self.active:
            lines.append("Плагин выключен. Включите его в таблице после настройки.")
        for spec in self.schema["methods"].values():
            required = spec["requires"]
            if all(f in self.grants for f in required):
                ready = all(self.grants[f].isChecked() for f in required)
                lines.append(spec["label"] + (" · разрешено" if ready else " · нет доступа"))
        self.status.setText("\n".join(lines))

    def apply(self):
        grants = [name for name, box in self.grants.items() if box.isChecked()]
        settings = {name: spin.value() for name, spin in self.settings.items()}
        try:
            active = self.controller.center.policy(self.key)["active"]
            self.controller.configure(self.key, active, grants, settings)
            self.message.hide()
            self.changed.emit()
        except (KeyError, OSError, ValueError) as exc:
            self.message.setText(str(exc))
            self.message.show()
