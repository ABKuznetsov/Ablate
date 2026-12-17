"""Build a text-only language wheel, using the same JSON parser as the host."""
from base64 import urlsafe_b64encode
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFileDialog, QLineEdit, QPlainTextEdit,
                               QMessageBox, QTableWidgetItem)

from . import components, folders, language, recipes
from .controls import button, label, lay, row, table
from .dialogs import Dialog
from .language import tr
from .panels import split


def _encode(doc):
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def parse_translation(raw):
    """Accept an SDK document or just its translations map, without merging duplicate IDs."""
    if len(raw) > recipes.MAX_LANGUAGE_BYTES:
        raise ValueError("Языковой JSON должен быть не больше 1 МиБ.")
    text = raw.decode("utf-8-sig").strip()
    if text.startswith("```"):
        block = re.fullmatch(r"\x60{3}(?:json)?\s*\n(.*)\n\x60{3}", text, re.S | re.I)
        if not block:
            raise ValueError("Вставьте один блок JSON с переводом.")
        text = block[1]
    raw = text.encode()
    doc = recipes._decode(raw, recipes.MAX_LANGUAGE_BYTES)
    if type(doc) is not dict:
        raise ValueError("Нужен шаблон языка SDK или словарь переводов.")
    if "language" in doc:
        return recipes.parse(raw)
    # Use the host's strict text, key, markup and control-character rules even
    # when only a selection of translated IDs was copied from the editor.
    recipes._language(dict(title="Translation", description="Ablate", language="xx", translations=doc))
    return dict(translations=doc)


def wheel(document, version):
    """Reproduce the offline SDK wheel layout without loading or compiling build.py."""
    raw = _encode(document)
    recipe = recipes.parse(raw)
    if "language" not in recipe:
        raise ValueError("Нужен языковой пакет.")
    key = "plugin:language-" + recipe["language"]
    name = components.filename(key, version)
    module = components.module_name(key)
    info = f"{module}-{version}.dist-info/"
    metadata = (f"Metadata-Version: 2.4\nName: {module.replace('_', '-')}\nVersion: {version}\n"
                "Requires-Python: >=3.15,<3.16\nX-Ablate-API: 1\nX-Ablate-Plugin-API: 1\n"
                "X-Ablate-Operation: language\n\n")
    members = {module + ".json": raw, info + "METADATA": metadata.encode("ascii"),
               info + "WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n\n"}
    record = info + "RECORD"
    lines = []
    for path, data in members.items():
        digest = urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode()
        lines.append(f"{path},sha256={digest},{len(data)}\n")
    members[record] = ("".join(lines) + record + ",,\n").encode()
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for path, data in members.items():
            entry = ZipInfo(path)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)
    blob = output.getvalue()
    digest = sha256(blob).hexdigest()
    with TemporaryDirectory(prefix="AblateLanguage-") as root:
        path = Path(root) / name
        path.write_bytes(blob)
        if components.recipe(key, path, digest) != recipe:
            raise ValueError("Проверка языкового пакета не пройдена.")
    return name, blob, digest


class LanguageBuilder(Dialog):
    def __init__(self, parent=None):
        super().__init__(parent, layout_key="plugins.language")
        self.setWindowTitle("Создать языковой пакет")
        self.resize(900, 600)
        self.setSizeGripEnabled(True)
        self.saved = ""
        self.catalog = language.catalog()
        self.translations = {}
        col = lay(self, 14, 8, True)
        self.title, self.code, self.version, self.description = QLineEdit(), QLineEdit(), QLineEdit("1.0.0"), QLineEdit()
        self.title.setPlaceholderText("Français")
        self.code.setPlaceholderText("fr")
        self.code.setMaximumWidth(70)
        self.version.setMaximumWidth(110)
        self.description.setPlaceholderText("Описание пакета")
        col.addWidget(row(label("Название языка"), self.title, label("Код языка"), self.code, "Версия", self.version))
        col.addWidget(self.description)
        col.addWidget(label("Меняйте только перевод. Пустые строки используют английский текст. "
                            "Кнопка «Вставить JSON» принимает документ SDK или словарь по ID.", "sub", True))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Найти по тексту или ID")
        col.addWidget(row(self.search, button("Открыть JSON…", self.open_file),
                          button("Вставить JSON", self.paste), button("Копировать строки", self.copy)))
        self.grid = table(["English", "Перевод", "ID"], "plugins.language", (300, 300, 165), (0, 1))
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.grid.setRowCount(len(self.catalog))
        self.keys = sorted(self.catalog, key=lambda key: (not self.catalog[key][0].isalpha(),
                                                         self.catalog[key].casefold()))
        self.indices = {key: i for i, key in enumerate(self.keys)}
        for i, key in enumerate(self.keys):
            for c, text in enumerate((self.catalog[key], "", key)):
                item = QTableWidgetItem(text)
                if c != 1:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.grid.setItem(i, c, item)
        self.grid.itemChanged.connect(self.edit)
        self.search.textChanged.connect(self.filter)
        QShortcut(QKeySequence.StandardKey.Paste, self.grid, self.paste).setContext(Qt.ShortcutContext.WidgetShortcut)
        self.source = QPlainTextEdit()
        self.source.setReadOnly(True)
        self.translation = QPlainTextEdit()
        self.translation.setPlaceholderText(tr("Перевод"))
        detail = split("plugins.language.editors", [self.source, self.translation], [400, 400])
        col.addWidget(split("plugins.language.preview", [self.grid, detail], [315, 85], vertical=True), 1)
        self.grid.currentCellChanged.connect(self.select)
        self.translation.textChanged.connect(self.edit_full_text)
        self.grid.setCurrentCell(0, 1)
        self.note = label("", "sub", True)
        col.addWidget(self.note)
        col.addWidget(row(button("Шаблон SDK…", self.template), button("Сохранить JSON…", self.save_json),
                          None, button("Отмена", self.reject), button("Собрать .whl…", self.save, "primary")))
        self.progress()

    def progress(self):
        count = len(self.catalog.keys() & self.translations.keys())
        self.note.setText(tr("Заполнено строк") + f"  {count} / {len(self.catalog)}")

    def edit(self, item):
        if item.column() != 1:
            return
        key = self.keys[item.row()]
        if item.text().strip():
            self.translations[key] = item.text()
        else:
            self.translations.pop(key, None)
        if item.row() == self.grid.currentRow() and self.translation.toPlainText() != item.text():
            self.select()
        self.progress()

    def select(self, *_):
        i = self.grid.currentRow()
        valid = i >= 0 and not self.grid.isRowHidden(i)
        self.translation.setEnabled(valid)
        self.source.setPlainText(self.catalog[self.keys[i]] if valid else "")
        with QSignalBlocker(self.translation):
            self.translation.setPlainText(self.grid.item(i, 1).text() if valid else "")

    def edit_full_text(self):
        i = self.grid.currentRow()
        if i >= 0 and not self.grid.isRowHidden(i):
            self.grid.item(i, 1).setText(self.translation.toPlainText())

    def filter(self):
        needle = self.search.text().casefold()
        for i, key in enumerate(self.keys):
            self.grid.setRowHidden(i, not any(needle in s.casefold() for s in (
                key, self.catalog[key], self.translations.get(key, ""))))
        if self.grid.currentRow() < 0 or self.grid.isRowHidden(self.grid.currentRow()):
            index = next((i for i in range(len(self.keys)) if not self.grid.isRowHidden(i)), -1)
            self.grid.setCurrentCell(index, 1)
        self.select()

    def load(self, raw):
        doc = parse_translation(raw)
        values = doc["translations"]
        if not (self.catalog.keys() & values.keys()):
            raise ValueError("В этом переводе нет ID текущей версии Ablate.")
        full = "language" in doc
        if self.translations and (full or any(self.translations.get(k, v) != v for k, v in values.items())):
            if QMessageBox.question(self, tr("Перевод"),
                                    tr("Заменить текущий перевод?") if full else tr("Заменить совпадающие строки?"),
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
        if full:
            self.title.setText(doc["title"])
            self.code.setText(doc["language"])
            self.description.setText(doc["description"])
            self.translations.clear()
        self.translations.update(values)
        with QSignalBlocker(self.grid):
            for i, key in enumerate(self.keys):
                self.grid.item(i, 1).setText(self.translations.get(key, ""))
        self.filter()
        self.progress()
        unknown = len(self.translations.keys() - self.catalog.keys())
        if unknown:
            self.note.setText(self.note.text() + "  ·  " + tr("Сохранены ID другой версии") + f"  {unknown}")

    def open_file(self):
        file, _ = QFileDialog.getOpenFileName(self, tr("Открыть JSON…"), str(folders.last("plugins")), "JSON (*.json)")
        if not file:
            return
        try:
            with Path(file).open("rb") as stream:
                self.load(stream.read(recipes.MAX_LANGUAGE_BYTES + 1))
            folders.remember("plugins", file)
        except (ValueError, OSError) as exc:
            self.note.setText(tr(str(exc)))

    def paste(self):
        try:
            self.load(QApplication.clipboard().text().encode())
        except ValueError as exc:
            self.note.setText(tr(str(exc)))

    def copy(self):
        chosen = [self.keys[r.row()] for r in self.grid.selectionModel().selectedRows()
                  if not self.grid.isRowHidden(r.row())]
        if not chosen:
            self.note.setText(tr("Выделите строки для перевода."))
            return
        data = {k: self.translations.get(k, self.catalog[k]) for k in chosen}
        QApplication.clipboard().setText(json.dumps(data, ensure_ascii=False, indent=2))
        self.note.setText(tr("В буфер скопировано строк") + f"  {len(data)}")

    def document(self):
        code = self.code.text().strip()
        title = self.title.text().strip()
        return recipes.parse(_encode(dict(title=title, description=self.description.text().strip() or title,
                                          language=code, translations=self.translations)))

    def template(self):
        self._save_json(dict(title="Language template", description="Ablate interface strings for translation",
                             language="xx", translations=self.catalog))

    def save_json(self):
        try:
            self._save_json(self.document())
        except ValueError as exc:
            self.note.setText(tr(str(exc)))

    def _save_json(self, doc):
        name = "ablate_plugin_language_" + doc["language"] + ".json"
        file, _ = QFileDialog.getSaveFileName(self, tr("Сохранить JSON…"), str(Path(folders.last("plugins")) / name),
                                              "JSON (*.json)")
        if not file:
            return
        try:
            data = json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True).encode()
            if len(data) > recipes.MAX_LANGUAGE_BYTES:
                data = _encode(doc)
            recipes.parse(data)
            with Path(file).open("xb") as stream:
                stream.write(data)
            folders.remember("plugins", file)
            self.note.setText(tr("Сохранено") + " · " + Path(file).name)
        except (ValueError, OSError) as exc:
            self.note.setText(tr(str(exc)))

    def save(self):
        try:
            name, blob, digest = wheel(self.document(), self.version.text().strip())
            folder = QFileDialog.getExistingDirectory(self, tr("Папка для языкового пакета"), str(folders.last("plugins")))
            if not folder:
                return
            path = Path(folder) / name
            with path.open("xb") as stream:
                stream.write(blob)
            folders.remember("plugins", str(path))
            self.saved = tr("Языковой пакет собран") + f" · {name} · SHA-256 {digest}"
            self.accept()
        except (ValueError, OSError) as exc:
            self.note.setText(tr(str(exc)))


def build_language(parent):
    dialog = LanguageBuilder(parent)
    if dialog.exec() and dialog.saved:
        parent.note.setText(dialog.saved)
    dialog.deleteLater()
