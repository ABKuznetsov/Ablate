"""Explicit, nonblocking Scientific Core updates for the Qt workbench."""
import re
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QCheckBox, QLineEdit, QMessageBox, QScrollArea, QWidget

from .dialogs import Dialog
from .controls import button, frame, label, lay, row, shown
from laicp.core_manager import check, install, reset, rollback, status
from laicp.language import tr


_WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ablate-core")
_PREVIEW = re.compile(r"(a|b|rc)[0-9]+$")


def _version(number):
    preview = _PREVIEW.search(number)
    if not preview:
        return number
    return number + (" · бета" if preview[1] == "b" else " · предварительная")


def restart_notice(parent, component, version, *, installed=True):
    """Acknowledge a verified change without closing the project or nesting the Qt event loop."""
    box = QMessageBox(parent)
    box.setObjectName("restartNotice")
    box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    box.setIcon(QMessageBox.Icon.Information)
    box.setWindowTitle(tr("Требуется перезапуск Ablate"))
    box.setTextFormat(Qt.TextFormat.PlainText)
    action = tr("Обновление установлено") if installed else tr("Версия выбрана")
    box.setText(f"{action}\n{tr(component)} {version}")
    box.setInformativeText(tr("Сохраните изменения, закройте и заново откройте Ablate. "
                              "До перезапуска действует прежняя версия."))
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    box.open()


class CoreDialog(Dialog):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Обновление Scientific Core")
        self.setSizeGripEnabled(True)
        self.future = self.release = self.operation = None
        self.poll = QTimer(self, interval=60)
        self.poll.timeout.connect(self._finish)

        root = lay(self, 12, 8, True)
        scroll = self.core_page = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        scroll.setWidget(body)
        root.addWidget(scroll, 1)
        col = lay(body, 10, 10, True)
        versions = frame("formula")
        details = lay(versions, 12, 6, True)
        self.running = label("", "heading")
        self.selected = label("", "teal")
        details.addWidget(row(label("Текущая версия", "sub"), None, self.running))
        details.addWidget(row(label("После перезапуска", "sub"), None, self.selected))
        self.path = QLineEdit(readOnly=True)
        self.path.setAccessibleName("Путь к загруженному ядру")
        details.addWidget(self.path)
        self.restart = label("Сохраните проект, закройте и заново откройте Ablate, "
                             "чтобы перейти на выбранную версию.", "sub", True)
        details.addWidget(self.restart)
        col.addWidget(versions)
        self.warning = label("", "flag", True)
        col.addWidget(self.warning)

        self.prereleases = QCheckBox("Включая предварительные версии")
        self.check_button = button("Проверить на PyPI", self._check, "", "search")
        col.addWidget(row(self.prereleases, None, self.check_button))
        self.info = label("", "sub", True)
        col.addWidget(self.info)
        self.message = label("", "", True)
        self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.install_button = button("Установить", self._install, "primary", "download")
        actions = row(self.message, self.install_button)
        actions.layout().setStretch(0, 1)
        col.addWidget(actions)
        self.restore = frame()
        restore = lay(self.restore, 10, 6, True)
        restore.addWidget(label("Возврат к другой версии", "sub"))
        self.rollback_button = button("К предыдущей", lambda: self._start("rollback", rollback))
        self.reset_button = button("К комплектной", lambda: self._start("reset", reset))
        restore.addWidget(row(self.rollback_button, self.reset_button))
        col.addWidget(self.restore)
        col.addStretch(1)
        self.close_button = button("Закрыть", self.reject)
        root.addWidget(row(None, self.close_button))

        self._refresh()
        self.prereleases.toggled.connect(self._clear_candidate)
        available = self.screen().availableGeometry()
        height = 438 if self.data["installed"] else 340
        self.resize(min(568, available.width()-40), min(height, available.height()-90))

    def _refresh(self):
        try:
            data = status()
        except (ValueError, OSError) as exc:
            data = dict(running="—", selected="—", path="", warning=str(exc),
                        installed=False, previous="", bundled="—")
            self.status_ok = False
        else:
            self.status_ok = True
        self.data = data
        self.running.setText(_version(data["running"]))
        self.selected.setText(_version(data["selected"]))
        self.restart.setVisible(data["selected"] != data["running"])
        self.path.setText(data["path"])
        self.path.setToolTip(data["path"])
        self.path.setCursorPosition(0)
        self.warning.setText(data["warning"])
        self.warning.setVisible(bool(data["warning"]))
        self.prereleases.setChecked(bool(_PREVIEW.search(data["selected"])))
        self.info.setVisible(self.status_ok)
        self.info.setText(
            "Scientific Core обновляется отдельно от Ablate. Пакет загружается с PyPI. "
            "Для установки и возврата версии Windows запросит права администратора."
            if data["installed"] else
            "При запуске из исходников доступна только проверка PyPI. Для смены ядра "
            "обновите исходники вместе с комплектным ядром в каталоге vendor и перезапустите Ablate.")
        previous = data["previous"]
        undo = previous == data["running"] and previous != data["selected"]
        same_target = previous == data["bundled"] and not data["warning"]
        target = ("комплектная " if same_target else "") + previous
        self.rollback_button.setText(("Отменить смену · " if undo else "К предыдущей · ") + target)
        self.rollback_button.setVisible(bool(previous) and previous != data["selected"])
        self.reset_button.setText("К комплектной · " + data["bundled"])
        self.reset_button.setVisible(not same_target)
        self.restore.setVisible(data["installed"] and bool(previous or data["warning"]
                                                         or data["selected"] != data["bundled"]))
        self.install_button.setVisible(data["installed"])
        self._clear_candidate()

    def _controls(self):
        free = self.future is None and self.status_ok
        writable = free and self.data["installed"]
        self.check_button.setEnabled(free)
        self.prereleases.setEnabled(free)
        self.install_button.setEnabled(writable and self.release is not None)
        self.rollback_button.setEnabled(writable and bool(self.data["previous"]))
        self.reset_button.setEnabled(writable and (self.data["selected"] != self.data["bundled"]
                                                  or bool(self.data["warning"])))
        self.close_button.setEnabled(self.future is None or self.operation == "check")

    def _clear_candidate(self):
        self.release = None
        self.message.setText("Проверка запускается вручную." if self.status_ok else
                             "Не удалось прочитать версии ядра. Проверьте установку Ablate.")
        self.message.setToolTip("")
        self.install_button.setText("Установить")
        self._controls()

    def _check(self):
        self._clear_candidate()
        self._start("check", check, self.prereleases.isChecked())

    def _install(self):
        if self.release is not None:
            self._start("install", install, self.release)

    def _start(self, operation, fn, *args):
        if self.future is not None or (operation != "check" and not self.data["installed"]):
            return
        self.operation = operation
        self.message.setText({"check": "Проверяем выпуски на PyPI…",
                              "install": "Установка и проверка совместимости…",
                              "rollback": "Возврат к предыдущей версии…",
                              "reset": "Возврат к комплектной версии…"}[operation])
        self.future = _WORKER.submit(fn, *args)
        self._controls()
        self.poll.start()

    def _finish(self):
        if self.future is None or not self.future.done():
            return
        self.poll.stop()
        future, self.future = self.future, None
        try:
            result = future.result()
        except Exception as exc:
            self._clear_candidate()
            self.message.setText(str(exc) or "Не удалось выполнить операцию.")
        else:
            if self.operation != "check":
                self._refresh()
                if not self.status_ok:
                    return
                self.message.setText("Версия выбрана. Открытый проект продолжает работать с текущим ядром."
                                     if self.data["running"] != self.data["selected"] else
                                     "Выбрана текущая версия. Перезапуск не требуется.")
                if self.data["running"] != self.data["selected"]:
                    restart_notice(self, "Scientific Core", self.data["selected"], installed=self.operation == "install")
                self.changed.emit()
            elif result is None:
                self.message.setText("На PyPI нет более новой версии с выбранными условиями.")
            else:
                self.release = result
                size = shown(result.size / 1024**2, 3)
                self.message.setText(f"На PyPI доступна версия {_version(result.version)} · {size} МиБ")
                self.message.setToolTip("SHA-256  " + result.sha256)
                self.install_button.setText("Установить " + result.version)
        self._controls()

    def reject(self):
        if self.future is not None:
            if self.operation != "check":
                return  # The privileged change cannot be interrupted safely.
            self.poll.stop()
            self.future.cancel()
            self.future = None
            self._clear_candidate()
        super().reject()
