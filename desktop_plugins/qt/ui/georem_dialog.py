"""On-demand GeoReM browser. No implicit composition changes on refresh."""
from queue import Empty, SimpleQueue
import re
from threading import Thread

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QAbstractItemView, QCheckBox, QLineEdit, QTableView, QTableWidgetItem

from .rendering.models import RowTableModel

from laicp import georem_online
from .columns import columns
from .controls import button, combo, label, lay, row, shown, table
from .dialogs import Dialog
from laicp.georem_cache import GeoCache, record_key, saved_records
from laicp.language import tr
from laicp.notation import isotope
from .panels import split
from laicp.standard_library import GEOREM_URL
from laicp.standards import matched_key, value_info


def _search(text):
    return re.sub(r"nistsrm(?=\d)", "nist", re.sub(r"[\W_]", "", text.casefold()))


def _material_key(material, column):
    return material[0] if column == 0 else None


def _worker(queue, fn, args):
    # No QObject, user data or project path is passed to the network thread.
    try:
        queue.put((fn(*args), ""))
    except Exception as exc:
        queue.put((None, str(exc) or type(exc).__name__))


def _download(kind, names):
    aqueous = {}
    docs, warnings = georem_online.fetch_records(kind, names, aqueous=aqueous)
    return docs, warnings, aqueous


def _grid(headers, name, widths, expand):
    grid = table(headers, "georem." + name, widths, expand)
    grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    grid.setWordWrap(False)
    return grid


class GeoDialog(Dialog):
    def __init__(self, owner, choose):
        super().__init__(owner, layout_key="library.georem.online")
        self.setWindowTitle("GeoReM")
        self.resize_default(1040, 670)
        self.choose = choose
        self.lib = owner.lib.georem_library()
        self.cache = GeoCache(owner.lib.georem_dir)
        self.entries = owner.entries
        self.channels = owner.channels
        self.chosen = None
        self.paste_requested = False
        self.updated = None
        self.job = None
        self.timer = QTimer(self, interval=60)
        self.timer.timeout.connect(self.poll)
        self.names, self.docs, self.rows, self.aqueous = {}, [], [], []
        self.saved, self.cached = {}, set()
        self._selected_key = ""
        self._ready = False
        layout = lay(self, 14, 9, True)
        self.kind = combo({"preferred": "Preferred Values", "published": "Published Values"})
        self.kind.setAccessibleName("Каталог GeoReM")
        self.date = label("", "sub")
        self.refresh = button("Обновить список", self.refresh_catalog)
        self.web = button("GeoReM ↗", self.open_site)
        layout.addWidget(row(label("GeoReM", "sampleTitle"), self.kind, self.date, None,
                             button("Вставить таблицу…", self.paste), self.refresh, self.web))
        left = lay(vertical=True)
        self.query = QLineEdit(placeholderText="Название, номер или поставщик")
        self.query.setClearButtonEnabled(True)
        self.local = QCheckBox("Только скачанные")
        left.addWidget(self.query)
        self.count = label("", "sub")
        left.addWidget(row(self.local, None, self.count))
        self.materials = QTableView()
        self.material_model = RowTableModel(
            (tr("Материал"), tr("Доступ")), self._material_text, parent=self.materials,
            roles={Qt.UserRole: _material_key, Qt.ToolTipRole: _material_key})
        self.materials.setModel(self.material_model)
        self.materials.setShowGrid(False)
        self.materials.setAlternatingRowColors(True)
        self.materials.setWordWrap(False)
        self.materials.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.materials.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.materials.setSelectionMode(QAbstractItemView.SingleSelection)
        self.materials.verticalHeader().hide()
        self.materials.verticalHeader().setDefaultSectionSize(28)
        columns(self.materials, "georem.materials", (192, 106), (0,))
        left.addWidget(self.materials, 1)
        self.bulk = button("Скачать все рекомендованные", self.bulk_download)
        left.addWidget(self.bulk)
        right = lay(vertical=True)
        self.heading = label("", "heading", True)
        right.addWidget(self.heading)
        self.explain = label("", "sub", True)
        right.addWidget(self.explain)
        self.options = _grid(["Состав", "Элементов", "Каналы"], "sources", (310, 92, 82), (0,))
        self.grid = _grid(["Элемент", "Содержание, ppm", "Неопределённость", "Статус"],
                          "composition", (82, 142, 155, 110), (1, 2))
        right.addWidget(split("georem.preview", [self.options, self.grid], [156, 258], vertical=True, stretch=1), 1)
        self.source = label("", "sub", True)
        self.source.setTextInteractionFlags(Qt.TextSelectableByMouse)
        right.addWidget(self.source)
        layout.addWidget(split("georem.main", [left, right], [315, 660], stretch=1), 1)
        self.status = label("", "sub", True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.status)
        self.refresh_one = button("Обновить состав", lambda: self.fetch(False))
        self.refresh_one.setToolTip("Проверить сайт GeoReM. Сохранённые версии останутся в библиотеке.")
        self.apply = button("", self.confirm, "primary")
        self.close_btn = button("Закрыть", self.reject)
        self.folder = label("Скачанные эталоны остаются на этом компьютере.", "sub", True)
        self.folder.setToolTip(str(owner.lib.georem_dir))
        footer = row(self.folder, self.refresh_one, self.close_btn, self.apply)
        footer.layout().setStretch(0, 1)
        layout.addWidget(footer)
        self.kind.currentIndexChanged.connect(self.load)
        self.query.textChanged.connect(self.filter)
        self.local.toggled.connect(self.filter)
        self.materials.selectionModel().currentRowChanged.connect(self._material_changed)
        self.options.currentCellChanged.connect(self.preview)

    @property
    def mode(self):
        return self.kind.currentData()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._ready:
            self._ready = True
            self.load()
            self.query.setFocus()

    def open_site(self):
        url = GEOREM_URL if self.mode == "preferred" else "https://georem.earth/sample_query.asp"
        QDesktopServices.openUrl(QUrl(url))

    def paste(self):
        self.paste_requested = True
        self.reject()

    def done(self, result):
        self.timer.stop()
        self.job = None
        super().done(result)

    def start(self, message, fn, args, handler):
        if self.job:
            return
        queue = SimpleQueue()
        self.job = (queue, handler)
        for w in (self.kind, self.refresh, self.query, self.local, self.materials, self.options,
                  self.bulk, self.apply, self.refresh_one):
            w.setEnabled(False)
        self.status.setText(tr(message))
        Thread(target=_worker, args=(queue, fn, args), daemon=True).start()
        self.timer.start()

    def poll(self):
        if not self.job:
            return
        queue, handler = self.job
        try:
            result, error = queue.get_nowait()
        except Empty:
            return
        self.timer.stop()
        self.job = None
        for w in (self.kind, self.refresh, self.query, self.local, self.materials, self.options):
            w.setEnabled(True)
        self.status.clear()
        self.buttons()
        if error:
            self.status.setText(tr(error))
            return
        try:
            handler(result)
        except (ValueError, OSError) as exc:
            self.status.setText(tr(str(exc)))

    def load(self):
        self.saved = saved_records(self.mode, self.entries)
        self.cached = set()
        self.status.clear()
        with QSignalBlocker(self.query):
            self.query.clear()
        with QSignalBlocker(self.local):
            self.local.setChecked(False)
        self.bulk.setVisible(self.mode == "preferred")
        try:
            names, date = self.cache.catalog(self.mode)
            self.cached = self.cache.available(self.mode)
        except (ValueError, OSError) as exc:
            self.show_catalog({}, "")
            self.status.setText(tr(str(exc)))
            return
        self.show_catalog(names, date)
        if not names and not self.saved:
            self.refresh_catalog()

    def refresh_catalog(self):
        self.start("Загрузка списка GeoReM…", georem_online.fetch_catalog, (self.mode,), self.received_names)

    def received_names(self, names):
        date = self.cache.save_catalog(self.mode, names)
        self.show_catalog(names, date)

    def show_catalog(self, names, date):
        self.date.setText(date)
        self.names = dict(names)
        for key, docs in self.saved.items():
            self.names.setdefault(key, docs[0]["name"])
        self.rows = [(key, title, _search(title + " " + key)) for key, title in self.names.items()]
        self.filter(refresh=True)

    def _material_text(self, material, column):
        key, title, _ = material
        if column == 0:
            return title
        return tr("В библиотеке" if key in self.saved else "Скачан" if key in self.cached else "Онлайн")

    def _material_changed(self, current, previous):
        self.select(current.row())

    def filter(self, *_, refresh=False):
        if self.job:
            return
        q = _search(self.query.text())
        local = self.local.isChecked()
        rows = self.rows if not q and not local else [
            row for row in self.rows if q in row[2] and (not local or row[0] in self.cached or row[0] in self.saved)]
        self.count.setText(f"{len(rows)} / {len(self.rows)}")
        model = self.material_model
        active = 0 if len(rows) == 1 else -1
        if self._selected_key and len(rows) > 1:
            active = next((i for i, row in enumerate(rows) if row[0] == self._selected_key), -1)
        if rows != model.rows:
            with QSignalBlocker(self.materials.selectionModel()):
                model.set_rows(rows)
                self.materials.setCurrentIndex(model.index(active, 0))
            if active >= 0:
                # The previous filter can still constrain the vertical scrollbar.
                self.materials.doItemsLayout()
                self.materials.scrollTo(self.materials.currentIndex())
        elif refresh and rows:
            model.invalidate(0, len(rows)-1, 1, 1, [Qt.DisplayRole])
        if refresh or self._selected_key != (rows[active][0] if active >= 0 else ""):
            self.select(active)

    def select(self, i, *_):
        self.status.clear()
        self._selected_key = self.material_model.rows[i][0] if i >= 0 else ""
        key = self._selected_key
        self.heading.setText(self.names.get(key, tr("Выберите материал слева")))
        self.explain.setText(tr("Для калибровки используются массовые доли элементов. Составы можно скачать по одному или все сразу."
                                if self.mode == "preferred" else
                                "Выберите состав из публикации или сводную карточку. Диапазоны не усредняются."))
        docs, warnings, self.aqueous = [], [], []
        if key in self.cached:
            try:
                docs, warnings, self.aqueous = self.cache.preview(self.mode, key)
            except (ValueError, KeyError, TypeError, OSError) as exc:
                warnings = [str(exc)]
        docs = docs or self.saved.get(key, [])
        if self.aqueous:
            warnings.insert(0, "Для пересчёта мкг/л в ppm нужна плотность. Значения не пересчитаны.")
        self.show_docs(docs, warnings)

    def show_docs(self, docs, warnings):
        self.docs = docs
        self.status.setToolTip("\n".join(map(tr, warnings)))
        self.status.setText("   ·   ".join(map(tr, warnings[:2])) + (f"  (+{len(warnings)-2})" if len(warnings)>2 else ""))
        with QSignalBlocker(self.options):
            self.options.clearContents()
            self.options.setRowCount(len(docs) + bool(self.aqueous))
            for i, doc in enumerate(docs):
                matched = sum(bool(matched_key(doc["values"], c)) for c in self.channels)
                coverage = f"{matched}/{len(self.channels)}" if self.channels else "—"
                for j, txt in enumerate((doc["name"], str(len(doc["values"])), coverage)):
                    item = QTableWidgetItem(txt)
                    item.setToolTip(doc["source"])
                    self.options.setItem(i, j, item)
            if self.aqueous:
                for j, text in enumerate((tr("Раствор · только просмотр"), str(len(self.aqueous)), "—")):
                    self.options.setItem(len(docs), j, QTableWidgetItem(text))
            active = 0 if docs or self.aqueous else -1
            if self.saved.get(self._selected_key) and self.saved[self._selected_key][0] in docs:
                active = docs.index(self.saved[self._selected_key][0])
            self.options.setCurrentCell(active, 0)
        self.preview(active)

    def preview(self, i, *_):
        doc = self.docs[i] if 0 <= i < len(self.docs) else None
        self.grid.setRowCount(0)
        volume = bool(self.aqueous and i == len(self.docs))
        self.grid.horizontalHeaderItem(1).setText(tr("Содержание, мкг/л" if volume else "Содержание, ppm"))
        self.source.setText(doc["source"] if doc else "")
        if volume:
            self.source.setText(tr("Для пересчёта мкг/л в ppm нужна плотность. Значения не пересчитаны."))
            self.grid.setRowCount(len(self.aqueous))
            for n, line in enumerate(self.aqueous):
                qualifier = line["qualifier"]
                val = "(" + line["value"] + ")" if qualifier == "()" else qualifier + line["value"]
                for j, text in enumerate((line["item"], val, " ".join((line["uncertainty"], line["uncertainty_type"])).strip()
                                          or "—", tr("Только просмотр"))):
                    item = QTableWidgetItem(text)
                    item.setToolTip(line["georem_id"] + " · " + line["comment"])
                    self.grid.setItem(n, j, item)
        if doc:
            self.grid.setRowCount(len(doc["values"]))
            for n, (key, amount) in enumerate(doc["values"].items()):
                info = value_info(doc, key)
                error = doc["uncertainty"].get(key)
                unit = info["unit"]
                value = shown(error, 7) if isinstance(error, (int, float)) else str(error or "—")
                if error is not None:
                    if unit and not value.endswith(unit):
                        value += " " + unit
                    if info["uncertainty_type"]:
                        value += " · " + info["uncertainty_type"]
                for j, text in enumerate((isotope(key), shown(amount, 9), value, info["status"])):
                    item = QTableWidgetItem(text)
                    item.setToolTip(info["source"])
                    self.grid.setItem(n, j, item)
        self.buttons()

    def buttons(self):
        if self.job:
            return
        has_doc = 0 <= self.options.currentRow() < len(self.docs)
        volume = bool(self.aqueous and self.options.currentRow() == len(self.docs))
        key = self._selected_key
        if has_doc:
            doc = self.docs[self.options.currentRow()]
            saved = doc in self.saved.get(key, ())
            title = ("Применить" if self.choose else "Открыть в библиотеке") if saved else (
                "Сохранить и применить" if self.choose else "Сохранить в библиотеку")
        elif volume:
            title = "Только просмотр"
        elif self.mode == "published":
            title = "Скачать составы"
        else:
            title = "Скачать и применить" if self.choose else "Скачать в библиотеку"
        self.apply.setText(tr(title))
        self.apply.setEnabled(bool(key) and not volume)
        self.refresh_one.setEnabled(bool(key))
        self.refresh_one.setVisible(bool(key) and (has_doc or key in self.cached))
        self.bulk.setEnabled(self.mode == "preferred" and any(k not in self.saved and k not in self.cached
                                                            for k in self.names))

    def fetch(self, assign):
        key = self._selected_key
        if key:
            names = {key: self.names[key]}
            self.start("Загрузка данных GeoReM…", _download, (self.mode, names),
                       lambda result: self.received(names, result, assign))

    def received(self, names, result, assign):
        docs, warnings, aqueous = result
        self.cache.save_previews(self.mode, names, docs, warnings, aqueous)
        if not docs and not aqueous:
            self.status.setText("  ".join(map(tr, warnings)) or tr("Нет пригодных массовых долей элементов."))
            return
        self.cached.add(self._selected_key)
        active = self.materials.currentIndex().row()
        if active >= 0:
            self.material_model.invalidate(active, active, 1, 1, [Qt.DisplayRole])
            self.select(active)
        if assign and len(docs) == 1:
            self.save(docs[0])

    def confirm(self):
        if self.job or not self._selected_key:
            return
        index = self.options.currentRow()
        if 0 <= index < len(self.docs):
            self.save(self.docs[index])
        elif not self.aqueous:
            self.fetch(self.mode == "preferred")

    def save(self, doc):
        try:
            existing = self.saved.get(self._selected_key, ())
            if doc not in existing:
                self.updated = self.lib.add_imports([doc])[0].uid
            self.chosen = doc
            self.accept()
        except (ValueError, OSError) as exc:
            self.status.setText(tr(str(exc)))

    def bulk_download(self):
        try:
            local = [doc for k in self.names if k in self.cached and k not in self.saved
                     for doc in self.cache.preview(self.mode, k)[0]]
        except (ValueError, KeyError, TypeError, OSError) as exc:
            self.status.setText(tr(str(exc)))
            return
        names = {k: v for k, v in self.names.items() if k not in self.cached and k not in self.saved}
        if names:
            self.start("Загрузка рекомендованных составов GeoReM…", _download, (self.mode, names),
                       lambda result: self.received_all(names, local, result))
        else:
            try:
                self.received_all(names, local, ([], [], {}))
            except (ValueError, OSError) as exc:
                self.status.setText(tr(str(exc)))

    def received_all(self, names, local, result):
        records, warnings, aqueous = result
        self.cache.save_previews(self.mode, names, records, warnings, aqueous)
        docs = local + records
        self.cached.update(aqueous)
        if docs:
            saved = self.lib.add_imports(docs)
            self.updated = saved[0].uid
            self.entries = [*saved, *self.entries]
            self.saved = saved_records(self.mode, self.entries)
            self.cached.update(record_key(self.mode, doc) for doc in docs)
        self.filter(refresh=True)
        summary = tr("Добавлено в библиотеку") + f" · {len(docs)}"
        missing = [v for k, v in names.items() if k not in self.saved]
        if missing:
            summary += "   ·   " + tr("Без массовых долей") + " · " + ", ".join(missing)
        self.status.setText(summary)
        self.status.setToolTip("\n".join(map(tr, warnings)))
