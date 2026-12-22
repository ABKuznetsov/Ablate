"""Standalone plugin inventory, application preferences and revision-bound previews."""
from platform import python_version
from queue import Empty, SimpleQueue
from threading import Thread

from PySide6.QtCore import QEvent, QSignalBlocker, QSize, Qt, QTimer, qVersion
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QBoxLayout, QCheckBox, QComboBox, QGridLayout, QInputDialog, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QScrollArea, QSlider, QSpinBox, QStackedWidget, QWidget)
from .plugin_panel import Methods, Panel, Permissions

from .dialogs import Dialog
from laicp.language import tr
from laicp import CORE_VERSION, component_updates as releases, components, extensions, pipeline
from . import appearance, startup_updates
from .controls import button, combo, frame, label, lay, row
from .columns import columns
from .core_dialog import _WORKER
from laicp.core_loader import ROOT
from laicp.export import csv_bytes
from .panels import split
from .style import icon
from .update_dialog import LayerActions, _confirmed, _save
from laicp import plugin_repositories as repos, plugin_ui, plugin_storage, qt_plugin, sci_package
from . import sci_dialog


_OVERLAP_SHA256 = "d9396a2d49acaaa8e4f9d9d718b5c03c3d558dcfa4c7aab72388ec907578d2c5"


class _PluginHeader(QWidget):
    """Keep translated commands legible at large font sizes and narrow widths."""
    def __init__(self, actions, language):
        super().__init__()
        self.groups = (row(*actions, None), row(None, label("Язык интерфейса", "sub"), language))
        layout = lay(self)
        for group in self.groups:
            layout.addWidget(group)

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setWidth(max(w.minimumSizeHint().width() for w in self.groups))
        return hint

    def event(self, event):
        if event.type() in (QEvent.Resize, QEvent.LayoutRequest, QEvent.Show) and hasattr(self, "groups"):
            layout = self.layout()
            needed = sum(w.minimumSizeHint().width() for w in self.groups) + layout.spacing()
            direction = QBoxLayout.TopToBottom if self.width() < needed else QBoxLayout.LeftToRight
            if direction != layout.direction():
                layout.setDirection(direction)
                self.updateGeometry()
        return super().event(event)


class _FirstPermissions(Permissions):
    """Make granting access and enabling a new plugin a single policy write."""
    def explain(self):
        self.active = True  # Suppress the generic 'enable in table' instruction.
        super().explain()
        if hasattr(self, "save"):
            self.save.setEnabled(any(box.isChecked() for box in self.grants.values()))

    def apply(self):
        rights = [feature for feature, check in self.grants.items() if check.isChecked()]
        if not rights:
            return
        try:
            self.controller.host.verify(self.key)
            self.controller.configure(self.key, True, rights,
                                      {name: spin.value() for name, spin in self.settings.items()})
        except (KeyError, OSError, ValueError) as exc:
            self.message.setText(str(exc))
            self.message.show()
            return
        self.changed.emit()


class InstallPermissions(Dialog):
    def __init__(self, parent, manager, key):
        super().__init__(parent)
        self.setWindowTitle("Разрешения нового плагина")
        self.setSizeGripEnabled(True)
        self.editor = _FirstPermissions(manager, key)
        self.editor.save.setText("Разрешить выбранное и включить")
        self.editor.cancel.setText("Не разрешать")
        self.editor.clear()
        self.editor.explain()
        self.editor.changed.connect(self.accept)
        self.editor.cancelled.connect(self.reject)
        content = lay(self, 12, 8, True)
        content.addWidget(label("Плагин установлен. Отметьте нужные права или оставьте его выключенным. "
                                "Изменить решение можно в центре плагинов.", "sub", True))
        content.addWidget(_scroll(self.editor))
        area = self.screen().availableGeometry()
        self.resize(min(max(600, self.editor.sizeHint().width()+52), area.width()-40),
                    min(self.editor.sizeHint().height()+105, area.height()-70))


class PluginCenter(LayerActions, Dialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.setWindowTitle("Центр плагинов")
        self.setSizeGripEnabled(True)
        self.manager = extensions.controller()
        self.plugins = Panel(self.manager)
        self.plugins.table.setProperty("translateStatusColumns", [0, 3, 4])
        columns(self.plugins.table, "plugins", (230, 58, 145, 136, 154, 118), (0,))
        self.plugins.action.connect(self.plugin_action)
        self.plugins.changed.connect(self.sync_menu)
        self.note = self.plugins.message
        self.close_button = self.plugins.close_button
        self.offers_dialog = None
        self.catalog_checked = False
        self.available = {}
        self.auto_timer = QTimer(self, interval=350, singleShot=True)
        self.auto_timer.timeout.connect(self._auto_check)
        self.results = None
        self.prepare_jobs(self.plugins)
        lay(self, 0).addWidget(self.plugins)
        self.plugins.add.setText("Установить пакет данных (.whl)…")
        self.plugins.check.setVisible(False)
        self.plugins.offer.setVisible(False)
        menu = self.plugins.packages.menu()
        self.restore_menu = menu.addMenu("Вернуть из комплекта…")
        self._restore_bundled_menu()
        self.scientific_add = self._package_action(menu, "Установить научный метод (.sciplugin)…", "scientific")
        menu.insertAction(self.plugins.add, self.scientific_add)
        self.shell_add = self._package_action(menu, "Установить оболочку (.whl)…", "shell_pack")
        menu.insertAction(self.plugins.add, self.shell_add)
        self.overlap_package = self.manager.host.store.bundled
        self.overlap_add = self._package_action(menu, "Установить «Наложения изотопов» из комплекта…", "overlap")
        self.overlap_add.setVisible(self.overlap_package.is_file())
        menu.insertAction(self.scientific_add, self.overlap_add)
        self.plugins.sdk.menu().addAction("Языковой пакет из JSON…", lambda: self.plugin_action("language", ""))
        self.plugins.sdk.menu().addAction("Из кода Python…", lambda: self.plugin_action("paste", ""))
        self.plugins.sdk.menu().addAction("Собрать и подписать .sciplugin…",
                                         lambda: self.plugin_action("build", ""))
        self.language = QComboBox()
        self.language.setAccessibleName("Язык интерфейса")
        self.language.setToolTip("Язык интерфейса")
        self.language.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.language.setMinimumContentsLength(9)
        self.language.activated.connect(self.choose_language)
        self.refresh_languages()
        self._display_versions()
        self.passport = button("Паспорт метода", self.show_method, "flat")
        layout = self.plugins.layout()
        footer = layout.itemAt(layout.count()-1).layout()
        from laicp.plugin_authoring import TITLE
        self.author = button(TITLE[0] + "…", self.owner.open_plugin_author)
        footer.insertWidget(footer.indexOf(self.plugins.sdk), self.author)
        footer.insertWidget(footer.indexOf(self.close_button), self.passport)
        self.repositories = button("Репозитории…", self.edit_repositories)
        self.check_button = button("Проверить обновления…", self.check_updates, "primary")
        self.header = _PluginHeader((self.check_button, self.repositories), self.language)
        layout.insertWidget(0, self.header)
        self.plugins.table.currentCellChanged.connect(self.method_info)
        self.plugins.table.cellDoubleClicked.connect(lambda r, c: self.show_method() if c == 0 else None)
        self.plugins.changed.connect(self.method_info)
        self.method_info()
        area = self.screen().availableGeometry()
        self.resize(min(980, area.width()-30), min(435, area.height()-70))

    def showEvent(self, event):
        super().showEvent(event)
        if not self.catalog_checked and not event.spontaneous():
            self.auto_timer.start(350)

    def _auto_check(self):
        # A check may outlive this dialog. Never block closing it or editing permissions.
        if not self.isVisible() or self.catalog_checked or self.plugins.catalog is not None:
            return
        if self.is_busy() or self.offers_dialog is not None:
            self.auto_timer.start(180)
            return
        if self.results is None:
            from laicp import plugin_catalogue
            queue = self.results = SimpleQueue()

            def discover():
                try:
                    queue.put(plugin_catalogue.scan())
                except Exception as exc:
                    queue.put(exc)
            Thread(target=discover, daemon=True, name="AblatePluginCheck").start()
        try:
            result = self.results.get_nowait()
        except Empty:
            self.auto_timer.start(100)
            return
        self.results = None
        if isinstance(result, Exception):
            self.note.setText("Не удалось проверить плагины. Повторите проверку позже.")
            return
        self._catalogue(result.offers)
        self.report_sources(result.errors)

    def _catalogue(self, offers):
        from laicp import plugin_catalogue
        offers = plugin_catalogue.pending(offers)
        self.available = {offer.asset.id: offer for offer in offers}
        self.catalog_checked = True
        # Let the shared panel list new entries too, but keep the install path format-aware.
        self.plugins.set_catalog({k: o.asset for k, o in self.available.items()} or None)
        self.plugins.offer.setVisible(False)
        self._display_versions()
        self.method_info()
        return offers

    def is_busy(self):
        return super().is_busy() or (self.offers_dialog is not None and self.offers_dialog.is_busy())

    def reject(self):
        if self.is_busy():
            return
        if self.offers_dialog is not None:
            self.offers_dialog.reject()
        super().reject()

    def report_sources(self, errors):
        self.repositories.setToolTip("\n".join(errors).replace("<", "‹"))
        if errors:
            self.note.setText(tr("Часть каталогов недоступна") + " · " + " · ".join(errors).replace("<", "‹"))

    def edit_repositories(self):
        if self.is_busy() or self.offers_dialog is not None:
            return
        try:
            text = repos.source_text()
        except (OSError, ValueError) as exc:
            self.note.setText(str(exc))
            text = ""
        while True:
            text, ok = QInputDialog.getMultiLineText(
                self, tr("Репозитории плагинов"),
                tr("Официальный каталог подключён всегда.") + "  ABKuznetsov/Ablate\n" +
                tr("До восьми ссылок, по одной на строку. Чтобы отключить источник, удалите строку.") +
                "\nhttps://github.com/owner/repo", text)
            if not ok:
                return
            try:
                repos.save_sources(text)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, tr("Репозитории плагинов"), str(exc))
                continue
            self.results = None
            self._catalogue(())
            self.check_updates()
            return

    def check_updates(self):
        self.auto_timer.stop()
        from laicp import plugin_catalogue
        if self.offers_dialog is not None:
            self.offers_dialog.raise_()
            return
        self.results = None
        self.start_job(plugin_catalogue.scan, self._show_scan)

    def _show_scan(self, scan):
        dialog = self.show_offers(scan.offers)
        self.report_sources(scan.errors)
        if dialog and scan.errors:
            dialog.note.setText(tr("Часть каталогов недоступна"))
            dialog.note.setToolTip("\n".join(scan.errors).replace("<", "‹"))

    def show_offers(self, offers, *, single=False):
        """Use the verified catalogue snapshot without a second network request."""
        self.auto_timer.stop()
        from laicp import plugin_catalogue
        from .plugin_offers import PluginOffers
        if self.offers_dialog is not None:
            self.offers_dialog.raise_()
            return self.offers_dialog
        if self.is_busy():
            return
        try:
            offers = plugin_catalogue.pending(offers) if single else self._catalogue(offers)
            if not offers:
                self.note.setText("Новых плагинов и обновлений нет.")
                return
            dialog = PluginOffers(self, offers)
        except Exception as exc:
            self.note.setText(str(exc) or "Не удалось выполнить операцию.")
            return
        self.offers_dialog = dialog
        dialog.finished.connect(self._offers_closed)
        dialog.open()
        if single:
            dialog.select_all.click()
            dialog.install_selected()
        return dialog

    def _offers_closed(self):
        dialog, self.offers_dialog = self.offers_dialog, None
        dialog.deleteLater()

    def _display_versions(self):
        table = self.plugins.table
        for key, index in self.plugins.row_index.items():
            source = repos.external_repository(key)
            if source:
                table.item(index, 0).setToolTip(source)
        if not self.catalog_checked:
            return
        actions = {}
        for key, index in self.plugins.row_index.items():
            current = self.plugins.installed.get(key, {}).get("version", "")
            offer = self.available.get(key)
            cell = table.item(index, 4)
            cell.setText(offer.asset.version if offer and current == offer.current else tr("Нет обновлений"))
            if offer and current == offer.current:
                actions[index] = offer
        if not actions:
            table.setColumnCount(5)
            return
        if table.columnCount() == 5:
            from PySide6.QtWidgets import QTableWidgetItem
            table.setColumnCount(6)
            table.setHorizontalHeaderItem(5, QTableWidgetItem(tr("Действие")))
            table.setColumnWidth(5, 118)
        for index in range(table.rowCount()):
            offer = actions.get(index)
            if not offer:
                table.removeCellWidget(index, 5)
                continue
            title = "Обновить" if offer.current else "Установить"
            action = button(tr(title), lambda item=offer: self.show_offers((item,), single=True), "primary")
            table.item(index, 4).setToolTip(offer.repository)
            if not offer.current:
                table.item(index, 0).setText(offer.title + "  ·  " + offer.repository)
            action.setToolTip(offer.repository + " · " + offer.title + " · " + offer.asset.version
                              + "\n" + offer.asset.summary[:600].replace("<", "‹"))
            action.setAccessibleName(tr(title) + " · " + offer.title)
            table.setCellWidget(index, 5, action)

    def _package_action(self, menu, title, command):
        from PySide6.QtGui import QAction
        action = QAction(title, menu)
        action.triggered.connect(lambda: self.plugin_action(command, ""))
        return action

    def method_info(self, *_):
        self.overlap_add.setEnabled("isotope-overlap" not in self.manager.host.pins)
        if self.plugins.selected() == qt_plugin.ID:
            self.plugins.remove.setEnabled(False)
        obj = self.manager.host.scientific.get(self.plugins.selected())
        self.passport.setVisible(obj is not None)
        if "shell" in self.manager.host.details.get(self.plugins.selected(), {}):
            self.note.setText("Выберите оболочку в разделе «Настройки → Интерфейс».")
        if obj:
            self.note.setText(sci_dialog.summary(obj))
            self.plugins.offer.setEnabled(False)

    def show_method(self):
        name = self.plugins.selected()
        if name in self.manager.host.scientific:
            try:
                obj = self.manager.host.verify(name)
                card = sci_dialog.MethodCard(self, self.manager, obj)
                card.exec()
                card.deleteLater()
            except (OSError, ValueError) as exc:
                self.note.setText(str(exc))

    def install_scientific(self, *, bundled=False):
        path = self.overlap_package if bundled else sci_dialog._select(
            self, "Научный плагин", "Scientific Plugin (*.sciplugin)")
        if not path:
            return
        blob = sci_package.read(path)
        obj = sci_package.parse(blob)
        if bundled and obj.sha256 != _OVERLAP_SHA256:
            raise ValueError("Контрольная сумма встроенного пакета «Наложения изотопов» не совпадает.")
        key = obj.manifest["id"]
        previous = self.plugins.installed.get(key)
        if extensions.is_trusted_update(self.manager, obj):
            accepted = _confirmed(self, f"{key}  ·  {previous['version']}  →  {obj.version}\n\n"
                                        + tr("Обновить плагин?"))
        else:
            card = sci_dialog.MethodCard(self, self.manager, obj, blob)
            try:
                accepted = card.exec() and card.trust.isChecked()
            finally:
                card.deleteLater()
        if accepted:
            name = extensions.install_scientific(self.manager, blob, obj.fingerprint)
            self.after_install(name, previous)

    def after_install(self, key, previous, parent=None):
        """Review new installs only. Updates preserve decisions, including denials."""
        self.plugins.reload(key)
        if key not in self.plugins.installed:
            raise ValueError(self.manager.errors.get(key) or "Не удалось выполнить операцию.")
        granted = False
        if previous is None:
            review = InstallPermissions(parent or self, self.manager, key)
            try:
                granted = bool(review.exec())
            finally:
                review.deleteLater()
            if granted:
                self.plugins.reload(key)
        self.method_info()
        self.sync_menu()
        if previous is not None and key == qt_plugin.ID:
            self.note.setText(tr("Перезапустите Ablate для смены версии интерфейса Qt."))
        elif "layout" in self.manager.host.details.get(key, {}) and self.manager.center.allowed(key, "ui.layout"):
            self.note.setText(tr("Перезапустите Ablate для смены макета."))
        elif previous is not None:
            added = set(self.plugins.installed[key]["features"]) - set(previous["features"])
            self.note.setText("Плагин обновлён. Новые права выключены. Проверьте разрешения в таблице."
                              if added else "Версия плагина изменена.")
            if added:
                labels = [tr(self.manager.schema["features"][code]["label"]) for code in sorted(added)]
                self.plugins.permissions[key].setToolTip("\n".join(labels))
        elif granted and "shell" in self.manager.host.details[key]:
            self.note.setText("Выберите оболочку в разделе «Настройки → Интерфейс».")
        else:
            self.note.setText("Плагин включён." if granted else "Плагин установлен без разрешений и выключен.")

    def refresh_languages(self):
        if not hasattr(self.owner, "available_languages"):
            self.language.hide()
            return
        with QSignalBlocker(self.language):
            self.language.clear()
            for code, title in self.owner.available_languages().items():
                self.language.addItem(title, code)
            self.language.setCurrentIndex(self.language.findData(self.owner.ui_language))

    def choose_language(self, *_):
        try:
            code = self.language.currentData()
            if code in self.owner.available_languages():
                appearance.save_language(code)
                self.owner.set_ui_language(code)
        except (ValueError, OSError) as exc:
            self.note.setText(str(exc))
        self.refresh_languages()

    def sync_menu(self):
        self._display_versions()
        self._restore_bundled_menu()
        self.owner.sync_plugin_menu()
        self.refresh_languages()
        from laicp import ui_schema
        try:
            active = [key for key, _ in ui_schema.enabled_layouts(self.manager)]
        except (OSError, ValueError) as exc:
            self.note.setText(str(exc))
            return
        if active != self.owner.ui["layouts"]:
            self.note.setText(tr("Перезапустите Ablate для смены макета."))
        elif not self.note.text():
            self.note.setText("Изменения применены.")

    def refresh_layers(self, identifier=None):
        self.plugins.reload(identifier)
        self.method_info()
        self.sync_menu()

    def _restore_bundled_menu(self):
        menu = getattr(self, "restore_menu", None)
        if menu is None:
            return
        from laicp import plugin_storage
        menu.clear()
        removed = plugin_storage.removed_bundles()
        menu.menuAction().setVisible(bool(removed))
        for key in removed:
            action = self._package_action(menu, key, "restore_bundled:" + key)
            menu.addAction(action)

    def plugin_action(self, action, identifier):
        if action.startswith("restore_bundled:"):
            identifier = action.removeprefix("restore_bundled:")
            action = "restore_bundled"
        key = "plugin:" + identifier
        try:
            if action in ("mini", "full"):
                from laicp import plugin_sdk
                if action == "mini":
                    _save(self, "Ablate-Mini-SDK.txt", plugin_sdk.mini(extensions.SCHEMA).encode("utf-8"))
                else:
                    _save(self, "Ablate-Plugin-SDK.zip", plugin_sdk.full(extensions.SCHEMA))
            elif action in ("scientific", "overlap"):
                self.install_scientific(bundled=action == "overlap")
            elif action == "language":
                from .language_builder import build_language
                build_language(self)
            elif action == "paste":
                sci_dialog.build_pasted(self)
            elif action == "build":
                sci_dialog.build_local(self)
            elif action == "shell_pack":
                self.local(None, shell_only=True)
            elif action == "add":
                self.local(None)
            elif action == "catalog":
                self.check_updates()
            elif action == "offer":
                if identifier in self.available:
                    self.show_offers((self.available[identifier],), single=True)
            elif action == "restore_bundled":
                self.change(key, action)
            elif action == "remove" and _confirmed(self, plugin_ui.removal_prompt(identifier)[0]):
                self.change(key, "remove")
            elif action == "export":
                _save(self, *plugin_ui.export_package(self.manager, identifier))
            elif action == "rollback" and identifier in self.manager.host.external_ids:
                if _confirmed(self, "Вернуться к предыдущему подписанному пакету?"):
                    self.change(key, action)
            elif action == "rollback":
                self.revert(key, action)
            elif action == "reset":
                self.revert(key, action)
            elif action == "diagnostics":
                message = plugin_ui.diagnostics(self.manager, identifier)
                QMessageBox.information(self, identifier, message or "Зарегистрированных ошибок нет.")
            elif action == "permissions":
                self.owner.open_preferences("permissions", identifier, self)
            elif action == "close":
                self.reject()
        except Exception as exc:
            self.note.setText(str(exc))


_SECTIONS = (
    ("appearance", "Интерфейс", "panels", "#2878d5",
     "язык шрифт текст размер масштаб кнопки значки цвета тема language font text size scale buttons icons colors theme"),
    ("graphs", "Графики", "profile", "#239870",
     "сигнал оси цвета линии логарифм charts plots signal axes colors lines log"),
    ("methods", "Обработка", "fit", "#c8751c",
     "методы сравнение фон фильтрация выбросы по умолчанию processing compare background despike filter default"),
    ("export", "Экспорт", "upload", "#1888a6",
     "сохранить таблица рисунок файлы save table figure files images csv xlsx svg pdf png"),
    ("permissions", "Разрешения", "check", "#8261c8",
     "плагины доступ права время ресурсы данные plugins access grants time timeout resources data"),
    ("updates", "Обновления", "download", "#3570c6",
     "автоматически запуск проверка версия ядро startup automatic check version scientific core shell"),
    ("about", "О программе", "help", "#697783",
     "версия компоненты ядро библиотеки лицензии зависимости ablate scientific core shell python qt version components libraries licenses dependencies"),
)


def _section_icon(symbol, color):
    image = QPixmap(48, 48)
    image.fill(Qt.GlobalColor.transparent)
    with QPainter(image) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawRoundedRect(0, 0, 48, 48, 11, 11)
        icon(symbol, "white").paint(painter, 6, 6, 36, 36)
    return QIcon(image)


def _scroll(widget):
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(widget)
    return scroll


class Preferences(Dialog):
    def __init__(self, owner, section="appearance", identifier="", parent=None):
        super().__init__(parent or owner)
        from .display_options import graph_page, export_page
        self.owner = owner
        self.from_center = isinstance(parent, PluginCenter)
        self.setWindowTitle("Настройки Ablate")
        self.setSizeGripEnabled(True)
        self._saved_scales = (*owner.ui_scales, getattr(owner, "table_scale", 100))
        self._saved_language = owner.ui_language
        self._preview_scales = self._saved_scales
        self._preview_language = self._saved_language
        self.manager = extensions.controller()
        base = lay(self, 12, 14)
        side = frame("panel")
        side_col = lay(side, 9, 10, True)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск настроек")
        self.search.setAccessibleName("Поиск настроек")
        self.search.setClearButtonEnabled(True)
        side_col.addWidget(self.search)
        self.sidebar = QListWidget()
        self.sidebar.setProperty("translateItems", True)
        self.sidebar.setAccessibleName("Разделы настроек")
        self.sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.sidebar.setStyleSheet("QListWidget {border:0; background:transparent} "
                                   "QListWidget::item {padding:6px 5px; border-radius:6px}")
        for _, name, symbol, color, _ in _SECTIONS:
            QListWidgetItem(_section_icon(symbol, color), name, self.sidebar)
        self.no_results = label("Ничего не найдено", "sub", True)
        self.no_results.hide()
        side_col.addWidget(self.no_results)
        side_col.addWidget(self.sidebar, 1)
        self.side = side

        body = QWidget()
        col = lay(body, 3, 10, True)
        self.tabs = QStackedWidget()
        col.addWidget(self.tabs, 1)
        self.note = label("", "sub", True)
        col.addWidget(self.note)
        self.close_button = button("Закрыть", self.reject)
        self.footer = row(None, self.close_button)
        col.addWidget(self.footer)
        body.setMinimumWidth(260)
        base.addWidget(split("prefs.main", [side, body], [200, 540], stretch=1))
        self._appearance()
        self.graphs = graph_page(owner)
        self._page("Графики").addWidget(_scroll(self.graphs), 1)
        self.methods = Methods(self.manager)
        self.methods.changed.connect(self.settings_changed)
        self.methods.action.connect(self.action)
        self.methods.run.setEnabled(bool(getattr(owner.a, "items", None)))
        methods = self._page("Обработка")
        card = frame("panel")
        from .plugin_commands import Routes
        self.routes = Routes(self.manager)
        self.routes.changed.connect(self.settings_changed)
        content = lay(card, 3, 5, True)
        content.addWidget(self.methods)
        content.addWidget(self.routes)
        methods.addWidget(_scroll(card), 1)
        self.export = export_page(owner)
        self._page("Экспорт").addWidget(_scroll(self.export), 1)
        self._permissions(identifier)
        updates = self._page("Обновления")
        card = frame("panel")
        options = lay(card, 14, 12, True)
        self.check_on_startup = QCheckBox("Проверять обновления при запуске")
        self.check_on_startup.setChecked(startup_updates.enabled())
        self.check_on_startup.toggled.connect(startup_updates.set_enabled)
        options.addWidget(self.check_on_startup)
        options.addWidget(label("Раз в сутки при запуске Ablate проверяет обновления программы, ядра и установленных плагинов.", "sub", True))
        content = QWidget()
        group = lay(content, 0, 0, True)
        group.addWidget(card)
        group.addStretch()
        updates.addWidget(_scroll(content), 1)
        self._about()

        self.sidebar.currentRowChanged.connect(self._navigate)
        self.search.textChanged.connect(self.filter_sections)
        self.search.returnPressed.connect(self.first_match)
        self.tabs.currentChanged.connect(self.section_changed)
        self.tabs.setCurrentIndex(next(i for i, spec in enumerate(_SECTIONS) if spec[0] == section))
        self.section_changed()
        self._resize_sidebar()
        area = self.screen().availableGeometry()
        self.resize(min(890, area.width()-30), min(555, area.height()-70))

    def _page(self, title):
        page = QWidget()
        col = lay(page, 0, 12, True)
        col.addWidget(label(title, "settingsHeading", True))
        self.tabs.addWidget(page)
        return col

    def _appearance(self):
        col = self._page("Интерфейс")
        content = QWidget()
        groups = lay(content, 0, 12, True)
        card = frame("panel")
        options = lay(card, 14, 11, True)
        self.language = combo(self.owner.available_languages(), self._saved_language)
        self.language.setProperty("keepText", True)
        self.language.setAccessibleName("Язык интерфейса")
        options.addWidget(row("Язык", None, self.language))
        self.shell = QComboBox()
        self.shell.setProperty("keepText", True)
        self.shell.setAccessibleName("Оболочка")
        self.shell.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.shell.setMinimumContentsLength(16)
        self.shell.currentTextChanged.connect(self.shell.setToolTip)
        self._refresh_shells()
        options.addWidget(row("Оболочка", None, self.shell))
        options.addWidget(label("Выбор вступит в силу при следующем запуске. Другие оболочки можно установить "
                                "и включить в Центре плагинов.", "sub", True))
        options.addWidget(frame("rule"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)
        self.text_scale, self.button_scale, self.table_scale = QSpinBox(), QSpinBox(), QSpinBox()
        self.sliders = []
        for i, (name, spin) in enumerate((("Размер шрифта", self.text_scale),
                                           ("Кнопки и значки", self.button_scale),
                                           ("Шрифт таблиц", self.table_scale))):
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setAccessibleName(name)
            slider.setRange(appearance.MIN_SCALE, appearance.MAX_SCALE)
            slider.setSingleStep(appearance.STEP)
            slider.setPageStep(10)
            slider.setValue(self._saved_scales[i])
            self.sliders.append(slider)
            spin.setAccessibleName(name)
            spin.setRange(appearance.MIN_SCALE, appearance.MAX_SCALE)
            spin.setSingleStep(appearance.STEP)
            spin.setSuffix(" %")
            spin.setKeyboardTracking(False)
            spin.setValue(self._saved_scales[i])
            slider.valueChanged.connect(spin.setValue)
            spin.valueChanged.connect(self.preview_appearance)
            grid.addWidget(label(name), i, 0)
            grid.addWidget(slider, i, 1)
            grid.addWidget(spin, i, 2)
        options.addLayout(grid)
        self.reset_scale = button("Вернуть 100 %", self.reset_sizes, "flat", "reset")
        options.addWidget(row(None, self.reset_scale))
        groups.addWidget(card)
        sample = frame("panel")
        example = lay(sample, 14, 6, True)
        example.addWidget(label("Пример", "teal"))
        example.addWidget(label("⁸⁸Sr   ·   Сигнал 14 820 CPS   ·   24,8 с", "", True))
        groups.addWidget(sample)
        groups.addWidget(label("Тема следует системной. Акцент Ablate остаётся фиолетовым, фон графиков — белым.", "sub", True))
        groups.addStretch()
        col.addWidget(_scroll(content), 1)
        self.cancel_scale = button("Отмена", self.reject)
        self.save_scale = button("Сохранить", self.save_appearance, "primary", "check")
        col.addWidget(row(None, self.cancel_scale, self.save_scale))
        self.language.currentIndexChanged.connect(self.preview_appearance)

    def _refresh_shells(self):
        from laicp import shell_plugins
        pending = self.shell.currentData()
        available = dict(shell_plugins.choices())
        saved = shell_plugins.selected()
        if pending == getattr(self, "_saved_shell", None) or pending not in available:
            pending = saved
        self._saved_shell = saved
        self.shell.clear()
        for key, title in available.items():
            self.shell.addItem(title, key)
        self.shell.setCurrentIndex(max(0, self.shell.findData(pending)))
        self.shell.setEnabled(len(available) > 1)

    def _about(self):
        body = QWidget()
        groups = lay(body, 0, 12, True)
        card = frame("panel")
        heading = lay(card, 16, 14)
        logo = label()
        logo.setPixmap(QIcon(str(ROOT / "icon.ico")).pixmap(76, 76))
        heading.addWidget(logo)
        version = releases.app_version()
        intro = QWidget()
        text = lay(intro, 0, 5, True)
        text.addWidget(label("Ablate  " + version, "heading"))
        text.addWidget(label("Обработка точек и профилей LA-ICP-MS, калибровка и контроль качества.", "", True))
        heading.addWidget(intro, 1)
        groups.addWidget(card)
        versions = frame("panel")
        rows = lay(versions, 14, 9, True)
        for name, value in (("Shell", components.RUNNING.get("shell", version)),
                            ("Scientific Core", CORE_VERSION or "—"), ("Python", python_version()), ("Qt", qVersion())):
            if rows.count():
                rows.addWidget(frame("rule"))
            rows.addWidget(row(name, None, label(value, "sub")))
        groups.addWidget(versions)
        self.libraries_button = button("Библиотеки и форматы файлов…", self.open_libraries)
        groups.addWidget(row(self.libraries_button, None))
        groups.addStretch()
        self._page("О программе").addWidget(_scroll(body), 1)

    def open_libraries(self):
        from .libraries_dialog import LibrariesDialog
        self.libraries = LibrariesDialog(self)
        self.libraries.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.libraries.open()

    def _resize_sidebar(self):
        text, buttons = self._preview_scales[:2]
        size = round(23 * buttons / 100)
        self.sidebar.setIconSize(QSize(size, size))
        self.side.setMinimumWidth(round(85 * text / 100) + size + 22)

    def reset_sizes(self):
        with QSignalBlocker(self.text_scale), QSignalBlocker(self.button_scale), QSignalBlocker(self.table_scale):
            self.text_scale.setValue(100)
            self.button_scale.setValue(100)
            self.table_scale.setValue(100)
        self.preview_appearance()

    def preview_appearance(self):
        scales = []
        for spin, slider in zip((self.text_scale, self.button_scale, self.table_scale), self.sliders):
            value = round(spin.value() / appearance.STEP) * appearance.STEP
            with QSignalBlocker(spin), QSignalBlocker(slider):
                spin.setValue(value)
                slider.setValue(value)
            scales.append(value)
        self._apply(tuple(scales), self.language.currentData())

    def _apply(self, scales, language):
        if scales != self._preview_scales:
            self._preview_scales = scales
            self.owner.table_scale = scales[2]
            self.owner.set_ui_scales(*scales[:2])
            self._resize_sidebar()
        if language != self._preview_language:
            self._preview_language = language
            with QSignalBlocker(self.language):
                self.owner.set_ui_language(language)

    def save_appearance(self):
        from laicp import shell_plugins
        target = self.shell.currentData()
        changes = (
            (shell_plugins.select, (self._saved_shell,), (target,)),
            (appearance.save_scales, self._saved_scales[:2], self._preview_scales[:2]),
            (appearance.save_table_scale, self._saved_scales[2:], self._preview_scales[2:]),
            (appearance.save_language, (self._saved_language,), (self._preview_language,)),
        )
        applied = []
        try:
            for save, previous, requested in changes:
                if requested != previous:
                    save(*requested)
                    applied.append((save, previous))
        except (OSError, ValueError) as exc:
            message = str(exc)
            for restore, previous in reversed(applied):
                try:
                    restore(*previous)
                except (OSError, ValueError) as rollback:
                    message += "\n" + str(rollback)
            self._refresh_shells()
            self.note.setText(message)
            return
        self._saved_shell = target
        self._saved_scales, self._saved_language = self._preview_scales, self._preview_language
        self.accept()

    def done(self, result):
        self._apply(self._saved_scales, self._saved_language)
        super().done(result)

    def _permissions(self, identifier):
        rights = self._page("Разрешения плагинов")
        self.selector = QComboBox()
        self.selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.selector.setMinimumContentsLength(18)
        self.selector.setAccessibleName("Выбор плагина")
        for key in self.manager.center.inventory():
            self.selector.addItem(self.manager.host.details[key]["title"] + " · " + key, key)
        self.selector.setCurrentIndex(max(0, self.selector.findData(identifier)))
        rights.addWidget(row(label("Плагин", "sub"), self.selector))
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        rights.addWidget(self.scroll, 1)
        self.selector.currentIndexChanged.connect(self.edit_grants)
        self.edit_grants()

    def _navigate(self, index):
        if index >= 0:
            self.tabs.setCurrentIndex(index)

    def filter_sections(self):
        query = self.search.text().casefold().split()
        for i, (code, title, _, _, words) in enumerate(_SECTIONS):
            caption = self.sidebar.item(i).text()
            if code == "appearance":
                words += " оболочка shell qt"
            haystack = " ".join((code, title, caption, words)).casefold()
            self.sidebar.setRowHidden(i, any(word not in haystack for word in query))
        empty = all(self.sidebar.isRowHidden(i) for i in range(len(_SECTIONS)))
        self.no_results.setVisible(empty)
        if not empty and self.sidebar.isRowHidden(self.tabs.currentIndex()):
            self.first_match()

    def first_match(self):
        for i in range(len(_SECTIONS)):
            if not self.sidebar.isRowHidden(i):
                self.sidebar.setCurrentRow(i)
                break

    def section_changed(self):
        self.note.clear()
        index = self.tabs.currentIndex()
        with QSignalBlocker(self.sidebar):
            self.sidebar.setCurrentRow(index)
        section = _SECTIONS[index][0]
        self.footer.setVisible(section != "appearance" and (section != "permissions" or self.editor is None))
        if section == "appearance":
            self.preview_appearance()
        else:
            self._apply(self._saved_scales, self._saved_language)
        if section == "methods":
            self.methods.run.setEnabled(bool(getattr(self.owner.a, "items", None)))
            self.methods.refresh_methods()
            translator = getattr(self.owner, "_translator", None)
            if translator:
                for box in self.methods.methods.values():
                    translator.translate(box)

    def edit_grants(self):
        key = self.selector.currentData()
        if not key:
            self.editor = None
            self.selector.setEnabled(False)
            self.scroll.setWidget(label("Установите плагин в меню «Плагины → Центр плагинов…».", "sub", True))
            return
        self.editor = Permissions(self.manager, key)
        self.editor.changed.connect(self.permissions_saved)
        self.editor.cancelled.connect(self.reject)
        self.scroll.setWidget(self.editor)

    def settings_changed(self):
        self.routes.refresh()
        self.owner.sync_plugin_menu()
        self.note.setText("Настройки сохранены.")

    def permissions_saved(self):
        self.settings_changed()
        self._refresh_shells()
        # A revoked language must not return on preview, Cancel or close.
        languages = self.owner.available_languages()
        selected = self.language.currentData()
        if selected == self._saved_language or selected not in languages:
            selected = self.owner.ui_language
        self._saved_language = self._preview_language = self.owner.ui_language
        with QSignalBlocker(self.language):
            self.language.clear()
            for code, name in languages.items():
                self.language.addItem(name, code)
            self.language.setCurrentIndex(self.language.findData(selected))
        self.methods.refresh_methods()
        if self.from_center:
            self.accept()

    def action(self, command, _key):
        if command == "preview":
            self.owner.run_extension(parent=self)


class Preview(Dialog):
    def __init__(self, owner, identifier=None, method=None, parent=None):
        super().__init__(parent or owner)
        self.owner = owner
        self.manager = extensions.controller()
        self.setWindowTitle("Сравнение обработки")
        self.setSizeGripEnabled(True)
        self.resize(485, 175)
        col = lay(self, 16, 10, True)
        self.job = None
        self.title = owner.item["name"] + " · " + owner.channel
        col.addWidget(label(self.title, "heading", True))
        self.progress = label("Считаем на всех отсчётах канала…", "sub", True)
        col.addWidget(self.progress)
        self.close_button = button("Закрыть", self.reject)
        self.close_row = row(None, self.close_button)
        col.addWidget(self.close_row)
        if owner.blank:
            self.progress.setText("Выберите образец или эталон.")
            return
        methods = pipeline.defaults(self.manager)
        if identifier:
            self.manager.require(identifier, "ui.menu", *self.manager.schema["methods"][method]["requires"])
            methods[method] = identifier
        self.consent = sci_dialog.Consent(self, self.title)
        self.job = _WORKER.submit(pipeline.preview, self.manager, owner.a, owner.index, owner.channel, methods,
                                  consent=self.consent.confirm)
        self.timer = QTimer(self, interval=60)
        self.timer.timeout.connect(self.done_job)
        self.timer.start()

    def done_job(self):
        if not self.job.done():
            return
        self.timer.stop()
        try:
            self.comparison(self.job.result())
            self.progress.hide()
            self.close_row.hide()
            self.layout().activate()
            width = max(485, self.minimumSizeHint().width())
            self.resize_default(width, max(360, self.layout().totalHeightForWidth(width)))
        except Exception as exc:
            self.progress.setText(str(exc) or "Не удалось выполнить обработку.")

    def reject(self):
        if self.job is not None:
            self.timer.stop()
            self.job.cancel()
        super().reject()

    def comparison(self, result):
        pipeline.authorize(self.manager, result)
        dlg, col = self, self.layout()
        for code, spec in self.manager.schema["methods"].items():
            stage = result["stages"].get(code)
            provider = stage["id"] + " · " + stage["version"] if stage else "Встроенный метод"
            col.addWidget(row(spec["label"], None, provider))
            if stage and "provenance" in stage:
                notes = stage["provenance"]["diagnostics"]
                if notes:
                    summary = sci_dialog._plain("\n".join(notes))
                    summary.setMaximumHeight(100)
                    col.addWidget(summary)
        col.addWidget(frame("rule"))
        col.addWidget(label("Текущий результат  →  Предпросмотр", "teal"))
        for name, field in (("Фон, CPS", "bg"), ("Чистый сигнал, CPS", "net"), ("2SE, CPS", "two_se"),
                            ("Заменено отсчётов в окнах", "replaced")):
            vals = "   →   ".join(f"{r[field]:.6g}" if r[field] is not None else "—" for r in result["stats"])
            col.addWidget(row(name, None, vals))
        col.addWidget(label("Изменится один канал. Зависимые результаты пересчитаются. "
                            "Для отмены нажмите Ctrl+Z.", "sub", True))
        notice = label("", "sub", True)
        col.addWidget(notice)
        col.addStretch(1)

        def export():
            try:
                pipeline.authorize(self.manager, result, "export.csv")
                headings = ["Время, с", "Исходный, CPS", "Текущий, CPS", "Предпросмотр, CPS", "Новый фон, CPS"]
                _save(dlg, "comparison.csv", csv_bytes([headings, *result["rows"]]))
            except (ValueError, OSError) as exc:
                notice.setText(str(exc))

        def commit():
            try:
                self.owner.contract.apply_plugin_processing(self.manager, result)
                self.owner.refresh()
                self.owner.message("Обработка применена · " + self.title)
                dlg.accept()
            except (ValueError, OSError) as exc:
                notice.setText(str(exc))

        save = button("Сравнение в CSV", export)
        apply = button("Применить к каналу", commit, "primary")
        missing = []
        for widget, feature in ((save, "export.csv"), (apply, "project.apply")):
            try:
                pipeline.authorize(self.manager, result, feature)
            except (ValueError, OSError) as exc:
                widget.setEnabled(False)
                missing.append(str(exc))
        if result["proposal"].settings == result["original"].settings:
            apply.setEnabled(False)
            missing.append("Эти настройки уже применяются.")
        notice.setText(" ".join(missing))
        col.addWidget(row(save, None, button("Закрыть", dlg.reject), apply))
