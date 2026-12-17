"""Qt views for signed scientific packages. All package text is plain text."""
from io import BytesIO
import json
from pathlib import Path
from threading import Event
from zipfile import ZipFile

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QLineEdit, QMessageBox,
                               QPlainTextEdit, QScrollArea, QTabWidget, QWidget)

from . import extensions, folders, sci_package as pkg, sci_runtime
from .controls import button, combo, label, lay, number, row
from .core_dialog import _WORKER
from .dialogs import Dialog
from .language import tr


def _plain(text):
    box = QPlainTextEdit()
    box.setReadOnly(True)
    box.setPlainText(text)
    return box


def _select(parent, caption, pattern, remember=True):
    path, _ = QFileDialog.getOpenFileName(parent, tr(caption), str(folders.last("plugins")), pattern)
    if path and remember:
        folders.remember("plugins", path)
    return Path(path) if path else None


class Builder(Dialog):
    """Package one of the author's prebuilt runtimes. Never run a compiler or payload."""
    def __init__(self, parent, manifest):
        super().__init__(parent)
        self.manifest = manifest
        self.setWindowTitle("Scientific Plugin Builder")
        self.resize(565, 440)
        col = lay(self, 15, 10, True)
        col.addWidget(label(manifest["title"], "heading", True))
        col.addWidget(label(f'{manifest["id"]}  ·  {manifest["version"]}  ·  {manifest["method"]}', "sub"))
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        col.addLayout(form)
        self.release = combo({"open": "Open Source · Python", "compiled": "Compiled · EXE",
                              "protected": "Protected · EXE", "remote": "Remote · HTTPS"},
                             manifest["distribution"])
        if manifest["method"] not in ("background", "despike"):
            self.release.removeItem(self.release.findData("remote"))
        self.license_type = combo({k: k for k in pkg.TYPES}, manifest["license"])
        self.signed = QCheckBox("Требовать подписанную лицензию")
        self.signed.setChecked(manifest["requires_license"])
        form.addRow("Способ поставки", self.release)
        form.addRow("Лицензия", self.license_type)
        form.addRow(self.signed)
        self.contents = label("", "teal", True)
        col.addWidget(self.contents)
        col.addWidget(label("Сборщик включает один готовый модуль и файлы контракта. Исходная папка останется без изменений.", "sub", True))
        col.addWidget(label("Храните закрытый ключ вне проекта в личной защищённой папке. Файл ключа не зашифрован.", "sub", True))
        col.addStretch(1)
        self.new_key = QCheckBox("Создать новый ключ автора")
        col.addWidget(self.new_key)
        col.addWidget(row(None, button("Отмена", self.reject), button("Выбрать ключ и собрать…", self.accept, "primary")))
        self.release.currentIndexChanged.connect(self.update_mode)
        self.license_type.currentIndexChanged.connect(self.update_mode)
        self.update_mode()

    def update_mode(self):
        required = (self.release.currentData() == "protected" or
                    self.license_type.currentData() in ("trial", "node-locked", "subscription"))
        self.signed.setEnabled(not required)
        if required:
            self.signed.setChecked(True)
        m = self.config()
        self.contents.setText(m["platform"] + "   ·   " + pkg.ENTRY[m["execution"]])

    def config(self):
        release = self.release.currentData()
        execution = {"open": "python", "compiled": "native", "protected": "native", "remote": "remote"}[release]
        rights = [f for f in self.manifest["permissions"] if f != "network.send"]
        if execution == "remote":
            rights.append("network.send")
        return dict(self.manifest, distribution=release, execution=execution,
                    platform="https" if execution == "remote" else "win-x64",
                    license=self.license_type.currentData(), requires_license=self.signed.isChecked(),
                    permissions=rights)


def build_pasted(parent):
    from .sci_paste_dialog import CodeBuilder
    dialog = CodeBuilder(parent)
    if dialog.exec() and dialog.saved:
        parent.note.setText(dialog.saved)
    dialog.deleteLater()


def build_local(parent):
    path = _select(parent, "Выберите манифест метода", "manifest.json (manifest.json)")
    if not path:
        return
    config = Builder(parent, pkg.validate_manifest(pkg.decode(pkg.read(path))))
    if not config.exec():
        config.deleteLater()
        return
    manifest = config.config()
    new_key = config.new_key.isChecked()
    config.deleteLater()
    if new_key:
        filename, _ = QFileDialog.getSaveFileName(parent, tr("Закрытый ключ автора Ed25519"),
                                                  str(Path.home() / "author.key"), "Ed25519 (*.key)")
        if not filename:
            return
        key = Path(filename)
        pkg.require(not key.resolve().is_relative_to(path.parent.resolve()),
                    "Поместите закрытый ключ вне папки пакета.")
        pkg.trust.generate(key)
    else:
        key = _select(parent, "Закрытый ключ автора Ed25519", "Ed25519 (*.key *.json);;All files (*)", False)
        if not key:
            return
    blob = pkg.build(path.parent, key, manifest=manifest)
    obj = pkg.parse(blob)
    target = path.parent.parent / (obj.manifest["id"] + "-" + obj.version + ".sciplugin")
    file, _ = QFileDialog.getSaveFileName(parent, tr("Подписать и сохранить пакет"), str(target),
                                          "Scientific Plugin (*.sciplugin)")
    if file:
        with Path(file).open("xb") as stream:
            stream.write(blob)
        folders.remember("plugins", file)
        parent.note.setText(tr("Пакет подписан") + " · SHA-256 " + obj.sha256)


def summary(obj):
    m = obj.manifest
    kind = {"open": "Open Source", "compiled": "Compiled", "protected": "Protected",
            "remote": "Remote"}[m["distribution"]]
    return "  ·  ".join((kind, m["platform"], m["license"], tr("Подпись проверена")))


class Consent(QObject):
    """Ask the GUI thread about one immutable request. Closing the dialog denies it."""
    asked = Signal(object)

    def __init__(self, owner, context):
        super().__init__(owner)
        self.context = context
        self.closed = Event()
        self.asked.connect(self._show, Qt.ConnectionType.QueuedConnection)
        owner.finished.connect(lambda *_: self.closed.set())

    def confirm(self, obj, n, size, parameters, digest):
        if self.closed.is_set():
            return False
        state = dict(done=Event(), approved=False, obj=obj, n=n, size=size, parameters=parameters, digest=digest)
        self.asked.emit(state)
        for _ in range(1200):
            if self.closed.is_set():
                return False
            if state["done"].wait(0.1):
                return state["approved"] and not self.closed.is_set()
        return False

    def _show(self, req):
        try:
            if self.closed.is_set() or not self.parent().isVisible():
                return
            obj = req["obj"]
            m = obj.manifest
            fields = tr("Время и интенсивность в окне фона") if m["scope"] == "background" else tr(
                "Время и интенсивность всего выбранного канала")
            if m["method"] == "background":
                fields += tr(", границы фона")
            prompt = QMessageBox(self.parent())
            params = pkg.encode(req["parameters"]).decode()
            if len(params) > 85:
                params = str(len(req["parameters"])) + " · " + tr("См. подробности")
            prompt.setTextFormat(Qt.TextFormat.PlainText)
            prompt.setWindowTitle(tr("Передача данных"))
            prompt.setText(tr("Отправить данные один раз?") + "\n\n" + obj.url + "\n\n" +
                           m["title"] + " · " + m["method"] + " · " + m["passport"]["algorithm_version"] +
                           "\n" + self.context + "\n" + fields + f" · {req['n']} · {req['size']} B\n" +
                           tr("Параметры метода") + "  " + params)
            prompt.setInformativeText(tr("Названия записей, файлов и другие каналы останутся на компьютере."))
            prompt.setDetailedText(obj.url + "\n\nSHA-256\n" + req["digest"] + "\n\n" +
                                   json.dumps(req["parameters"], indent=2, sort_keys=True))
            prompt.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            prompt.setDefaultButton(QMessageBox.No)
            req["approved"] = prompt.exec() == QMessageBox.Yes
        finally:
            req["done"].set()


def passport(obj):
    m, p = obj.manifest, obj.manifest["passport"]
    names = (("author", "Автор"), ("organization", "Организация"), ("purpose", "Назначение"),
             ("inputs", "Входные данные"), ("outputs", "Результат"), ("units", "Единицы измерения"),
             ("applicability", "Область применения"), ("limitations", "Ограничения"),
             ("publication", "Публикация"))
    lines = [obj.url] if obj.url else []
    lines.append(tr("Версия алгоритма") + "  " + p["algorithm_version"])
    lines += [tr(title) + "  " + p[key] for key, title in names if key in p]
    lines += [tr("Запрашиваемые разрешения") + "\n" + "\n".join(
        "• " + tr(extensions.SCHEMA["features"].get(f, {}).get("label", f)) for f in m["permissions"])]
    lines += [tr("Отпечаток ключа автора") + " · SHA-256\n" + obj.fingerprint,
              tr("Пакет") + " · SHA-256\n" + obj.sha256,
              ("service.json" if obj.url else tr("Исполняемый модуль")) + " · SHA-256\n" + pkg.digest(obj.runtime)]
    return "\n\n".join(lines)


class MethodCard(Dialog):
    def __init__(self, owner, manager, obj, installing=None):
        super().__init__(owner, layout_key="scientific.install" if installing else "scientific.method")
        self.setWindowTitle("Паспорт метода")
        self.setSizeGripEnabled(True)
        self.resize(690, 590)
        self.obj, self.manager, self.installing = obj, manager, installing
        m = obj.manifest
        self.name = m["id"]
        col = lay(self, 14, 8, True)
        title = label(m["title"] + "   ·   " + obj.version, "heading", True)
        title.setProperty("keepText", True)
        col.addWidget(title)
        col.addWidget(label(summary(obj), "teal", True))
        self.tabs = QTabWidget()
        col.addWidget(self.tabs, 1)
        self.tabs.addTab(_plain(passport(obj)), "Паспорт метода")
        self.note = label("", "sub", True)
        self.note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.license_page = QWidget()
        self.license_body = lay(self.license_page, 8, 8, True)
        archive = installing if installing is not None else manager.host.store.export(self.name)
        with ZipFile(BytesIO(archive)) as files:
            self.license_body.addWidget(_plain(files.read("LICENSE").decode("utf-8-sig")), 1)
            readme = files.read("README.md").decode("utf-8-sig")
        if installing:
            self.tabs.addTab(self.license_page, "Лицензия")
            self.tabs.addTab(_plain(readme), "README")
            col.addWidget(label("Сверьте отпечаток с автором по независимому каналу. После установки плагин выключен.",
                                "sub", True))
            fingerprint = QLineEdit(obj.fingerprint)
            fingerprint.setReadOnly(True)
            fingerprint.setCursorPosition(0)
            self.fingerprint = fingerprint
            col.addWidget(fingerprint)
            self.trust = QCheckBox("Доверяю этому ключу автора")
            col.addWidget(self.trust)
            self.install = button("Установить", self.accept, "primary")
            self.install.setEnabled(False)
            self.trust.toggled.connect(self.install.setEnabled)
            col.addWidget(row(None, button("Отмена", self.reject), self.install))
            return
        self._parameters()
        self._validation()
        self.tabs.addTab(self.license_page, "Лицензия")
        self.tabs.addTab(_plain(readme), "README")
        if m["requires_license"]:
            self.entitlement = label("", "sub", True)
            self.license_body.addWidget(self.entitlement)
            self.license_body.addWidget(row(button("Добавить лицензию…", self.add_license),
                                           button("Код компьютера", self.device), None))
            self.license_info()
        col.addWidget(self.note)
        col.addWidget(row(None, button("Закрыть", self.reject)))

    def showEvent(self, event):
        if not event.spontaneous() and self._opening is None:
            area = self.screen().availableGeometry()
            width = max(690, self.tabs.tabBar().sizeHint().width() + 56)
            if self.installing:
                width = max(width, self.fingerprint.fontMetrics().horizontalAdvance(self.obj.fingerprint) + 72)
            self.resize(min(width, area.width()-30), min(590, area.height()-45))
        super().showEvent(event)

    def _parameters(self):
        if not self.obj.parameters:
            return
        scroll, inner = QScrollArea(), QWidget()
        scroll.setWidgetResizable(True)
        scroll.setWidget(inner)
        col = lay(inner, 12, 12, True)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        col.addLayout(form)
        self.fields = {}
        values = self.manager.host.store.parameters(self.obj)
        for key, spec in self.obj.parameters.items():
            if spec.get("type") == "bool":
                field = control = QCheckBox()
                field.setChecked(values[key])
            elif spec.get("type") == "choice":
                field = control = combo({v: v for v in spec["choices"]}, values[key])
                field.setProperty("keepText", True)
            else:
                field = QLineEdit(str(values[key]))
                control = row(field, label(f"{spec['min']} – {spec['max']}", "sub"))
            self.fields[key] = field
            form.addRow(label(self.obj.ui[key], wrap=True), control)
        col.addWidget(row(button("По умолчанию", self.reset), None, button("Сохранить", self.save, "primary")))
        col.addStretch(1)
        self.tabs.addTab(scroll, "Параметры метода")

    def reset(self):
        for key, spec in self.obj.parameters.items():
            field = self.fields[key]
            if isinstance(field, QCheckBox):
                field.setChecked(spec["default"])
            elif isinstance(field, QComboBox):
                field.setCurrentIndex(field.findData(spec["default"]))
            else:
                field.setText(str(spec["default"]))

    def save(self):
        try:
            self.manager.host.verify(self.name)
            values = {k: (field.isChecked() if isinstance(field, QCheckBox)
                          else field.currentData() if isinstance(field, QComboBox)
                          else number(field, False)) for k, field in self.fields.items()}
            self.manager.host.store.parameters(self.obj, values)
            self.note.setText("Настройки сохранены.")
        except (ValueError, OSError) as exc:
            self.note.setText(str(exc))

    def license_info(self, blob=None):
        try:
            info = self.manager.host.store.license(self.obj, blob)
            self.entitlement.setText(" · ".join(filter(None, (info["holder"], info["type"], info["expires"]))))
        except (ValueError, OSError) as exc:
            self.entitlement.setText(str(exc))

    def add_license(self):
        path = _select(self, "Подписанная лицензия", "License (*.license *.json)")
        if path:
            try:
                self.license_info(pkg.read(path))
            except OSError as exc:
                self.entitlement.setText(str(exc))

    def device(self):
        try:
            self.note.setText(pkg.trust.machine_id())
        except ValueError as exc:
            self.note.setText(str(exc))

    def _validation(self):
        page = QWidget()
        col = lay(page, 8, 8, True)
        col.addWidget(label("Используются примеры и параметры автора. Данные проекта не нужны.", "sub", True))
        self.error_unit = " CPS" if self.obj.manifest["method"] in ("background", "despike") else ""
        self.output = _plain("\n".join(f"{case['name']}   ·   ±{case['atol']}{self.error_unit}"
                                      for case in self.obj.examples))
        col.addWidget(self.output, 1)
        self.run = button("Проверить примеры", self.validate, "primary")
        col.addWidget(row(None, self.run))
        self.tabs.addTab(page, "Проверка метода")
        self.consent = Consent(self, tr("Контрольный пример"))
        self.poll = QTimer(self, interval=80)
        self.poll.timeout.connect(self.done_job)

    def validate(self):
        self.note.setText("Проверка метода…")
        self.run.setEnabled(False)
        self.job = _WORKER.submit(sci_runtime.validate_examples, self.manager, self.name, self.consent.confirm)
        self.poll.start()

    def done_job(self):
        if not self.job.done():
            return
        self.poll.stop()
        self.run.setEnabled(True)
        self.note.clear()
        try:
            results = self.job.result()
            lines = []
            for r in results:
                lines.append(("✓ " if r["passed"] else "✗ ") + r["name"])
                lines.append(f"max |Δ| = {r['error']:.8g}{self.error_unit}    ·    ±{r['atol']}{self.error_unit}")
                lines.extend(r["diagnostics"])
                lines.append("")
            self.output.setPlainText("\n".join(lines))
        except Exception as exc:
            self.note.setText(str(exc))
