"""Reference manager. Editing never mutates a certificate or a project snapshot."""
from pathlib import Path

from PySide6.QtCore import QIODevice, QSaveFile, QSignalBlocker, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFileDialog, QHeaderView, QInputDialog, QLineEdit,
                               QMenu, QMessageBox, QPlainTextEdit, QScrollArea, QTableWidgetItem, QWidget)

from .dialogs import Dialog
from laicp import folders
from .controls import button, combo, frame, label, lay, row, table
from laicp.notation import isotope, plain
from laicp.language import tr
from .panels import split
from .standard_editor import StandardEditor
from laicp.standard_library import catalogue_item, catalogue_query, preview_rows
from laicp.standard_library import CATALOGUES, Entry, GEOREM_URL, StandardLibrary, read_data, read_file
from laicp.standards import pack, reference_id


_LINKS = {
    "USGS · стёкла для микроанализа": "https://www.usgs.gov/centers/gggsc/science/usgs-geochemical-and-microanalytical-reference-materials-distribution",
    "NIM China · стекло NIM-RM2720": "https://www.ncrm.org.cn/Web/Ordering/MaterialDetail?autoID=45295",
    "SLIM · сульфиды UQAC": "https://sulfideslasericpms.wordpress.com/rm-available/",
    "Wang et al. · хромиты": "https://doi.org/10.1111/ggr.12496",
    "MPI-DING · природные составы стёкол": "https://doi.org/10.1029/2005GC001060",
    "IAG · каталог материалов и CRM": "https://www.geoanalyst.org/reference-material/",
}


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
    def __init__(self, raw, channels, parent=None, *, choose=False, initial=None, library=None, targets=()):
        super().__init__(parent, layout_key="library.pick" if choose else None)
        self.targets = list(targets)
        self.editing = not choose
        self.setWindowTitle("Библиотека эталонов")
        available = self.screen().availableGeometry()
        self.resize(min(1020 if choose else 1160, available.width()-30), min(650 if choose else 700, available.height()-50))
        self.lib = library or StandardLibrary()
        self.choose = choose
        self.raw, self.channels = raw, list(dict.fromkeys(channels))
        self.current = self.selected_record = None
        self.snapshot = initial
        col = lay(self, 14, 10, True)
        self.manage = button("Управление", lambda: None)
        menu = QMenu(self.manage)
        self.manage.setMenu(menu)
        self.new_action = menu.addAction("Новый эталон")
        self.new_action.triggered.connect(self.new)
        self.copy_action = menu.addAction("Редактировать копию…")
        self.copy_action.triggered.connect(self.edit_copy)
        self.copy_action.setVisible(choose)
        menu.addSeparator()
        self.load_button = button("Загрузить", lambda: None)
        sources = QMenu(self.load_button)
        self.load_button.setMenu(sources)
        self.file_action = sources.addAction("Из файла…")
        self.file_action.triggered.connect(self.browse)
        sources.addSeparator()
        sources.addAction("GeoReM…").triggered.connect(self.georem_online)
        sources.addAction("NIST…").triggered.connect(self.nist)
        self.export_button = menu.addAction("Экспорт JSON…")
        self.export_button.triggered.connect(self.export_json)
        links = menu.addMenu("Источники ↗")
        for title, url in _LINKS.items():
            links.addAction(title).triggered.connect(lambda _, u=url: QDesktopServices.openUrl(QUrl(u)))
        if not choose:
            self.new_action.setVisible(False)
            self.new_button = button("Новый эталон", self.new, symbol="plus")
            col.addWidget(row(label("Библиотека эталонов", "sampleTitle"), None, self.new_button, self.manage))
        left = frame("calibrationPane")
        left.setMinimumWidth(220)
        l = lay(left, 10, 8, True)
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
        self.search.setToolTip(self.search.placeholderText())
        self.search.setPlaceholderText("Материал или изотоп")
        l.addWidget(row(self.search, self.load_button))
        l.addWidget(self.exact_isotope)
        l.addWidget(row(self.filter, self.coverage))
        self.list = table(["Материал", "Источник", "Элементов", "Каналы"],
                          "library.chooser" if choose else "reference-library", (150, 112, 78, 78), (0, 1))
        self.list.setColumnHidden(2, choose and bool(self.channels))
        self.list.horizontalHeaderItem(2).setToolTip("Число разных элементов в составе")
        self.list.horizontalHeaderItem(3).setToolTip("Каналы серии с указанным содержанием")
        self.list.setColumnHidden(3, not self.channels)
        self.list.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        l.addWidget(self.list, 1)
        self.count = label("", "sub", True)
        l.addWidget(self.count)
        right = frame("calibrationPane")
        body = lay(right, 10, 8, True)
        self.preview = QWidget()
        preview = lay(self.preview, spacing=8, vertical=True)
        self.name = label("", "sampleTitle", True)
        self.source = label("", "sub", True)
        for field in (self.name, self.source):
            field.setProperty("keepText", True)
        self.measured = QCheckBox("Только каналы серии")
        self.measured.setChecked(bool(self.channels))
        self.measured.setVisible(bool(self.channels))
        self.measured.toggled.connect(self.show_preview)
        preview.addWidget(row(self.name, None, self.measured))
        preview.addWidget(self.source)
        self.values = table(["Канал", "В эталоне", "ppm", "Неопределённость", "Статус"],
                            "library.values", (66, 83, 87, 136, 108), (2, 4))
        self.values.setProperty("translateStatusColumns", [4])
        self.values.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.values.horizontalHeaderItem(1).setToolTip("Если указан изотоп, его значение имеет приоритет")
        self.values.horizontalHeaderItem(3).setToolTip("Исходное значение без пересчёта единиц")
        preview.addWidget(self.values, 1)
        body.addWidget(self.preview, 1)
        self.editor = StandardEditor()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.editor)
        self.scroll.setMinimumWidth(280)
        body.addWidget(self.scroll, 1)
        panes = split("library.pick" if choose else "library.main", [left, right],
                      [390, 590] if choose else [434, 669], stretch=1)
        panes.setHandleWidth(12)
        col.addWidget(panes, 1)
        self.note = label("", "sub", True)
        self.use = button("Назначить спектрам" if self.targets else "Выбрать материал", self.assign, "primary")
        self.save_button = button("Сохранить как свой…", self.save_copy, "primary")
        self.back = button("К выбору", self.return_to_list)
        close = button("Закрыть", self.reject)
        footer = row(self.note, self.manage, self.back, close, self.use, self.save_button) if choose else row(
            self.note, close, self.save_button)
        if not choose:
            self.back.setParent(self)
            self.use.setParent(self)
        self.set_editing(not choose)
        footer.layout().setStretch(0, 1)
        col.addWidget(footer)
        self.search.textChanged.connect(self.filter_entries)
        self.exact_isotope.toggled.connect(self.filter_entries)
        self.filter.currentIndexChanged.connect(self.filter_entries)
        self.coverage.currentIndexChanged.connect(self.filter_entries)
        self.list.currentCellChanged.connect(self.change_entry)
        self.list.cellDoubleClicked.connect(lambda r, _: self.assign() if choose and not self.editing and r == self.current else None)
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
            row_index = 0 if self.entries else None
            self.index = []
            for i, entry in enumerate(self.entries):
                rec = entry.record
                src = rec["source"]
                kind, missing, item = catalogue_item(entry, self.channels)
                self.index.append(item)
                user = _is_user(entry)
                elements, count = item[-2:]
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
            self.list.setCurrentCell(row_index if row_index is not None else -1, 0)
        self.set_editing(not self.choose)
        self.load_entry(row_index)
        self.filter_entries()

    def filter_entries(self):
        mass, accepts = catalogue_query(self.search.text(), self.filter.currentData(),
                                         self.coverage.currentData(), len(self.channels), self.exact_isotope.isChecked())
        self.exact_isotope.setEnabled(mass)
        self.exact_isotope.setVisible(mass)
        n = 0
        for i, item in enumerate(self.index):
            visible = accepts(item)
            self.list.setRowHidden(i, not visible)
            n += visible
        self.count.setText(f"Показано {n} из {len(self.index)}")
        if n and self.current is not None and self.list.isRowHidden(self.current) and not self.editor.dirty:
            self.list.setCurrentCell(next(i for i in range(len(self.entries)) if not self.list.isRowHidden(i)), 0)
        if not self.editing and (not n or self.values.rowCount() == 0):
            self.show_preview()
        self.status()

    def set_editing(self, editing):
        self.editing = editing
        self.preview.setVisible(not editing)
        self.scroll.setVisible(editing)
        self.save_button.setVisible(editing)
        self.use.setVisible(not editing)
        self.back.setVisible(self.choose and editing)
        self.copy_action.setVisible(not editing)

    def edit_copy(self):
        if self.current is not None and not self.list.isRowHidden(self.current):
            self.set_editing(True)
            self.load_entry(self.current)

    def return_to_list(self):
        if not self.discard():
            return
        i = self.current
        if i is None or self.list.isRowHidden(i):
            i = next((r for r in range(len(self.entries)) if not self.list.isRowHidden(r)), None)
            if i is None and self.entries:
                self.reload()
                return
        with QSignalBlocker(self.list):
            self.list.setCurrentCell(-1 if i is None else i, 0)
        self.set_editing(False)
        self.load_entry(i)

    def show_preview(self):
        self.values.setRowCount(0)
        if self.current is None or self.list.isRowHidden(self.current):
            self.name.setText(tr("Нет совпадений"))
            self.name.setToolTip("")
            self.source.clear()
            self.source.setToolTip("")
            return
        doc = self.entries[self.current].record
        self.name.setText(doc["name"])
        self.name.setToolTip(doc["name"])
        details = list(filter(None, (plain(doc["matrix"]), doc["source"], doc["origin"], doc["notes"])))
        self.source.setToolTip("\n".join(details))
        caption = "  ·  ".join(" ".join(s.split()) for s in details[:2])
        self.source.setText(caption if len(caption) <= 120 else caption[:119] + "…")
        self.source.setVisible(bool(caption))
        channels = self.channels if self.measured.isChecked() else []
        self.values.setColumnHidden(0, not channels)
        rows = list(preview_rows(doc, channels))
        self.values.setRowCount(len(rows))
        for r, (values, origin) in enumerate(rows):
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                item.setToolTip(tr("Нет значений") if values[1] == "—" else
                                "\n".join(filter(None, (value, origin))))
                self.values.setItem(r, col, item)
        self.values.scrollToTop()

    def status(self):
        dirty = self.editor.dirty
        valid = self.current is not None and not self.list.isRowHidden(self.current)
        matched = valid and (not self.channels or self.index[self.current][-1] > 0)
        self.use.setEnabled(matched and not dirty and not self.editing)
        self.export_button.setEnabled(valid and not dirty)
        self.copy_action.setEnabled(valid)
        self.save_button.setText("Сохранить эталон" if self.current is None else "Сохранить как свой…")
        if not self.editing:
            if not valid:
                self.note.setText(tr("Нет совпадений"))
            elif not matched:
                self.note.setText(tr("Нет совпадающих каналов"))
            elif self.targets:
                self.note.setText(tr("Выбрано спектров") + f" · {len(self.targets)}")
            else:
                self.note.clear()
            self.note.setToolTip("\n".join(self.targets))
            return
        self.note.setToolTip("")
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
        if self.editing:
            self.editor.set_record(self.entries[i].record if i is not None else {}, self.channels)
        else:
            if self.editor.dirty:
                self.editor.set_record({}, [])
            self.show_preview()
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
            self.set_editing(True)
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
        if not docs:
            raise ValueError(tr("В файле нет эталонов."))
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
