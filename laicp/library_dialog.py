"""Reference manager. Editing never mutates a certificate or a project snapshot."""
from pathlib import Path
import re

from PySide6.QtCore import QIODevice, QSaveFile, QSignalBlocker, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFileDialog, QHeaderView, QInputDialog, QLineEdit,
                               QMenu, QMessageBox, QPlainTextEdit, QScrollArea, QTableWidgetItem, QWidget)

from .dialogs import Dialog
from . import folders
from .controls import button, combo, label, lay, row, table
from .notation import isotope, plain
from .panels import split
from .standard_editor import StandardEditor
from .standard_import import normalize_key
from .standard_library import CATALOGUES, Entry, GEOREM_URL, StandardLibrary, read_data, read_file
from .standards import matched_key, pack, reference_id


_LINKS = {
    "USGS · стёкла для микроанализа": "https://www.usgs.gov/centers/gggsc/science/usgs-geochemical-and-microanalytical-reference-materials-distribution",
    "NIM China · стекло NIM-RM2720": "https://www.ncrm.org.cn/Web/Ordering/MaterialDetail?autoID=45295",
    "SLIM · сульфиды UQAC": "https://sulfideslasericpms.wordpress.com/rm-available/",
    "Wang et al. · хромиты": "https://doi.org/10.1111/ggr.12496",
    "MPI-DING · природные составы стёкол": "https://doi.org/10.1029/2005GC001060",
    "IAG · каталог материалов и CRM": "https://www.geoanalyst.org/reference-material/",
}


def _compact(value):
    return re.sub(r"[\W_]", "", value.casefold())


def _is_user(entry):
    return entry.kind == "user" or entry.record.get("category") == "user"


def georem_rows(name, text):
    if not text.strip():
        raise ValueError("Вставьте таблицу GeoReM вместе с заголовками.")
    lines = ["GeoReM Preferred Values", name.strip(), text.strip()]
    docs = read_data("GeoReM.tsv", "\n".join(lines).encode())
    for doc in docs:
        if doc["name"] == "GeoReM" and not name.strip():
            raise ValueError("Укажите название материала.")
        doc["source"] = doc["source"] or "GeoReM Preferred Values"
        doc["url"] = doc["url"] or GEOREM_URL
    return docs


class LibraryDialog(Dialog):
    def __init__(self, raw, channels, parent=None, *, choose=False, initial=None, library=None):
        super().__init__(parent)
        self.setWindowTitle("Библиотека эталонов")
        available = self.screen().availableGeometry()
        self.resize(min(1160, available.width()-30), min(700, available.height()-50))
        self.lib = library or StandardLibrary()
        self.choose = choose
        self.raw, self.channels = raw, list(dict.fromkeys(channels))
        self.current = self.selected_record = None
        self.snapshot = initial
        col = lay(self, 14, 10, True)
        links = button("Источники ↗", lambda: None)
        menu = QMenu(links)
        for title, url in _LINKS.items():
            menu.addAction(title).triggered.connect(lambda _, u=url: QDesktopServices.openUrl(QUrl(u)))
        links.setMenu(menu)
        self.export_button = button("Экспорт JSON…", self.export_json)
        self.new_button = button("Новый эталон", self.new, symbol="plus")
        col.addWidget(row(label("Библиотека эталонов", "sampleTitle", True), None,
                          self.new_button,
                          button("Импорт…", self.browse, symbol="upload"),
                          button("GeoReM…", self.georem_online, hint="Открыть каталог GeoReM и скачанные эталоны"),
                          button("NIST…", self.nist),
                          links, self.export_button))
        left = QWidget()
        left.setMinimumWidth(175)
        l = lay(left, vertical=True)
        self.search = QLineEdit(placeholderText="Поиск по названию, источнику или составу")
        self.search.setClearButtonEnabled(True)
        self.exact_isotope = QCheckBox("Только изотоп")
        self.exact_isotope.setToolTip("При поиске ⁵⁷Fe показывать только карточки с ⁵⁷Fe. "
                                      "По умолчанию подходит и содержание Fe.")
        self.filter = combo({"": "Все источники", "user": "Мои эталоны · USER", "nist": "Сертификаты NIST",
                             "geo": "GeoReM", **CATALOGUES, "iolite": "Iolite", "imported": "Импортированные"})
        self.coverage = combo({"": "Любое покрытие", "all": "Все каналы серии", "any": "Есть совпадения",
                               "partial": "Часть каналов", "none": "Нет совпадений"})
        self.coverage.setAccessibleName("Покрытие каналов серии")
        self.coverage.setVisible(bool(self.channels))
        for box in (self.filter, self.coverage):
            box.setSizeAdjustPolicy(box.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        l.addWidget(row(self.search, self.exact_isotope))
        l.addWidget(row(self.filter, self.coverage))
        self.list = table(["Материал", "Источник", "Элементов", "Каналы"], "reference-library",
                          (143, 105, 78, 70), (0, 1))
        self.list.horizontalHeaderItem(2).setToolTip("Число разных элементов в составе")
        self.list.horizontalHeaderItem(3).setToolTip("Каналы серии с указанным содержанием")
        self.list.setColumnHidden(3, not self.channels)
        self.list.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        l.addWidget(self.list, 1)
        self.count = label("", "sub", True)
        l.addWidget(self.count)
        self.editor = StandardEditor()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.editor)
        scroll.setMinimumWidth(280)
        col.addWidget(split("library.main", [left, scroll], [434, 669], stretch=1), 1)
        self.note = label("", "sub", True)
        self.use = button("Назначить спектрам", self.assign, "primary")
        self.use.setVisible(choose)
        self.save_button = button("Сохранить как свой…", self.save_copy, "" if choose else "primary")
        footer = row(self.note, self.save_button, button("Закрыть", self.reject), self.use)
        footer.layout().setStretch(0, 1)
        col.addWidget(footer)
        self.search.textChanged.connect(self.filter_entries)
        self.exact_isotope.toggled.connect(self.filter_entries)
        self.filter.currentIndexChanged.connect(self.filter_entries)
        self.coverage.currentIndexChanged.connect(self.filter_entries)
        self.list.currentCellChanged.connect(self.change_entry)
        self.editor.edited.connect(self.status)
        self.reload(reference_id(initial) if initial else None)

    def reload(self, uid=None):
        self.entries = self.lib.entries(self.raw)
        if self.snapshot and all(e.uid != reference_id(self.snapshot) for e in self.entries):
            self.entries.insert(0, Entry("snapshot", self.snapshot))
        with (QSignalBlocker(self.list), QSignalBlocker(self.filter), QSignalBlocker(self.search),
              QSignalBlocker(self.coverage), QSignalBlocker(self.exact_isotope)):
            self.filter.setCurrentIndex(0)
            self.coverage.setCurrentIndex(0)
            self.exact_isotope.setChecked(False)
            self.search.clear()
            self.list.setRowCount(len(self.entries))
            row_index = 0
            self.index = []
            for i, entry in enumerate(self.entries):
                rec = entry.record
                src = rec["source"]
                geo = "georem" in src.casefold()
                tags = {entry.kind, ""}
                user = _is_user(entry)
                if user:
                    tags.add("user")
                    kind = "USER · проект" if entry.kind == "snapshot" else f"USER · v{entry.version}"
                else:
                    kind = {"imported": "Импорт", "project": "Iolite", "iolite": "Iolite",
                            "nist": "NIST", "snapshot": "Из проекта", **CATALOGUES}[entry.kind]
                    if geo and entry.kind in ("project", "iolite", "imported") and not rec.get("based_on"):
                        kind = "GeoReM"
                    if entry.kind == "imported":
                        kind += f" · v{entry.version}"
                if geo:
                    tags.add("geo")
                if entry.kind == "project":
                    tags.add("iolite")
                keys = set(rec["values"])
                elements = {key.rstrip("0123456789") for key in keys}
                name = _compact(rec["name"])
                # The instrument labels the same material “NIST 610” rather than “NIST SRM 610”.
                alias = re.sub(r"nistsrm(?=[0-9])", "nist", name)
                text = " ".join((name, alias, _compact(src), _compact(plain(rec["matrix"])), _compact(kind)))
                missing = [c for c in self.channels if not matched_key(keys, c)]
                count = len(self.channels) - len(missing)
                self.index.append((text, tags, keys, elements, count))
                for j, text in enumerate((rec["name"], kind, str(len(elements)), f"{count}/{len(self.channels)}")):
                    cell = QTableWidgetItem(text)
                    if user and j == 1:
                        font = cell.font()
                        font.setBold(True)
                        cell.setFont(font)
                    if j >= 2:
                        cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if j == 2:
                        cell.setToolTip(", ".join(sorted(elements)))
                    elif j == 3:
                        cell.setToolTip("Нет значений · " + ", ".join(map(isotope, missing)) if missing
                                        else "Все каналы серии")
                    else:
                        cell.setToolTip("\n".join(filter(None, (rec["name"], src, rec["origin"]))))
                    self.list.setItem(i, j, cell)
                if uid and entry.uid == uid:
                    row_index = i
            self.list.setCurrentCell(row_index, 0)
        self.load_entry(row_index)
        self.filter_entries()

    def filter_entries(self):
        search = self.search.text().strip()
        q, kind = _compact(search), self.filter.currentData()
        key = normalize_key(search)
        if not key and search.islower():
            key = normalize_key(re.sub("[a-z]+", lambda m: m[0].capitalize(), search))
        mass = bool(key and key[-1].isdigit())
        self.exact_isotope.setEnabled(mass)
        exact = mass and self.exact_isotope.isChecked()
        coverage = self.coverage.currentData()
        total = len(self.channels)
        matrix = _compact(plain(search))
        n = 0
        for i, (text, tags, keys, elements, count) in enumerate(self.index):
            # A request for ⁵⁷Fe may use Fe, never a different mass or a number in a material name.
            if mass:
                match = key in keys if exact else bool(matched_key(keys, key))
            elif key:
                match = key in elements
            else:
                match = q in text or matrix in text
            covered = (not coverage or coverage == "all" and count == total or coverage == "any" and count > 0
                       or coverage == "partial" and 0 < count < total or coverage == "none" and count == 0)
            visible = kind in tags and match and covered
            self.list.setRowHidden(i, not visible)
            n += visible
        self.count.setText(f"Показано {n} из {len(self.index)}")
        if n and self.current is not None and self.list.isRowHidden(self.current) and not self.editor.dirty:
            self.list.setCurrentCell(next(i for i in range(len(self.entries)) if not self.list.isRowHidden(i)), 0)
        self.status()

    def status(self):
        dirty = self.editor.dirty
        valid = self.current is not None and not self.list.isRowHidden(self.current)
        self.use.setEnabled(valid and not dirty)
        self.export_button.setEnabled(valid and not dirty)
        self.save_button.setText("Сохранить эталон" if self.current is None else "Сохранить как свой…")
        self.note.setText("Новый эталон будет сохранён в «Мои эталоны · USER»." if self.current is None else
                          "Сохраните изменения как свой эталон." if dirty else
                          "Выберите карточку в списке." if self.current is not None and not valid else
                          "Исходная карточка сохранится без изменений.")

    def discard(self):
        return not self.editor.dirty or QMessageBox.question(
            self, "Карточка эталона", "Отменить несохранённые изменения карточки?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def reject(self):
        if self.discard():
            super().reject()

    def load_entry(self, i):
        self.current = i
        self.editor.set_record(self.entries[i].record if i is not None else {}, self.channels)
        self.status()

    def change_entry(self, i, *_):
        if i >= 0 and i != self.current:
            if self.discard():
                self.load_entry(i)
            else:
                with QSignalBlocker(self.list):
                    self.list.setCurrentCell(self.current if self.current is not None else -1, 0)

    def new(self):
        if self.discard():
            with QSignalBlocker(self.list):
                self.list.clearSelection()
                self.list.setCurrentCell(-1, -1)
            self.load_entry(None)
            self.editor.name.setFocus()

    def warn(self, exc):
        QMessageBox.warning(self, "Библиотека эталонов", str(exc))

    def save_copy(self):
        try:
            doc = self.editor.record()
            entry = self.entries[self.current] if self.current is not None else None
            name = doc["name"]
            if entry:
                if not _is_user(entry) and name == entry.record["name"]:
                    name += " · мой"
                name, ok = QInputDialog.getText(self, "Сохранить как свой", "Название в моей библиотеке", text=name)
                if not ok:
                    return
            existing = [e for e in self.entries if e.record["name"].casefold() == name.strip().casefold()]
            if any(not _is_user(e) for e in existing):
                raise ValueError("Это название уже есть в источниках. Укажите другое имя для своего эталона.")
            if existing and entry is None:
                if any(dict(e.record, category="user") == dict(doc, category="user") for e in existing):
                    raise ValueError("Эталон с таким названием и составом уже сохранён в разделе «Мои эталоны».")
                answer = QMessageBox.question(
                    self, "Повтор названия", f"Эталон «{name}» уже есть в библиотеке. "
                    "Сохранить отдельную версию? Прежняя карточка останется доступна.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
                if answer != QMessageBox.StandardButton.Yes:
                    return
            saved = self.lib.save_as(entry.record if entry else None, doc, name)
            self.reload(saved.uid)
            self.note.setText(f"Сохранено в «Мои эталоны» · USER · v{saved.version}")
        except (ValueError, OSError) as exc:
            self.warn(exc)

    def assign(self):
        if self.use.isEnabled():
            self.selected_record = self.entries[self.current].record
            self.accept()

    def import_records(self, docs):
        if not self.discard():
            return
        summary = "\n".join(f"{r['name']}  ·  {len(r['values'])} знач." for r in docs[:8])
        excluded = sum(r.get("excluded", 0) for r in docs)
        if len(docs) > 8:
            summary += f"\n… и ещё {len(docs)-8}"
        summary += f"\n\nИсключено строк — {excluded}. Проверьте примечания в карточках."
        if QMessageBox.question(self, f"Добавить в библиотеку ({len(docs)})?", summary) == QMessageBox.StandardButton.Yes:
            saved = self.lib.add_imports(docs)
            self.reload(saved[0].uid)

    def browse(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Загрузить эталоны", str(folders.last("standards")),
            "Эталоны (*.xlsx *.csv *.tsv *.txt *.pdf *.json *.zip *.rar)")
        if not paths:
            return
        folders.remember("standards", paths[0])
        try:
            def pdf_text(payload):
                from .nist_pdf import extract_text
                return extract_text(payload)
            self.import_records([r for path in paths for r in read_file(path, pdf_text)])
        except (OSError, ValueError, ImportError) as exc:
            self.warn(exc)

    def georem_online(self):
        from .georem_dialog import GeoDialog
        if not self.discard():
            return
        dialog = GeoDialog(self, self.choose)
        try:
            accepted = dialog.exec()
            if accepted and dialog.chosen and self.choose:
                self.selected_record = dialog.chosen
                self.accept()
            elif dialog.updated or dialog.chosen:
                self.reload(reference_id(dialog.chosen) if dialog.chosen else dialog.updated)
                self.filter.setCurrentIndex(self.filter.findData("geo"))
            if dialog.paste_requested:
                self.georem()
        except (ValueError, OSError) as exc:
            self.warn(exc)
        finally:
            dialog.deleteLater()

    def georem(self):
        d = Dialog(self, layout_key="library.georem")
        d.setWindowTitle("GeoReM · Preferred Values")
        d.resize(580, 360)
        col = lay(d, 14, 10, True)
        col.addWidget(row(button("Открыть GeoReM ↗", lambda: QDesktopServices.openUrl(QUrl(GEOREM_URL))),
                          None, button("Из файла…", lambda: (d.reject(), self.browse()))))
        col.addWidget(label("Скопируйте таблицу вместе с заголовками Item, Value и Unit. "
                            "Для таблицы без Sample Name введите название материала.", "sub", True))
        name = QLineEdit(placeholderText="Название материала")
        paste = QPlainTextEdit(placeholderText="Вставьте строки таблицы из браузера или Excel  ·  Ctrl+V")
        col.addWidget(name)
        col.addWidget(paste, 1)
        def save():
            try:
                self.import_records(georem_rows(name.text(), paste.toPlainText()))
                d.accept()
            except (OSError, ValueError) as exc:
                self.warn(exc)
        col.addWidget(row(None, button("Отмена", d.reject), button("Продолжить", save, "primary")))
        d.exec()

    def nist(self):
        number, ok = QInputDialog.getItem(self, "Загрузить с сайта NIST", "Сертификат SRM", ["610", "612"], 0, False)
        if ok:
            try:
                from .nist_online import fetch_certificate
                from .nist_pdf import extract_text
                data = fetch_certificate(number, self)
                if data:
                    self.import_records(read_data(number+".pdf", extract_text(data).encode(), "nist_text"))
            except (OSError, ValueError, ImportError) as exc:
                self.warn(exc)

    def export_json(self):
        if not self.export_button.isEnabled():
            return
        try:
            doc = self.entries[self.current].record
            suggested = folders.last("standards") / "standard.json"
            path, _ = QFileDialog.getSaveFileName(self, "Экспорт карточки", str(suggested), "Ablate (*.json)")
            if path:
                data = pack([doc])
                f = QSaveFile(str(Path(path)))
                if not f.open(QIODevice.OpenModeFlag.WriteOnly) or f.write(data) != len(data) or not f.commit():
                    raise OSError(f.errorString())
                folders.remember("standards", path)
        except (OSError, ValueError) as exc:
            self.warn(exc)
