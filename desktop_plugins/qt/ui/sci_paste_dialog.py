"""Build a signed local Python plugin from source, never executing the draft."""
import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase, QTextCursor
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QFormLayout, QLineEdit,
                               QMessageBox, QPlainTextEdit, QScrollArea, QTabWidget, QWidget)

from laicp import folders, sci_package as pkg, sci_paste as paste
from .controls import button, combo, label, lay, row
from .dialogs import Dialog
from laicp.language import tr
from .panels import split


def _editor():
    box = QPlainTextEdit()
    box.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
    box.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    box.setTabStopDistance(4 * box.fontMetrics().horizontalAdvance(" "))
    return box


def _replace(editor, text):
    # A paste or an example replacement can be undone in one step.
    editor.selectAll()
    editor.insertPlainText(text)
    editor.moveCursor(QTextCursor.MoveOperation.Start)


def _json(editor, name):
    try:
        return pkg.decode(editor.toPlainText().encode())
    except ValueError as exc:
        raise ValueError(tr(name) + " · " + tr(str(exc))) from exc


class CodeBuilder(Dialog):
    def __init__(self, parent=None):
        super().__init__(parent, layout_key="scientific.paste")
        self.setWindowTitle("Научный плагин из кода Python")
        self.saved = ""
        self.resize(820, 650)
        self.setSizeGripEnabled(True)
        body = lay(self, 14, 8, True)
        self.templates = paste.templates()
        self.select = combo({k: v["title"] for k, v in self.templates.items()})
        body.addWidget(row(label("Метод и пример", "heading"), self.select, None,
                           button("Загрузить пример", self.example)))
        self.scope = label("", "sub", True)
        body.addWidget(row(self.scope, None, button("Задание для ИИ", self.copy_brief,
                hint="Копировать только описание контракта и синтетический пример.")))
        self.tabs = QTabWidget()
        body.addWidget(self.tabs, 1)
        self._code()
        self._example()
        self._passport()
        self.note = label("", "sub", True)
        self.note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.addWidget(self.note)
        body.addWidget(row(button("Проверить без запуска", self.check), None,
                           button("Отмена", self.reject), button("Подписать и сохранить…", self.sign, "primary")))
        self.select.currentIndexChanged.connect(self.update_method)
        self.update_method()
        for field in (self.code, self.params, self.controls, self.terms, self.identifier, self.version, self.title,
                      self.author, self.organization, self.purpose, self.limits, self.units):
            field.textChanged.connect(self.note.clear)
        self.license.currentIndexChanged.connect(self.note.clear)
        self.signed.toggled.connect(self.note.clear)
        self.standalone.toggled.connect(self.note.clear)

    def _code(self):
        page = QWidget()
        layout = lay(page, 10, 7, True)
        self.standalone = QCheckBox("Готовый модуль с JSON через stdin и stdout")
        layout.addWidget(row(button("Вставить Python", self.paste), None, self.standalone))
        self.tip = label("", "sub", True)
        layout.addWidget(self.tip)
        self.code = _editor()
        layout.addWidget(self.code, 1)
        layout.addWidget(label(
            "Можно вставить ответ с одним блоком Python. При сборке код не запускается. "
            "Синтаксическая проверка не гарантирует безопасность или научную корректность.", "sub", True))
        self.tabs.addTab(page, "Код Python")

    def _example(self):
        page = QWidget()
        layout = lay(page, 10, 7, True)
        self.params, self.controls = _editor(), _editor()
        panels = []
        for title, editor in (("Параметры метода", self.params), ("Контрольный пример", self.controls)):
            inner = QWidget()
            part = lay(inner, vertical=True)
            part.addWidget(label(title, "heading"))
            part.addWidget(editor, 1)
            panels.append(inner)
        layout.addWidget(split("scientific.paste.example", panels, [320, 420]), 1)
        layout.addWidget(label(
            "Проверьте входные данные и ожидаемый результат expected. Значения parameters по умолчанию "
            "берутся из настроек слева. Для нескольких примеров используйте массив JSON.", "sub", True))
        self.tabs.addTab(page, "Параметры и контроль")

    def _passport(self):
        scroll, inner = QScrollArea(), QWidget()
        scroll.setWidgetResizable(True)
        scroll.setWidget(inner)
        form = QFormLayout(inner)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.identifier, self.title, self.version = QLineEdit(), QLineEdit(), QLineEdit("1.0.0")
        self.author, self.organization = QLineEdit(), QLineEdit()
        self.purpose, self.limits, self.units = QLineEdit(), QLineEdit(), QLineEdit()
        self.organization.setPlaceholderText("Необязательно")
        self.license = combo({k: k for k in pkg.TYPES})
        self.signed = QCheckBox("Требовать подписанную лицензию")
        self.terms = QPlainTextEdit()
        self.terms.setPlaceholderText(tr("Текст лицензии будет включён в пакет."))
        self.terms.setMinimumHeight(75)
        form.addRow("ID", row(self.identifier, "Версия", self.version))
        for title, field in (("Название", self.title), ("Автор", self.author), ("Организация", self.organization),
                             ("Назначение", self.purpose), ("Единицы измерения", self.units),
                             ("Ограничения", self.limits),
                             ("Лицензия", self.license), ("Условия лицензии", self.terms)):
            form.addRow(title, field)
        form.addRow(self.signed)
        self.license.currentIndexChanged.connect(self.license_changed)
        self.new_key = QCheckBox("Создать новый ключ автора")
        form.addRow(self.new_key)
        form.addRow(label("Файл ключа не зашифрован. Храните его отдельно. "
                          "Код Python будет доступен получателю пакета.", "sub", True))
        self.tabs.addTab(scroll, "Паспорт и лицензия")

    @property
    def template(self):
        return self.templates[self.select.currentData()]

    def update_method(self):
        self.note.clear()
        method = self.template["method"]
        if self.units.text() == getattr(self, "_default_unit", ""):
            self.units.setText(self.template.get("units", "CPS"))
        self._default_unit = self.template.get("units", "CPS")
        self.scope.setText(" · ".join(paste.permissions(self.template)))
        self.tip.setText("Функция calculate(data, parameters) получает входные данные и настройки. "
                         "Верните результат без оформления JSON. Доступен и вариант calculate(request)." +
                         (" Можно указать только calculate(cps)." if method in ("despike", "background") else ""))
        if not hasattr(self, "_starter") or self._starter == self._draft():
            self._load_example()
        else:
            self.note.setText("Введённый код сохранён в редакторе. Сверьте его и контроль с выбранным методом.")

    def _draft(self):
        return (self.code.toPlainText(), self.params.toPlainText(), self.controls.toPlainText(),
                self.identifier.text(), self.title.text(), self.standalone.isChecked())

    def license_changed(self):
        required = self.license.currentData() in ("trial", "node-locked", "subscription")
        self.signed.setEnabled(not required)
        if required:
            self.signed.setChecked(True)

    def example(self):
        if self.code.toPlainText() and QMessageBox.question(
                self, tr("Загрузить пример"),
                tr("Заменить код, параметры, контроль, ID и название выбранным примером?"),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self._load_example()

    def _load_example(self):
        t = self.template
        self.identifier.setText("my-" + self.select.currentData().replace("_", "-").replace(".", "-"))
        self.title.setText(tr(t["title"]))
        self.standalone.setChecked(False)
        _replace(self.code, t["code"])
        _replace(self.params, json.dumps(t.get("parameters", {}), indent=2, ensure_ascii=False))
        case = dict(input=t["input"], expected=t["expected"], atol=t.get("atol", 1e-9))
        _replace(self.controls, json.dumps(case, indent=2, ensure_ascii=False))
        self.tabs.setCurrentIndex(0)
        self.code.selectAll()
        self._starter = self._draft()

    def paste(self):
        try:
            _replace(self.code, paste.source(QApplication.clipboard().text()))
        except ValueError as exc:
            self.note.setText(tr(str(exc)))

    def copy_brief(self):
        t = self.template
        brief = tr("Напиши одну функцию Python calculate(data, parameters) для Ablate. "
                   "Верни только блок Python. Используй стандартную библиотеку. "
                   "Функция получает словари и возвращает результат как значение Python. "
                   "Чтение файлов, сеть и вывод в консоль не нужны. Сохрани форму результата.")
        example = {k: t[k] for k in ("method", "scope", "input", "expected")}
        example["parameters"] = {k: v["default"] for k, v in t.get("parameters", {}).items()}
        QApplication.clipboard().setText(brief + "\n" + json.dumps(example, indent=2, ensure_ascii=False))
        self.note.setText(tr("Задание и синтетический пример скопированы. Данные проекта не включены."))

    def prepare(self):
        return paste.prepare(self.template, self.code.toPlainText(), identifier=self.identifier.text().strip(),
                             version=self.version.text().strip(), title=self.title.text().strip(),
                             author=self.author.text().strip(), organization=self.organization.text().strip(),
                             purpose=self.purpose.text().strip(), limitations=self.limits.text().strip(),
                             units=self.units.text().strip(),
                             license_type=self.license.currentData(), license_text=self.terms.toPlainText(),
                             definitions=_json(self.params, "Параметры метода"),
                             controls=_json(self.controls, "Контрольный пример"),
                             standalone=self.standalone.isChecked(), requires_license=self.signed.isChecked())

    def check(self):
        try:
            self.prepare()
            self.note.setText(tr("Синтаксис и структура пакета проверены. Примеры не запускались."))
        except ValueError as exc:
            self.note.setText(tr(str(exc)))

    def sign(self):
        try:
            files = self.prepare()
            m = pkg.decode(files["manifest.json"])
            target = Path(folders.last("plugins")) / (m["id"] + "-" + m["version"] + ".sciplugin")
            name, _ = QFileDialog.getSaveFileName(self, tr("Подписать и сохранить пакет"), str(target),
                                                   "Scientific Plugin (*.sciplugin)")
            if not name:
                return
            target = Path(name)
            pkg.require(target.suffix.lower() == ".sciplugin", "Укажите файл .sciplugin.")
            pkg.require(not target.exists() and not target.is_symlink(), "Выберите новое имя пакета.")
            new = self.new_key.isChecked()
            select = QFileDialog.getSaveFileName if new else QFileDialog.getOpenFileName
            key, _ = select(self, tr("Закрытый ключ автора Ed25519"), str(Path.home() / "author.key"),
                            "Ed25519 (*.key)" if new else "Ed25519 (*.key *.json);;All files (*)")
            if not key:
                return
            pkg.require(Path(key).resolve() != target.resolve(), "Ключ и пакет должны быть разными файлами.")
            confirm = QMessageBox(self)
            confirm.setWindowTitle(tr("Подписать и сохранить пакет"))
            confirm.setTextFormat(Qt.TextFormat.PlainText)
            confirm.setText(tr("Подписать этот код своим ключом?") + "\n" +
                            f"{m['id']}  ·  {m['version']}  ·  {m['license']}\n" +
                            (tr("Создать новый ключ автора") + "\n" if new else "") + key)
            confirm.setInformativeText(tr("Пакет не будет установлен или запущен. Для проверки примеров "
                                          "после установки откройте паспорт метода."))
            confirm.setDetailedText(files["runtime/main.py"].decode())
            confirm.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            confirm.setDefaultButton(QMessageBox.No)
            if confirm.exec() != QMessageBox.Yes:
                return
            if new:
                pkg.trust.generate(Path(key))
            obj = paste.sign_and_save(files, Path(key), target)
            self.saved = tr("Пакет подписан") + " · " + target.name + " · SHA-256 " + obj.sha256
            folders.remember("plugins", str(target))
            self.accept()
        except (ValueError, OSError) as exc:
            self.note.setText(tr(str(exc)))
