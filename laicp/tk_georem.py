"""Tk browser for the shared GeoReM cache. Only explicit commands make requests."""
from queue import Empty
import tkinter as tk
from tkinter import ttk

from . import georem_cache, georem_online
from .georem_cache import GeoCache, saved_records
from .notation import isotope
from .standards import value_info
from .tk_calibration import _Dialog, _bar, _button, _panes, _select, _table


class GeoDialog(_Dialog):
    def __init__(self, owner):
        super().__init__(owner.d, "GeoReM", owner, width=1060, height=670)
        self.owner = owner
        self.cache = GeoCache(owner.store.georem_dir)
        self.store = owner.store.georem_library()
        self.pending = self.job = None
        self.key = ""
        self.docs, self.aqueous = [], []
        self.names, self.keys = {}, []
        self.channels = {channel for tr in self.d.session.raw.get("traces", []) for channel in tr["channels"]}
        t = self.t
        bar = _bar(self.wrapper)
        self.kind = ttk.Combobox(bar, state="readonly", width=18, values=("Preferred Values", "Published Values"))
        self.kind.current(0)
        self.kind.pack(side="left")
        self.kind.bind("<<ComboboxSelected>>", self.load)
        self.date = ttk.Label(bar)
        self.date.pack(side="left", padx=8)
        self.refresh = _button(bar, t("Обновить список", "Refresh catalog"), self.catalog)
        self.bulk = _button(bar, t("Все Preferred в библиотеку", "Import all Preferred"), self.download_all)
        left, right = _panes(self.wrapper, 2, 3)
        bar = _bar(left)
        self.query = tk.StringVar(self)
        self.search = ttk.Entry(bar, textvariable=self.query)
        self.search.pack(side="left", expand=True, fill="x")
        self.local = tk.BooleanVar(self)
        self.offline = ttk.Checkbutton(bar, text=t("На диске", "Local"), variable=self.local, command=self.filter)
        self.offline.pack(side="left", padx=4)
        self.count = ttk.Label(bar)
        self.count.pack(side="right")
        self.materials = _table(left, [(t("Материал", "Material"), 210), (t("Статус", "Status"), 100)])
        self.options = _table(right, [(t("Состав", "Composition"), 270), (t("Элементы", "Elements"), 78),
                                      (t("Каналы", "Channels"), 70)])
        self.source = ttk.Label(right, wraplength=480, justify="left")
        self.source.pack(fill="x", pady=6)
        self.grid_values = _table(right, [(t("Элемент", "Element"), 75), ("ppm", 85),
                                         (t("Неопределённость", "Uncertainty"), 130),
                                         (t("Статус", "Status"), 105)])
        self.status = ttk.Label(self.footer, wraplength=760, justify="left")
        self.status.pack(fill="x", pady=4)
        _button(self.footer, t("Закрыть", "Close"), self.destroy, "right")
        self.fetch = _button(self.footer, t("Скачать составы", "Download values"), self.download)
        self.save = _button(self.footer, t("Сохранить в библиотеку", "Save to library"), self.confirm_card)
        self.materials.bind("<<TreeviewSelect>>", self.select)
        self.options.bind("<<TreeviewSelect>>", self.preview)
        self.query.trace_add("write", self.filter)
        self.load()

    @property
    def mode(self):
        return "published" if self.kind.current() else "preferred"

    def destroy(self):
        if self.pending is not None:
            self.after_cancel(self.pending)
            self.pending = None
        super().destroy()

    def message(self, text):
        from .english_georem import EN
        return " · ".join(self.t(part, EN.get(part, part)) for part in str(text).split(" · "))

    def load(self, *_):
        self.saved = saved_records(self.mode, self.owner.entries)
        self.names, self.cached, date = {}, set(), ""
        self.local.set(False)
        self.key = ""
        try:
            self.names, date = self.cache.catalog(self.mode)
            self.cached = self.cache.available(self.mode)
        except (ValueError, OSError) as exc:
            self.error(exc)
        self.date.configure(text=date)
        self.names, self.rows = georem_cache.catalog_rows(self.names, self.saved)
        self.query.set("")

    def filter(self, *_):
        if self.job:
            return
        rows, active = georem_cache.matches(self.rows, self.query.get(), self.local.get(),
                                             self.cached, self.saved, self.key)
        self.materials.delete(*self.materials.get_children())
        self.keys = []
        for key, label, _ in rows:
            state = (self.t("В библиотеке", "Saved") if key in self.saved else
                     self.t("Скачан", "Cached") if key in self.cached else self.t("Онлайн", "Online"))
            self.materials.insert("", "end", iid=str(len(self.keys)), values=(label, state))
            self.keys.append(key)
        self.count.configure(text=f"{len(self.keys)} / {len(self.names)}")
        if active >= 0:
            _select(self.materials, [active])
        self.select(force=True)

    def select(self, *_, force=False):
        if self.job:
            return
        ids = self.materials.selection()
        key = self.keys[int(ids[0])] if ids else ""
        if key == self.key and not force:
            return
        self.key = key
        self.docs, warnings, self.aqueous = self.cache.selection(self.mode, key, self.cached, self.saved)
        self.options.delete(*self.options.get_children())
        for i, doc in enumerate(self.docs):
            covered = georem_cache.coverage(doc, self.channels)
            self.options.insert("", "end", iid=str(i), values=(doc["name"], len(doc["values"]), covered))
        if self.aqueous:
            self.options.insert("", "end", iid=str(len(self.docs)),
                                values=(self.t("Раствор · только просмотр", "Solution · preview only"),
                                        len(self.aqueous), "—"))
        _select(self.options, [0])
        hint = self.t("Выберите материал и скачайте составы.", "Select a material and download values.")
        if not self.names:
            hint = self.t("Нажмите «Обновить список», чтобы получить каталог с georem.earth.",
                          "Click Refresh catalog to load materials from georem.earth.")
        notes = "  ·  ".join(map(self.message, warnings[:2]))
        if len(warnings) > 2:
            notes += f"  (+{len(warnings)-2})"
        self.status.configure(text=notes or ("" if self.docs or self.aqueous else hint))
        self.preview()

    def preview(self, *_):
        ids = self.options.selection()
        i = int(ids[0]) if ids else -1
        self.doc = self.docs[i] if 0 <= i < len(self.docs) else None
        self.grid_values.delete(*self.grid_values.get_children())
        self.grid_values.heading("1", text="ppm")
        self.source.configure(text="")
        if self.doc:
            self.source.configure(text=self.doc["source"])
            for key, number in self.doc["values"].items():
                info = value_info(self.doc, key)
                err = self.doc["uncertainty"].get(key)
                note = "—" if err is None else " ".join((str(err), info["unit"], info["uncertainty_type"])).strip()
                self.grid_values.insert("", "end", values=(isotope(key), f"{number:.10g}", note, info["status"]))
        elif self.aqueous and i == len(self.docs):
            self.grid_values.heading("1", text="µg/L")
            self.source.configure(text=self.t("Для пересчёта мкг/л в ppm нужна плотность. Только просмотр.",
                                              "Density is needed to convert µg/L to ppm. Preview only."))
            for row in self.aqueous:
                flag = row["qualifier"]
                val = f"({row['value']})" if flag == "()" else flag + row["value"]
                error = " ".join((row["uncertainty"], row["uncertainty_type"])).strip()
                self.grid_values.insert("", "end", values=(row["item"], val, error, row["georem_id"]))
        self.controls()

    def controls(self):
        busy = bool(self.job)
        for w in (self.refresh, self.offline, self.search, self.kind, self.materials, self.options):
            w.state(["disabled"] if busy else ["!disabled"])
        self.fetch.configure(state="normal" if self.key and not busy else "disabled")
        self.save.configure(state="normal" if self.doc and not busy else "disabled")
        self.bulk.configure(state="normal" if self.mode == "preferred" and self.names and not busy else "disabled")

    def catalog(self):
        self.start(None)

    def download(self):
        if self.key:
            self.start({self.key: self.names[self.key]})

    def download_all(self):
        if self.mode != "preferred" or self.job or not self.confirm(self.t(
                "Добавить все доступные рекомендованные составы в библиотеку?",
                "Add all available preferred compositions to the library?")):
            return
        names = {k: v for k, v in self.names.items() if k not in self.saved and k not in self.cached}
        if names:
            self.start(names, bulk=True)
        else:
            self.save_all()

    def start(self, names, bulk=False):
        if self.job:
            return
        self.job = (georem_online.start(self.mode, names), names, bulk)
        self.status.configure(text=self.t("Загрузка GeoReM…", "Loading GeoReM…"))
        self.controls()
        self.pending = self.after(60, self.poll)

    def poll(self):
        self.pending = None
        queue, names, bulk = self.job
        try:
            result, error = queue.get_nowait()
        except Empty:
            self.pending = self.after(60, self.poll)
            return
        self.job = None
        self.controls()
        if error:
            self.status.configure(text=self.message(error))
            return
        try:
            if names is None:
                self.cache.save_catalog(self.mode, result)
                self.load()
                return
            docs, warnings, aqueous = result
            self.cache.save_previews(self.mode, names, docs, warnings, aqueous)
            self.cached = self.cache.available(self.mode)
            self.filter()
            if bulk:
                self.save_all()
            elif not docs and not aqueous:
                self.status.configure(text=" ".join(map(self.message, warnings[:2])) or self.t("Нет данных.", "No data."))
        except (ValueError, OSError) as exc:
            self.status.configure(text=str(exc))

    def save_all(self):
        try:
            records = self.cache.pending_records(self.mode, self.names, self.cached, self.saved)
            if records:
                self.owner.reload(self.store.add_imports(records)[0])
                self.saved = saved_records(self.mode, self.owner.entries)
                self.filter()
            self.status.configure(text=self.t("Добавлено в библиотеку", "Added to library") + f" · {len(records)}")
        except (ValueError, OSError, KeyError, TypeError) as exc:
            self.status.configure(text=str(exc))

    def confirm_card(self):
        if self.job or not self.doc:
            return
        try:
            self.owner.reload(self.store.add_imports([self.doc])[0])
        except (ValueError, OSError) as exc:
            self.status.configure(text=str(exc))
            return
        self.destroy()
