"""Independent application, SDK and plugin updates. Plugin catalogs are requested explicitly."""
from hashlib import sha256
from pathlib import Path
import os

from PySide6.QtCore import QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog, QMessageBox, QTabWidget, QWidget
from launcher.fast_start import sci_root

from laicp import component_updates as releases, components, folders, plugin_storage
from .controls import button, frame, label, lay, row
from .core_dialog import CoreDialog, _WORKER, restart_notice
from laicp.language import tr

CACHE = sci_root() / "updates" / "ablate"


def _confirmed(parent, text):
    b = QMessageBox.StandardButton
    prompt = QMessageBox(parent)
    prompt.setWindowTitle("Ablate")
    prompt.setTextFormat(Qt.TextFormat.PlainText)
    prompt.setText(text)
    prompt.setStandardButtons(b.Yes | b.No)
    prompt.setDefaultButton(b.No)
    return prompt.exec() == b.Yes


def _save(parent, name, data):
    from .window import save_file
    kind = "export" if Path(name).suffix == ".csv" else "plugins"
    filename, _ = QFileDialog.getSaveFileName(parent, "Сохранить файл", str(folders.last(kind) / name))
    if filename:
        save_file(Path(filename), data)
        folders.remember(kind, filename)


def _download(asset):
    return releases.download(asset, CACHE / asset.sha256)


class LayerActions:
    """Shared asynchronous package actions for two independent dialogs."""

    def prepare_jobs(self, controls):
        self.job = None
        self.job_controls = controls
        self.tasks = QTimer(self, interval=75)
        self.tasks.timeout.connect(self.done_job)

    def is_busy(self):
        return self.job is not None or getattr(self, "future", None) is not None

    def reject(self):
        if self.job is None:
            super().reject()

    def start_job(self, fn, finished, text="Проверяем выпуски на GitHub…"):
        if self.is_busy():
            return
        self.note.setText(text)
        self.job_controls.setEnabled(False)
        self.close_button.setEnabled(False)
        self.finished_job = finished
        self.job = _WORKER.submit(fn)
        self.tasks.start()

    def done_job(self):
        if not self.job.done():
            return
        self.tasks.stop()
        job, self.job = self.job, None
        self.job_controls.setEnabled(True)
        self.close_button.setEnabled(True)
        self.note.clear()
        try:
            self.finished_job(job.result())
        except Exception as exc:
            self.note.setText(str(exc) or "Не удалось выполнить операцию.")

    def offer(self, asset):
        if asset is None:
            self.note.setText("Новых версий нет.")
            return
        if not _confirmed(self, f"Загрузить {asset.name} с GitHub Releases?\n\n{asset.summary[:550]}\n\n"
                                f"SHA-256\n{asset.sha256}"):
            return
        self.start_job(lambda: _download(asset), lambda p: self.received(asset, p), "Загружаем и проверяем файл…")

    def received(self, asset, path):
        if asset.component == "app":
            self.note.setText("Установщик проверен и сохранён. " + str(path))
            if os.name == "nt" and _confirmed(self, "Закрыть Ablate и запустить установщик? "
                                                   "При необходимости программа предложит сохранить проект."):
                self.owner.pending_installer = (path, asset.sha256)
                if not self.owner.close():
                    self.owner.pending_installer = None
                else:
                    self.accept()
            elif os.name != "nt":
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))
        elif not self.installed:
            self.note.setText("Проверенный пакет сохранён в " + str(path))
        else:
            self.install_file(asset.component, path, asset.sha256)

    def install_file(self, key, path, digest):
        pin = components.inspect(key, path, digest)
        info = ("Код Shell выполняется с правами вашей учётной записи. Выбирайте доверенные пакеты."
                if key == "shell" else tr("После установки выберите разрешения.")
                if key[7:] not in self.manager.center.inventory() else tr("Новые права останутся выключенными."))
        if _confirmed(self, f"Установить {path.name}?\n\nSHA-256\n{pin.sha256}\n\n{info}"):
            self.change(key, "install", path, digest)

    def local(self, key, *, shell_only=False):
        selected, _ = QFileDialog.getOpenFileName(self, "Пакет Ablate", str(folders.last("plugins")),
                                                   "Python wheel (*.whl)")
        if not selected:
            return
        folders.remember("plugins", selected)
        try:
            path = Path(selected)
            if path.stat().st_size > components.MAX_BYTES:
                raise ValueError("Размер пакета превышает 8 МиБ.")
            key = key or components.plugin_key(path)
            digest = sha256(path.read_bytes()).hexdigest()
            if shell_only and "shell" not in components.recipe(key, path, digest):
                raise ValueError(tr("Выберите пакет оболочки Ablate."))
            self.install_file(key, path, digest)
        except Exception as exc:
            self.note.setText(str(exc))

    def change(self, key, op, path=None, digest=None):
        previous = self.manager.center.inventory().get(key[7:]) if key.startswith("plugin:") else None

        def task():
            if key == "shell":
                components.change(key, op, path, digest)
            else:
                self.manager.change(key[7:], op, path, digest)

        def finish(_):
            if key != "shell" and op != "remove":
                self.after_install(key[7:], previous)
                return
            version = self.refresh_layers(key[7:] or None)
            if key != "shell":
                self.note.setText("Плагин удалён.")
            elif version:
                self.note.setText("Сохраните проект и перезапустите Ablate для смены Shell.")
                restart_notice(self, "Оболочка Ablate", version, installed=op == "install")
            else:
                self.note.setText("Выбрана текущая версия. Перезапуск не требуется.")
        self.start_job(task, finish, "Проверка совместимости и смена версии…")

    def revert(self, key, action):
        state = components.state(key) if key == "shell" else plugin_storage.state(key)
        target = state.bundled if action == "reset" else state.previous
        if key.startswith("plugin:") and action == "rollback" and (state.selected != state.bundled or state.warning):
            if target and target != state.bundled:
                options = [target.version, state.bundled.version]
                chosen, ok = QInputDialog.getItem(self, "Откат плагина", "Версия", options, 0, False)
                if not ok:
                    return
                if chosen == state.bundled.version:
                    action, target = "reset", state.bundled
            elif not target:
                action, target = "reset", state.bundled
        if target and _confirmed(self, f"Вернуть {key} {target.version}?"):
            self.change(key, action)
        elif not target:
            self.note.setText("Предыдущая версия отсутствует.")

class ComponentsDialog(LayerActions, CoreDialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.setWindowTitle("Управление версиями")
        self.tabs = QTabWidget()
        self.layout().removeWidget(self.core_page)
        self.layout().insertWidget(0, self.tabs, 1)
        self.tabs.addTab(self.core_page, "Scientific Core")
        self.installed = self.data["installed"]
        self.prepare_jobs(self.tabs)
        self.note = label("", "sub", True)
        self.layout().insertWidget(1, self.note)
        shell = QWidget()
        col = lay(shell, 12, 12, True)
        summary = frame("formula")
        info = lay(summary, 12, 8, True)
        self.shell_version = label("", "heading", True)
        info.addWidget(self.shell_version)
        info.addWidget(label("Импорт, обработка, калибровка и экспорт входят в Shell. "
                             "Установка плагинов для них не требуется.", "sub", True))
        col.addWidget(summary)
        self.shell_check = button("Проверить на GitHub", self.check_shell, "primary", "search")
        self.shell_local = button("Из файла…", lambda: self.local("shell"))
        col.addWidget(row(self.shell_check, self.shell_local, None))
        self.shell_undo = button("К предыдущей", lambda: self.revert("shell", "rollback"))
        self.shell_reset = button("К комплектной", lambda: self.revert("shell", "reset"))
        col.addWidget(row(self.shell_undo, self.shell_reset, None))
        col.addStretch()
        col.addWidget(label("Полный установщик Ablate · " + releases.app_version(), "heading"))
        col.addWidget(label("Используйте для обновления программы запуска и окружения Sci. "
                            "Для обновления одной оболочки выберите пакет Shell выше.", "sub", True))
        self.app_check = button("Проверить выпуск для этой ОС", lambda: self.start_job(releases.check_app, self.offer))
        col.addWidget(row(self.app_check, None))
        self.tabs.addTab(shell, "Shell · Ablate")
        self.tabs.currentChanged.connect(lambda: self.note.clear())
        self.refresh_layers()
        area = self.screen().availableGeometry()
        self.resize(min(652, area.width()-40), min(554, area.height()-65))

    def _controls(self):
        super()._controls()
        if hasattr(self, "tabs"):
            self.tabs.tabBar().setEnabled(not self.is_busy())

    def refresh_layers(self, identifier=None):
        installed = self.data["installed"]
        shell = components.state("shell") if installed else None
        running = components.RUNNING.get("shell", releases.app_version())
        caption = "Shell    " + running
        pending = shell.selected.version if shell and shell.selected.version != running else None
        if pending:
            caption += "   →   " + pending + " после перезапуска"
        if shell and shell.warning:
            caption += "\n" + shell.warning
        self.shell_version.setText(caption)
        self.shell_local.setEnabled(installed)
        self.shell_undo.setVisible(bool(shell and shell.previous))
        self.shell_reset.setVisible(bool(shell and (shell.warning or shell.selected != shell.bundled)))
        if shell and shell.previous:
            self.shell_undo.setText("Вернуть " + shell.previous.version)
            self.shell_reset.setVisible(shell.previous != shell.bundled)
        return pending

    def check_shell(self):
        version = components.state("shell").selected.version if self.data["installed"] else releases.app_version()
        self.start_job(lambda: releases.check_layer("shell", version), self.offer)
