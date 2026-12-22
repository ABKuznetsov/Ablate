"""One explicit decision per release. The workbench stays usable during downloads."""
from concurrent.futures import Future
import os
from threading import Thread
from time import monotonic

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QPlainTextEdit, QProgressBar

from .dialogs import Dialog
from laicp.language import tr
from laicp import CORE_VERSION, component_updates, components, core_manager
from . import startup_updates, update_dialog
from .controls import button, label, lay, row
from .core_dialog import _WORKER, _version, restart_notice


_TITLES = {"plugins": "Плагины", "shell": "Оболочка Ablate", "core": "Scientific Core", "app": "Ablate · полный установщик"}
_OFFERS = {"plugins": "Обновления плагинов", "shell": "Обновление Ablate", "core": "Обновление расчётного ядра · Scientific Core",
           "app": "Ablate · полный установщик"}


def show_changes(owner, *, automatic=False):
    from laicp import release_notes

    content = release_notes.current(owner.ui_language, unseen=automatic)
    if content is None:
        return
    existing = getattr(owner, "_release_notes_window", None)
    if existing is not None:
        existing.raise_()
        return existing
    title, notes = content
    dialog = owner._release_notes_window = Dialog(owner)
    dialog.setWindowTitle(title)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.resize(510, 250)
    body = lay(dialog, 12, 8, True)
    text = QPlainTextEdit("\n\n".join("• " + entry for entry in notes))
    text.setReadOnly(True)
    body.addWidget(text)
    body.addWidget(row(None, button(tr("Закрыть"), dialog.close)))
    dialog.finished.connect(lambda: setattr(owner, "_release_notes_window", None))
    dialog.show()
    try:
        release_notes.remember()
    except OSError:
        pass
    return dialog


def _lookup(source, future):
    try:
        future.set_result(startup_updates.lookup(source))
    except Exception as exc:
        future.set_exception(exc)


def _install(source, release):
    """Run only after the user clicks Install. All verification stays in the normal installers."""
    if source == "core":
        core_manager.install(release)
        return
    if release.component != source or source not in ("shell", "app"):
        raise ValueError("Пакет не соответствует выбранному компоненту.")
    path = update_dialog._download(release)
    if source == "app":
        return path
    components.change("shell", "install", path, release.sha256)


def check_now(owner, source=None):
    """Start a manual lookup, including when the startup preference is disabled."""
    if source is not None and source not in _TITLES:
        raise ValueError("Неизвестный компонент обновления.")
    if owner._core_dialog is not None:
        owner.message("Закройте окно управления версиями перед проверкой обновлений.")
        owner._core_dialog.raise_()
        return
    previous = owner._update_notice
    if previous is not None:
        if previous.is_busy() or previous.checker is not None:
            previous.raise_()
            previous.activateWindow()
            return
        previous.reject()
    timer = getattr(owner, "_startup_updates", None)
    if source is not None and timer is not None:
        timer.stop()  # A late startup reply must not replace a manual result.
    notice = UpdateNotice(owner)
    notice.check(source)
    notice.show()


def offer_updates(owner, shell, core, core_notes="", *, app=None, plugins=None):
    if not any((shell, core, app, plugins)) or owner._update_notice is not None or owner._core_dialog is not None:
        return
    notice = UpdateNotice(owner)
    notice.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    notice.checked(shell, core, core_notes, app, plugins=plugins)
    notice.show()


class UpdateNotice(Dialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.pending = []
        self.installing = False
        self.checker = None
        self.future = self.release = None
        self.poll = QTimer(self, interval=60)
        self.poll.timeout.connect(self._finish)
        self.setWindowTitle("Обновления Ablate")
        self.setSizeGripEnabled(True)
        body = lay(self, 16, 10, True)
        self.title = label("", "sampleTitle", True)
        self.version = label("", "teal", True)
        body.addWidget(self.title)
        body.addWidget(self.version)
        self.notes = QPlainTextEdit(readOnly=True)
        self.notes.setAccessibleName("Изменения в выпуске")
        body.addWidget(self.notes, 1)
        self.warning = label("", "sub", True)
        self.warning.hide()
        body.addWidget(self.warning)
        self.message = label("", "sub", True)
        body.addWidget(self.message)
        self.progress = QProgressBar(minimum=0, maximum=0, textVisible=False)
        self.progress.setFixedHeight(5)
        body.addWidget(self.progress)
        self.later = button("Позже", self.advance)
        self.install_button = button("Установить", self.install, "primary", "download")
        self.manage = button("Управление версиями…", owner.core_action.trigger, "flat")
        body.addWidget(row(self.manage, None, self.later, self.install_button))
        self.finished.connect(self._closed)
        owner._update_notice = self

    def _closed(self):
        self.poll.stop()
        if self.checker is not None:
            self.checker.cancel()
            self.checker = None
        self.owner._update_notice = None
        self.deleteLater()

    def is_busy(self):
        # A check may be abandoned. A change to installed files may not.
        return self.installing

    def reject(self):
        if not self.installing:
            super().reject()

    def closeEvent(self, event):
        if self.installing:
            event.ignore()
        else:
            super().closeEvent(event)

    def advance(self):
        if self.installing:
            return
        if self.pending:
            self._offer(*self.pending.pop(0))
        else:
            self.reject()

    def _status(self, message, working=False):
        self.title.setText(tr(_TITLES.get(self.source, "Обновления Ablate")))
        self.message.setText(message)
        self.version.hide()
        self.notes.hide()
        self.progress.setVisible(working)
        self.install_button.hide()
        self.later.setText("Далее" if self.pending else "Закрыть")
        self.later.setEnabled(not self.installing)
        self.manage.setEnabled(not self.installing)
        self.resize_default(486, 160)

    def check(self, source=None):
        self.source = source
        self._status("Проверяем обновления…", working=True)
        if source is None:
            self.checker = startup_updates.check_all(self.owner, self)
            return
        self.deadline = monotonic() + 30
        self.future = Future()
        # A blocked DNS resolver should not keep the application alive.
        Thread(target=_lookup, args=(source, self.future), daemon=True, name="ablate-manual-check").start()
        self.poll.start()

    def checked(self, shell, core, core_notes, app, failed=(), *, plugins=None):
        self.checker = None
        if shell is not None:
            self.pending.append(("shell", shell, shell.summary))
        if core is not None:
            self.pending.append(("core", core, core_notes))
        if plugins is not None:
            self.pending.append(("plugins", plugins, plugins.summary))
        if app is not None:
            # Accepting an installer closes the workbench. Offer the Core first.
            self.pending.append(("app", app, app.summary))
        if failed:
            names = ", ".join(tr(name) for key, name in _TITLES.items() if key in failed)
            message = tr("Не удалось проверить обновления.") + " " + names
            if self.pending:
                self.warning.setText(message)
                self.warning.show()
            else:
                self._status(message)
                return
        if not self.pending:
            self._status(tr("Новых версий нет."))
            return
        self.advance()

    def _offer(self, source, release, notes):
        self.source, self.release = source, release
        self.manage.setEnabled(True)
        self.title.setText(tr(_OFFERS[source]))
        current = CORE_VERSION if source == "core" else components.RUNNING.get(source)
        if not current:
            try:
                current = component_updates.app_version()
            except ValueError:
                current = "—"
        self.version.setVisible(source != "plugins")
        if source != "plugins":
            self.version.setText(f"{current}   →   {_version(release.version)}")
        text = (notes or "").strip() or "Список изменений не опубликован."
        self.notes.setPlainText(text if len(text) <= 32768 else text[:32768] + "…")
        self.notes.show()
        self.progress.hide()
        self.install_button.setText(tr("Центр плагинов…" if source == "plugins" else "Установить"))
        if source == "plugins":
            ready, info = True, tr("Выберите обновления в центре плагинов.")
        elif source == "app":
            ready = os.name == "nt"
            info = ("После загрузки Ablate предложит сохранить изменения, закроется и запустит установщик."
                    if ready else "Запуск установщика из приложения доступен в Windows.")
        else:
            ready = components.INSTALLED
            info = ("После установки сохраните проект и перезапустите Ablate."
                    if ready else "Для установки обновления нужна установленная версия Ablate.")
        self.message.setText(info)
        self.later.setEnabled(True)
        self.later.setText("Позже")
        self.install_button.setVisible(ready)
        self.later.setFocus()
        area = self.screen().availableGeometry()
        self.resize_default(min(530, area.width() - 40), min(312, area.height() - 85))

    def install(self):
        if self.future is not None or self.release is None or self.install_button.isHidden():
            return
        if self.source == "plugins":
            self.owner.open_plugin_center()
            center = self.owner._plugin_dialog
            if center and not center.is_busy():
                center.show_offers(self.release.offers)
            self.advance()
            return
        self.installing = True
        self._status("Загружаем и проверяем пакет. Дождитесь завершения установки.", working=True)
        try:
            self.future = _WORKER.submit(_install, self.source, self.release)
            self.poll.start()
        except RuntimeError as exc:
            self.installing = False
            self._status(str(exc))

    def _finish(self):
        if not self.future.done():
            if self.installing or monotonic() < self.deadline:
                return
            self.poll.stop()
            self.future = None
            self._status("Время проверки истекло. Повторите проверку позже.")
            return
        self.poll.stop()
        future, self.future = self.future, None
        installing, self.installing = self.installing, False
        try:
            result = future.result()
        except Exception as exc:
            if isinstance(exc, getattr(component_updates, "ManifestUnavailable", ())):
                self._status("Каталог обновлений пока не опубликован на GitHub (HTTP 404).")
                return
            error = "Не удалось установить обновление." if installing else "Не удалось проверить обновления."
            self._status(f"{error}\n{exc}")
        else:
            if installing:
                self._installed(result)
                return
            release, notes = result
            if release is None:
                self._status("Новых версий нет.")
            else:
                self._offer(self.source, release, notes if self.source == "core" else release.summary)

    def _installed(self, path):
        if self.source == "app":
            # app.main rechecks the digest and starts the installer after Qt exits.
            self.owner.pending_installer = (path, self.release.sha256)
            if not self.owner.close():
                self.owner.pending_installer = None
                self._status("Выход отменён. Установщик не запущен.")
            return
        component, version = _TITLES[self.source], self.release.version
        running = CORE_VERSION if self.source == "core" else components.RUNNING.get("shell")
        if self.source == "core":
            old = "Scientific Core " + self.owner._core_caption
            self.owner._core_caption = CORE_VERSION if version == running else f"{CORE_VERSION} → {version} после перезапуска"
            self.owner.status.setText(self.owner.status.text().replace(old, "Scientific Core " + self.owner._core_caption))
        current = "Выбрана текущая версия. Перезапуск не требуется."
        self.owner.message(f"{component} {version} · перезапустите Ablate." if version != running else current)
        if self.pending:
            self.advance()
        else:
            self._status(f"Установлена версия {version}. Сохраните проект и перезапустите Ablate."
                         if version != running else current)
        if version != running:
            # advance() may already have replaced the successful offer with the next component.
            restart_notice(self, component, version)
