"""Calibration and material cards in Tk, backed by the same Session and standards as Qt."""
from copy import deepcopy
from decimal import Decimal, DecimalException
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import calibration as rules, folders, standards, units, standards_workflow
from .notation import isotope
from .standard_import import normalize_key
from .standard_library import (CATALOGUES, Entry, StandardLibrary, catalogue_item, catalogue_query,
                               match, preview_rows, read_file)


def _ppm(text, unit):
    try:
        value = Decimal(text.strip().replace(",", "."))
        if value.is_finite():
            result = float(value / Decimal(str(units.FACTORS[unit])))
            if 0 < result <= 1e6:
                return result
    except (DecimalException, OverflowError):
        pass
    raise ValueError("Введите положительное содержание не выше 100 %. / Enter a positive concentration up to 100%.")


def _show(value, unit):
    if value is None:
        return ""
    return f"{units.convert(value, unit):.12g}"


def _card_values(text, original=None):
    """Allow two columns pasted from a spreadsheet. Keep unedited original precision."""
    result = {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        pair = line.split()
        key = normalize_key(pair[0])
        if len(pair) != 2 or not key or key in result:
            raise ValueError(f"{number} · {line[:64]} — укажите уникальный элемент и содержание в ppm.")
        old = (original or {}).get("values", {}).get(key)
        result[key] = old if pair[1] == _show(old, "ppm") else _ppm(pair[1], "ppm")
    return result


class _Draft:
    """One edit, including removal of stale bindings. No mutation before confirmation."""
    def __init__(self, desktop, prefill=False):
        self.d = desktop
        self.t = desktop.text
        self.session = desktop.session
        self.a = self.session.analysis
        self.settings = desktop.contract.calibration_editor_state(self.a)
        self.items = self.settings["items"]
        cal = self.settings["cal"]
        self.refs = rules.references(cal)
        self.names = rules.materials(cal)
        self.library = dict(cal.get("library", {}))
        self.internals = rules.internals(cal)
        self.channels = list(dict.fromkeys(c for tr in self.session.raw["traces"] for c in tr["channels"]))
        self.comparison_only = cal.get("comparison_only", False)
        self.mode = cal.get("reference_mode")
        self.comparisons = {j for j in self.refs if self.items[j].get("comparison")}
        if prefill:
            self.refs, self.names, self.library, self.comparisons = standards_workflow.draft(self.a)
            if self.mode is None and self.refs and not self.a.references:
                self.mode = "kind"
        self.initial_refs = set(self.refs)
        self.amounts = {}
        for j, item in enumerate(self.items):
            values = dict(item.get("internal_values", {}))
            if cal["internal"] and item["internal_ppm"] is not None:
                values[cal["internal"]] = item["internal_ppm"]
            self.amounts[j] = values

    def samples(self):
        return [i for i, item in enumerate(self.items)
                if i not in self.refs and item.get("role", "sample") == "sample" and not item.get("unmarked")]

    def eligible(self, j):
        item = self.items[j]
        return (item.get("unmarked") or item.get("included", True)) and item.get("role") != "blank"

    def assign(self, indices, record, confirm):
        doc = standards.validate_record(record)
        name = doc["name"]
        selected = set(indices)
        group = sorted(selected | {i for i, title in self.names.items() if title.casefold() == name.casefold()})
        if not selected or not all(self.eligible(j) for j in group):
            raise ValueError(self.t("Выберите размеченные спектры без холостых проб.",
                                    "Select marked spectra excluding blanks."))
        channels = {i: self.a.trace(i)["channels"] for i in group}
        known = match(doc, dict.fromkeys(c for keys in channels.values() for c in keys))
        missing = [self.items[j]["name"] for j in group if not channels[j].keys() & known.keys()]
        if missing:
            raise ValueError(self.t("Нет совпадения каналов · ", "No matching channels · ") + ", ".join(missing))
        if (len(group) > len(selected) or any(self.refs.get(j) and self.refs[j] != known for j in group)):
            if not confirm(self.t(
                    f"Заменить состав для «{name}» на всех выбранных спектрах и повторах ({len(group)})?",
                    f"Replace the composition for {name} on all selected spectra and repeats ({len(group)})?")):
                return False
        if self.mode is None and selected.difference(self.refs):
            self.mode = "kind"
        for j in group:
            self.refs[j], self.names[j] = dict(known), name
        self.library[name] = doc
        return True

    def amount(self, indices, channel, value):
        if channel not in self.internals:
            raise ValueError(self.t("Выберите внутренний стандарт.", "Select an internal standard."))
        selected = set(indices).intersection(self.samples())
        valid = [j for j in selected if channel in self.a.trace(j)["channels"]]
        if not valid:
            raise ValueError(self.t("Выберите пробы с этим каналом.", "Select samples with this channel."))
        for j in valid:
            if value is None:
                self.amounts[j].pop(channel, None)
            else:
                self.amounts[j][channel] = value
        return len(valid)

    def bind(self, indices, field, mode, selection=()):
        if mode == "keep":
            return
        if mode == "manual" and not selection:
            raise ValueError(self.t("Отметьте стандарты или выберите «Нет».", "Select standards or choose None."))
        for j in indices:
            if mode == "auto":
                self.items[j].pop(field, None)
            elif mode == "pin":
                self.items[j][field] = rules.assigned(self.a, j)
            else:
                self.items[j][field] = list(selection) if mode == "manual" else []

    def result(self):
        options = deepcopy(self.settings)
        def ref(j):
            return dict(ppm=self.refs[j], **({"material": self.names[j]} if self.names.get(j) else {}))
        first = next(iter(self.refs), None)
        primary = self.internals[0] if self.internals else ""
        cal = dict(standard=first, internal=primary, **(ref(first) if first is not None else {"ppm": {}}))
        if self.comparison_only:
            cal["comparison_only"] = True
        if self.mode is not None:
            cal["reference_mode"] = self.mode
        if len(self.refs) > 1:
            cal["references"] = [dict(index=j, **ref(j)) for j in self.refs if j != first]
        if len(self.internals) > 1:
            cal["internals"] = self.internals[1:]
        if self.library:
            cal["library"] = dict(self.library)
            rules.prune_library(cal)
        options["cal"] = cal
        standards_workflow.finalize(options, self.initial_refs, self.comparisons)
        lost = set()
        for j, item in enumerate(options["items"]):
            values = {k: v for k, v in self.amounts[j].items() if k in self.internals}
            if j in self.refs or item.get("role", "sample") != "sample":
                values = {}
            item["internal_ppm"] = values.pop(primary, None)
            item.pop("internal_values", None)
            if values:
                item["internal_values"] = values
            for field, keep in (("reference_ids", self.refs), ("internal_ids", self.internals)):
                if field in item and any(k not in keep for k in item[field]):
                    item[field] = [k for k in item[field] if k in keep]
                    lost.add(j)
            if rules.prune_elements(item):
                lost.add(j)
        return options, lost

    def commit(self, confirm, *, links_only=False):
        if self.session is not self.d.session or self.a is not self.session.analysis:
            raise ValueError(self.t("Проект изменился. Откройте настройки заново.",
                                    "The project changed. Reopen this dialog."))
        if links_only:
            options = deepcopy(self.settings)
            lost = {j for j, item in enumerate(options["items"]) if rules.prune_elements(item)}
        else:
            options, lost = self.result()
        if lost and not confirm(self.t(
                f"Изменятся ручные или поэлементные привязки в {len(lost)} измерениях. Продолжить?",
                f"Manual or per-element links will change for {len(lost)} measurements. Continue?")):
            return False
        if self.d.contract.commit_calibration(self.a, options, bindings_only=links_only):
            self.d.refresh()
        return True


def _bar(parent):
    box = ttk.Frame(parent)
    box.pack(fill="x", pady=5)
    return box


def _button(parent, title, action, side="left"):
    w = ttk.Button(parent, text=title, command=action)
    w.pack(side=side, padx=3)
    return w


def _table(parent, columns, multi=False):
    box = ttk.Frame(parent)
    box.pack(fill="both", expand=True)
    view = ttk.Treeview(box, show="headings", selectmode="extended" if multi else "browse", height=7)
    view.grid(row=0, column=0, sticky="nsew")
    box.rowconfigure(0, weight=1)
    box.columnconfigure(0, weight=1)
    for axis, pos in (("x", (1, 0)), ("y", (0, 1))):
        bar = ttk.Scrollbar(box, orient="horizontal" if axis == "x" else "vertical",
                            command=getattr(view, axis+"view"))
        view.configure(**{axis+"scrollcommand": bar.set})
        bar.grid(row=pos[0], column=pos[1], sticky="ew" if axis == "x" else "ns")
    _columns(view, columns)
    return view


def _columns(view, columns):
    view.configure(columns=[str(i) for i in range(len(columns))])
    for n, (heading, width) in enumerate(columns):
        view.heading(str(n), text=heading, anchor="w")
        view.column(str(n), width=width, minwidth=40, stretch=width >= 85, anchor="w")


def _panes(parent, left=1, right=1):
    pane = ttk.Panedwindow(parent, orient="horizontal")
    pane.pack(fill="both", expand=True, pady=4)
    a, b = ttk.Frame(pane, padding=6), ttk.Frame(pane, padding=6)
    pane.add(a, weight=left)
    pane.add(b, weight=right)
    return a, b


def _select(tree, keys):
    wanted = [str(k) for k in keys if tree.exists(str(k))]
    if wanted:
        tree.selection_set(wanted)
        tree.see(wanted[0])


class _Dialog(tk.Toplevel):
    def __init__(self, desktop, title, parent=None, width=990, height=610):
        owner = parent or desktop.root
        super().__init__(owner)
        self.d, self.t = desktop, desktop.text
        self.title(title)
        self.transient(owner)
        self.geometry(f"{min(width, self.winfo_screenwidth()-40)}x{min(height,self.winfo_screenheight()-90)}")
        self.minsize(min(680, width), 390)
        self.bind("<Escape>", lambda _: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.wrapper = ttk.Frame(self, padding=12)
        self.wrapper.pack(fill="both", expand=True)
        self.footer = ttk.Frame(self.wrapper)
        self.footer.pack(fill="x", side="bottom", pady=(8, 0))
        self.previous = self.grab_current()
        self.grab_set()

    def destroy(self):
        prev = getattr(self, "previous", None)
        super().destroy()
        if prev and prev.winfo_exists():
            prev.grab_set()

    def error(self, exc):
        messagebox.showerror(self.title(), str(exc), parent=self)

    def confirm(self, text):
        return messagebox.askyesno(self.title(), text, parent=self, default="no")


class _Library(_Dialog):
    def __init__(self, d, store, entries, parent=None, use=None, channels=(), initial=None):
        t = d.text
        super().__init__(d, t("Библиотека эталонов", "Reference materials"), parent, width=1030)
        self.store, self.entries, self.use = store, entries, use
        self.channels = list(dict.fromkeys(channels))
        self.snapshot = initial
        self.active = None
        self.build_index()
        left, right = _panes(self.wrapper, 2, 3)
        bar = _bar(left)
        self.search = tk.StringVar(self)
        self.load_button = ttk.Menubutton(bar, text=t("Загрузить", "Load"))
        sources = tk.Menu(self.load_button, tearoff=False)
        self.load_button.configure(menu=sources)
        self.load_button.pack(side="right", padx=(6, 0))
        sources.add_command(label=t("Из файла…", "From file…"), command=self.import_cards)
        sources.add_command(label="GeoReM…", command=self.georem)
        self.exact = tk.BooleanVar(self, False)
        self.exact_box = ttk.Checkbutton(left, variable=self.exact, command=self.filter,
                                        text=t("Только изотоп", "Exact isotope"))
        ttk.Label(bar, text=t("Поиск", "Search")).pack(side="left", padx=(0, 4))
        entry = ttk.Entry(bar, textvariable=self.search)
        entry.pack(side="left", fill="x", expand=True)
        self.filters = filters = _bar(left)
        self.kinds = {"": t("Все источники", "All sources"), "user": t("Мои эталоны", "My materials"),
                      "nist": "NIST", "geo": "GeoReM", **CATALOGUES, "iolite": "Iolite",
                      "imported": t("Импортированные", "Imported")}
        self.kinds["chromite"] = t("Хромиты", "Chromites")
        self.coverages = {"": t("Любое покрытие", "Any coverage"), "all": t("Все каналы серии", "All channels"),
                          "any": t("Есть совпадения", "Any matches"), "partial": t("Часть каналов", "Some channels"),
                          "none": t("Нет совпадений", "No matches")}
        self.kind = ttk.Combobox(filters, values=list(self.kinds.values()), state="readonly", width=14)
        self.coverage = ttk.Combobox(filters, values=list(self.coverages.values()), state="readonly", width=14)
        for box in (self.kind, self.coverage):
            box.current(0)
            if box == self.kind or self.channels:
                box.pack(side="left", expand=True, fill="x", padx=(0, 3))
            box.bind("<<ComboboxSelected>>", self.filter)
        last = t("Каналы", "Channels") if self.channels else t("Элементы", "Elements")
        self.cards = _table(left, [(t("Материал", "Material"), 146), (t("Источник", "Source"), 114), (last, 76)])
        top = _bar(right)
        self.measured = tk.BooleanVar(self, bool(self.channels))
        if self.channels:
            ttk.Checkbutton(top, text=t("Только каналы серии", "Measured channels only"),
                            variable=self.measured, command=self.show_card).pack(side="right")
        self.name = ttk.Label(top, text="", wraplength=265)
        self.name.pack(side="left", fill="x", expand=True)
        self.source = ttk.Label(right, text="", wraplength=450, justify="left")
        self.source.pack(fill="x", pady=(2, 8))
        self.values = _table(right, [(t("Канал", "Channel"), 74), (t("В эталоне", "Card key"), 90),
                                     ("ppm", 91), (t("Неопр.", "Uncert."), 94), (t("Статус", "Status"), 100)])
        self.info = ttk.Label(self.footer)
        self.info.pack(side="left")
        if use:
            self.apply_material = _button(self.footer, t("Назначить", "Assign"), self.accept, "right")
        _button(self.footer, t("Закрыть", "Close"), self.destroy, "right")
        manage = ttk.Menubutton(self.footer, text=t("Управление", "Manage"))
        menu = tk.Menu(manage, tearoff=False)
        manage.configure(menu=menu)
        manage.pack(side="right", padx=4)
        menu.add_command(label=t("Новый эталон", "New material"), command=lambda: _Editor(self, None))
        menu.add_command(label=t("Редактировать копию…", "Edit a copy…"), command=self.edit)
        self.cards.bind("<<TreeviewSelect>>", self.show_card)
        self.cards.bind("<Double-1>", lambda e: (self.accept() if self.use else self.edit())
                        if self.cards.identify_row(e.y) else None)
        self.search.trace_add("write", self.filter)
        self.filter()
        entry.focus_set()

    def build_index(self):
        uid = standards.reference_id(self.snapshot) if self.snapshot else None
        if uid and not any(e.uid == uid for e in self.entries):
            self.entries.insert(0, Entry("snapshot", self.snapshot))
        self.index = [catalogue_item(entry, self.channels) for entry in self.entries]

    def filter(self, *_):
        selected = self.active or self.snapshot
        self.cards.delete(*self.cards.get_children())
        mass, accepts = catalogue_query(self.search.get(), list(self.kinds)[self.kind.current()],
                                         list(self.coverages)[self.coverage.current()], len(self.channels), self.exact.get())
        if mass:
            self.exact_box.pack(anchor="w", before=self.filters)
        else:
            self.exact_box.pack_forget()
        focus = None
        for n, entry in enumerate(self.entries):
            doc = entry.record
            origin, _, item = self.index[n]
            if not accepts(item):
                continue
            if doc == selected:
                focus = str(n)
            origin = origin.replace("проект", self.t("проект", "project")).replace(
                "Импорт", self.t("Импорт", "Import")).replace("Хромиты", self.t("Хромиты", "Chromites"))
            count = f"{item[-1]}/{len(self.channels)}" if self.channels else len(item[3])
            self.cards.insert("", "end", iid=str(n), values=(doc["name"], origin, count))
        keys = self.cards.get_children()
        self.info.configure(text=f"{len(keys)} / {len(self.entries)}")
        _select(self.cards, [focus] if focus is not None else keys[:1])
        self.show_card()

    def show_card(self, *_):
        selected = self.cards.selection()
        i = int(selected[0]) if selected else None
        doc = self.active = self.entries[i].record if i is not None else None
        self.values.delete(*self.values.get_children())
        self.name.configure(text=doc["name"] if doc else self.t("Нет совпадений", "No matches"))
        details = [doc[k] for k in ("matrix", "source", "origin") if doc[k]] if doc else []
        caption = "  ·  ".join(" ".join(s.split()) for s in details[:2])
        self.source.configure(text=caption if len(caption) <= 120 else caption[:119] + "…")
        self.values.configure(displaycolumns="#all" if self.measured.get() else ("1", "2", "3", "4"))
        if self.use:
            valid = doc and (not self.channels or self.index[i][-1][-1] > 0)
            self.apply_material.configure(state="normal" if valid else "disabled")
        if doc:
            channels = self.channels if self.measured.get() else []
            for row, _ in preview_rows(doc, channels):
                self.values.insert("", "end", values=row)

    def accept(self):
        self.show_card()
        if self.active and self.use and not self.apply_material.instate(["disabled"]):
            try:
                if self.use(self.active):
                    self.destroy()
            except (ValueError, OSError) as exc:
                self.error(exc)

    def edit(self):
        self.show_card()
        if self.active:
            _Editor(self, self.active)

    def reload(self, saved):
        self.entries = self.store.entries(self.d.session.raw)
        self.build_index()
        self.kind.current(0)
        self.coverage.current(0)
        self.search.set("")
        _select(self.cards, [i for i, entry in enumerate(self.entries) if entry.uid == saved.uid])
        self.show_card()

    def georem(self):
        from .tk_georem import GeoDialog
        return GeoDialog(self)

    def import_cards(self):
        paths = filedialog.askopenfilenames(parent=self, initialdir=str(folders.last("standards")), filetypes=[
            (self.t("Карточки эталонов", "Standard cards"), "*.xlsx *.csv *.tsv *.txt *.json *.zip *.rar")])
        if not paths:
            return
        folders.remember("standards", paths[0])
        try:
            records = [doc for path in paths for doc in read_file(path)]
            if not records:
                raise ValueError(self.t("В файле нет эталонов.", "No materials found in the file."))
            summary = "\n".join(f"{r['name']}  ·  {len(r['values'])}" for r in records[:8])
            if len(records) > 8:
                summary += f"\n… +{len(records)-8}"
            excluded = sum(r.get("excluded", 0) for r in records)
            if excluded:
                summary += "\n\n" + self.t("Исключено строк", "Excluded rows") + f" · {excluded}"
            if self.confirm(self.t("Добавить в библиотеку?", "Add to library?") + "\n\n" + summary):
                self.reload(self.store.add_imports(records)[0])
        except (OSError, ValueError, ImportError) as exc:
            self.error(exc)


class _Editor(_Dialog):
    def __init__(self, owner, original):
        t = owner.t
        super().__init__(owner.d, t("Свой эталон", "User standard"), owner, 570, 520)
        self.original = original
        doc = original or {}
        self.name = tk.StringVar(self, doc.get("name", ""))
        self.notes = tk.StringVar(self, doc.get("notes", ""))
        for title, field in ((t("Название", "Name"), self.name), (t("Примечание", "Notes"), self.notes)):
            ttk.Label(self.wrapper, text=title).pack(anchor="w")
            ttk.Entry(self.wrapper, textvariable=field).pack(fill="x", pady=(3, 10))
        ttk.Label(self.wrapper, text=t("Элемент или изотоп и содержание, ppm. По одной паре в строке.",
                                       "Element or isotope and concentration in ppm. One pair per row.")).pack(anchor="w")
        self.grid_values = tk.Text(self.wrapper, wrap="none", height=9, undo=True)
        self.grid_values.pack(fill="both", expand=True, pady=7)
        for key, value in doc.get("values", {}).items():
            self.grid_values.insert("end", f"{key}\t{_show(value, 'ppm')}\n")
        _button(self.footer, t("Сохранить в библиотеку", "Save to library"), self.save, "right")
        _button(self.footer, t("Отмена", "Cancel"), self.destroy, "right")

    def save(self):
        try:
            values = _card_values(self.grid_values.get("1.0", "end"), self.original)
            edited = dict(values=values, notes=self.notes.get(), matrix=(self.original or {}).get("matrix", ""))
            saved = self.master.store.save_as(self.original, edited, self.name.get())
            self.master.reload(saved)
            self.destroy()
        except (ValueError, OSError) as exc:
            self.error(exc)


def library(desktop, *, parent=None, use=None, channels=(), initial=None):
    try:
        store = StandardLibrary()
        entries = store.entries(desktop.session.raw)
    except (ValueError, OSError) as exc:
        desktop.error(exc)
        return
    return _Library(desktop, store, entries, parent, use, channels, initial)



def _ids(tree):
    return [int(i) for i in tree.selection()]


class _Calibration(_Dialog):
    def __init__(self, desktop):
        t = desktop.text
        super().__init__(desktop, t("Стандарты", "Standards"), width=1080)
        self.draft = x = _Draft(desktop, prefill=True)
        self.mode = tk.BooleanVar(self, x.mode == "kind" or (x.mode is None and not x.refs))
        self.comparison_only = tk.BooleanVar(self, x.comparison_only)
        self.unit = desktop.unit.get() if hasattr(desktop, "unit") else "ppm"
        self.labels = [t(name, en) for name, en in zip(units.UNITS.values(), ("ppm", "ppb", "wt. %", "g/t"))]
        self.tabs = ttk.Notebook(self.wrapper)
        self.tabs.pack(expand=True, fill="both")
        external = ttk.Frame(self.tabs, padding=8)
        internal = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(external, text=t("Внешние стандарты", "External standards"))
        self.tabs.add(internal, text=t("Внутренние стандарты", "Internal standards"))
        comparison = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(comparison, text=t("Образцы сравнения", "Comparison samples"))
        self.pages = {}
        for is_comparison, page in ((True, comparison), (False, external)):
            self.pages[is_comparison] = self.reference_page(page, is_comparison)
        self.comparison_mode = False
        self.tabs.bind("<<NotebookTabChanged>>", self.show_page)
        self.note = ttk.Label(self.footer, wraplength=530)
        self.note.pack(side="left", fill="x", expand=True)
        _button(self.footer, t("Применить", "Apply"), self.apply, "right")
        _button(self.footer, t("Отмена", "Cancel"), self.destroy, "right")

        left, right = _panes(internal, 1, 4)
        self.channels = _table(left, [(t("ВС", "IS"), 45), (t("Канал", "Channel"), 95)])
        self.channels.bind("<Double-1>", lambda _: self.toggle())
        self.channels.bind("<space>", lambda _: self.toggle())
        _button(_bar(left), t("Добавить / убрать", "Add / remove"), self.toggle)
        self.samples = _table(right, [(t("Проба", "Sample"), 186)], True)
        self.samples.bind("<Double-1>", self.edit_cell)

        entry = _bar(right)
        ttk.Label(entry, text=t("Содержание", "Concentration")).pack(side="left")
        self.amount = ttk.Entry(entry, width=15)
        self.amount.pack(side="left", padx=6)
        self.amount.bind("<Return>", lambda _: self.set_amount())
        self.unit_box = ttk.Combobox(entry, state="readonly", values=self.labels, width=9)
        self.unit_box.current(list(units.UNITS).index(self.unit))
        self.unit_box.pack(side="left", padx=(0, 7))
        self.unit_box.bind("<<ComboboxSelected>>", self.change_unit)
        _button(entry, t("Выделенным", "Set selected"), self.set_amount)
        _button(entry, t("Всем пробам", "Set all"), lambda: self.set_amount(all_rows=True))
        _button(entry, t("Очистить", "Clear selected"), lambda: self.set_amount(clear=True))
        ttk.Label(right, text=t("Выберите канал и пробы. Двойной щелчок по ячейке меняет одну концентрацию.",
                               "Select a channel and samples. Double-click a cell to edit one concentration."),
                  wraplength=560).pack(anchor="w")
        self.fill_channels(x.internals[0] if x.internals else x.channels[0])
        self.fill_spectra([desktop.index] if desktop.index in x.refs else list(x.refs)[:1] or [desktop.index])
        self.fill_samples()
        self.summary()
        if desktop.index in x.comparisons:
            self.tabs.select(2)
            self.show_page()

    def reference_page(self, external, comparison):
        t = self.t
        bar = _bar(external)
        if comparison:
            _button(bar, t("Добавить спектры…", "Add spectra…"), self.add_spectra)
            _button(bar, t("Убрать выбранные", "Remove selected"), self.remove)
        assign = _button(bar, t("Из библиотеки…", "From library…"), self.choose)
        ttk.Checkbutton(bar, variable=self.mode, command=self.match_kind,
                        text=t("Подбирать по типу измерения", "Match measurement type")).pack(side="right")
        if comparison:
            options = _bar(external)
            _button(options, t("Рассчитать по эталонам…", "Calculate from standards…"), self.comparison_preview)
            ttk.Checkbutton(options, variable=self.comparison_only, text=t(
                "Автопривязка проб только к образцам сравнения", "Auto-assign comparison samples only")).pack(side="right")
            ttk.Label(external, text=t("Выберите готовый состав из библиотеки или укажите содержание ВС и рассчитайте недостающие значения.",
                                       "Choose a library material or enter the IS concentration and calculate missing values."),
                      wraplength=670).pack(anchor="w")
        left, right = _panes(external, 3, 2)
        self.spectra = _table(left, [("№", 49), (t("Измерение", "Measurement"), 160),
                                     (t("Тип", "Type"), 85), (t("Материал", "Material"), 157)], True)
        self.spectra.bind("<<TreeviewSelect>>", self.composition)
        self.spectra.bind("<Double-1>", lambda e: self.choose() if self.spectra.identify_row(e.y) else None)
        self.spectra.assign = assign
        self.composition_title = ttk.Label(right, text="", wraplength=355)
        self.composition_title.pack(fill="x", pady=(1, 5))
        self.known = _table(right, [(t("Канал", "Channel"), 88), ("ppm", 104)])
        self.known.bind("<Double-1>", self.edit_known)
        return self.spectra, self.known, self.composition_title

    def show_page(self, *_):
        pos = self.tabs.index("current")
        if pos == 1 or (pos == 2) == self.comparison_mode:
            return
        self.comparison_mode = pos == 2
        self.spectra, self.known, self.composition_title = self.pages[self.comparison_mode]
        self.fill_spectra(_ids(self.spectra) or [self.d.index])

    def add_spectra(self):
        x, t = self.draft, self.t
        dlg = _Dialog(self.d, t("Добавить спектры", "Add spectra"), self, 720, 480)
        view = _table(dlg.wrapper, [("№", 60), (t("Измерение", "Measurement"), 280),
                                    (t("Тип", "Type"), 115)], True)
        for j, item in enumerate(x.items):
            if j not in x.refs and x.eligible(j):
                view.insert("", "end", iid=str(j), values=(j+1, item["name"],
                    t("Точка", "Spot") if item["kind"] == "spot" else t("Профиль", "Profile")))
        dlg.spectra = view
        _select(view, [self.d.index])
        def add():
            ids = _ids(view)
            if not ids:
                return
            for j in ids:
                x.refs[j], x.names[j] = {}, ""
            if self.comparison_mode:
                x.comparisons.update(ids)
            if x.mode is None:
                self.mode.set(True)
                self.match_kind()
            dlg.destroy()
            self.fill_spectra(ids)
            self.fill_samples()
            self.summary()
        _button(dlg.footer, t("Отмена", "Cancel"), dlg.destroy)
        dlg.add_button = _button(dlg.footer, t("Добавить", "Add"), add, "right")
        return dlg

    def comparison_preview(self):
        from . import comparison_standard
        from .language import tr
        x, t = self.draft, self.t
        ids = _ids(self.spectra)
        try:
            settings, _ = x.result()
            report = comparison_standard.preview(x.a, settings, ids)
        except (ValueError, OSError) as exc:
            self.error(tr(str(exc)))
            return
        dlg = _Dialog(self.d, t("Расчёт состава по внешним эталонам", "Calculate from external standards"), self, 720, 535)
        top = _bar(dlg.wrapper)
        ttk.Label(top, text=t("Материал", "Material")).pack(side="left", padx=4)
        name = tk.StringVar(dlg, report["name"])
        ttk.Entry(top, textvariable=name).pack(side="left", fill="x", expand=True)
        ttk.Label(dlg.wrapper, text=" · ".join(f"№{i+1} {x.items[i]['name']}" for i in ids),
                  wraplength=610).pack(anchor="w")
        ttk.Label(dlg.wrapper, text=t("Медиана по выделенным повторам. Заданные значения сохранены. Состав фиксируется на момент расчёта.",
                                      "Median of selected repeats. Given values are kept. This is a fixed composition."),
                  wraplength=610).pack(anchor="w", pady=6)
        grid = _table(dlg.wrapper, [(t("Канал", "Channel"), 104), ("ppm", 112),
                                    (t("Повторы", "Repeats"), 92), (t("Внешние стандарты", "External standards"), 214)])
        for row in report["rows"]:
            refs = ", ".join(f"№{j+1}" for j in row["refs"])
            grid.insert("", "end", values=(isotope(row["channel"]), _show(row["ppm"], "ppm") or "—",
                        row["count"] or "—", t("Задано", "Given") if row["given"] else refs or t("Нет расчёта", "No result")))
        save = tk.BooleanVar(dlg, False)
        ttk.Checkbutton(dlg.footer, variable=save,
                        text=t("Сохранить в «Мои эталоны»", "Save to My materials")).pack(side="left")
        def accept():
            try:
                doc = comparison_standard.adopt(report, name.get(), x.names.values(), save.get())
            except (ValueError, OSError) as exc:
                dlg.error(tr(str(exc)))
                return
            for i in ids:
                x.names[i], x.refs[i] = doc["name"], dict(doc["values"])
            x.library[doc["name"]] = doc
            self.fill_spectra(ids)
            dlg.destroy()
        _button(dlg.footer, t("Применить состав", "Apply composition"), accept, "right")
        _button(dlg.footer, t("Отмена", "Cancel"), dlg.destroy, "right")
        return dlg

    def edit_known(self, event):
        x, t = self.draft, self.t
        key = self.known.identify_row(event.y)
        ids = [j for j in _ids(self.spectra) if key in x.a.trace(j)["channels"]]
        if not ids:
            return
        raw = simpledialog.askstring(isotope(key), t("Содержание, ppm. Пустое поле удаляет значение.",
                                                "Concentration, ppm. Leave blank to clear."),
                                     initialvalue=_show(x.refs[ids[0]].get(key), "ppm"), parent=self)
        if raw is None:
            return
        try:
            value = _ppm(raw, "ppm") if raw.strip() else None
        except ValueError as exc:
            return self.error(exc)
        names = {x.names[j] for j in ids if x.names[j]}
        repeats = [j for j in x.refs if j in ids or x.names[j] in names]
        if names and not self.confirm(t("Изменить состав материала для всех его повторов в проекте?",
                                        "Change the material for all its repeats in this project?")):
            return
        for j in repeats:
            if value is None:
                x.refs[j].pop(key, None)
            else:
                x.refs[j][key] = value
            x.library.pop(x.names[j], None)
        self.composition()

    def summary(self):
        x = self.draft
        self.note.configure(text=self.t(f"Эталонов {len(x.refs)}  ·  ВС {len(x.internals)}  ·  Проб {len(x.samples())}",
                                        f"References {len(x.refs)}  ·  IS {len(x.internals)}  ·  Samples {len(x.samples())}"))

    def fill_spectra(self, selected):
        x = self.draft
        self.spectra.delete(*self.spectra.get_children())
        for j, item in enumerate(x.items):
            if j in x.refs and (j in x.comparisons) == self.comparison_mode:
                kind = self.t("Точка", "Spot") if item["kind"] == "spot" else self.t("Профиль", "Profile")
                material = x.names[j] or (self.t("Состав проекта", "Project composition") if x.refs[j] else "—")
                self.spectra.insert("", "end", iid=str(j), values=(j+1, item["name"], kind, material))
        _select(self.spectra, selected)
        if not self.spectra.selection():
            _select(self.spectra, self.spectra.get_children()[:1])
        self.composition()

    def composition(self, *_):
        x, ids = self.draft, _ids(self.spectra)
        self.known.delete(*self.known.get_children())
        if not ids:
            self.spectra.assign.configure(state="disabled")
            hint = self.t("Выберите спектр", "Select a spectrum")
            if not self.spectra.get_children():
                hint = (self.t("Добавьте спектры образцов сравнения.", "Add comparison spectra.") if self.comparison_mode
                        else self.t("В дереве измерений выберите «Переместить в → Внешние стандарты».",
                                    "In the measurement tree choose Move to → External standards."))
            self.composition_title.configure(text=hint)
            return
        self.spectra.assign.configure(state="normal")
        keys = dict.fromkeys(c for j in ids for c in x.a.trace(j)["channels"])
        assigned = sum(bool(x.refs.get(j)) for j in ids)
        self.composition_title.configure(text=self.t(f"Назначено {assigned} из {len(ids)} · каналы спектров",
                                                     f"Assigned {assigned} of {len(ids)} · measured channels"))
        for c in keys:
            amounts = {x.refs.get(j, {}).get(c) for j in ids if c in x.a.trace(j)["channels"]}
            text = self.t("Разные", "Mixed") if len(amounts) > 1 else _show(next(iter(amounts)), "ppm") or "—"
            self.known.insert("", "end", iid=c, values=(isotope(c), text))

    def match_kind(self):
        self.draft.mode = "kind" if self.mode.get() else "all"

    def choose(self):
        indices = _ids(self.spectra)
        if not indices:
            self.error(self.t("Сначала выберите спектры.", "Select spectra first."))
            return
        def use(record):
            if not self.draft.assign(indices, record, self.confirm):
                return False
            self.mode.set(self.draft.mode == "kind")
            self.fill_spectra(indices)
            self.fill_samples()
            self.summary()
            return True
        initial = self.draft.library.get(self.draft.names[indices[0]])
        channels = [c for j in indices for c in self.draft.a.trace(j)["channels"]]
        return library(self.d, parent=self, use=use, channels=channels, initial=initial)

    def remove(self):
        indices = _ids(self.spectra)
        for j in indices:
            self.draft.refs.pop(j, None)
            self.draft.comparisons.discard(j)
            self.draft.names.pop(j, None)
        if not self.draft.comparisons:
            self.comparison_only.set(False)
        self.fill_spectra(indices)
        self.fill_samples()
        self.summary()

    def fill_channels(self, active):
        self.channels.delete(*self.channels.get_children())
        for c in self.draft.channels:
            position = self.draft.internals.index(c)+1 if c in self.draft.internals else ""
            self.channels.insert("", "end", iid=c, values=(position, isotope(c)))
        _select(self.channels, [active])

    def toggle(self):
        if not self.channels.selection():
            return
        channel = self.channels.selection()[0]
        if channel in self.draft.internals:
            self.draft.internals.remove(channel)
        else:
            self.draft.internals.append(channel)
        self.fill_channels(channel)
        self.fill_samples()
        self.summary()

    def fill_samples(self):
        x = self.draft
        previous = _ids(self.samples)
        self.samples.delete(*self.samples.get_children())
        unit = self.labels[list(units.UNITS).index(self.unit)]
        _columns(self.samples, [(self.t("Проба", "Sample"), 176)] +
                 [(isotope(c) + " · " + unit, 126) for c in x.internals])
        ids = x.samples()
        for j in ids:
            values = [_show(x.amounts[j].get(c), self.unit) if c in x.a.trace(j)["channels"] else "—"
                      for c in x.internals]
            self.samples.insert("", "end", iid=str(j), values=(f"№{j+1}  {x.items[j]['name']}", *values))
        _select(self.samples, previous or ([self.d.index] if self.d.index in ids else ids[:1]))

    def change_unit(self, *_):
        unit = list(units.UNITS)[self.unit_box.current()]
        if self.amount.get().strip():
            try:
                value = _ppm(self.amount.get(), self.unit)
            except ValueError as exc:
                self.unit_box.current(list(units.UNITS).index(self.unit))
                self.error(exc)
                return
            self.amount.delete(0, "end")
            self.amount.insert(0, _show(value, unit))
        self.unit = unit
        self.fill_samples()

    def set_amount(self, all_rows=False, clear=False):
        if not self.channels.selection():
            return
        c = self.channels.selection()[0]
        try:
            value = None if clear else _ppm(self.amount.get(), self.unit)
            ids = self.draft.samples() if all_rows else _ids(self.samples)
            count = self.draft.amount(ids, c, value)
            self.amount.delete(0, "end")
            self.fill_samples()
            self.note.configure(text=isotope(c) + self.t(f"  ·  Изменено {count} из {len(ids)} проб",
                                                        f"  ·  Changed {count} of {len(ids)} samples"))
        except ValueError as exc:
            self.error(exc)

    def edit_cell(self, event):
        row = self.samples.identify_row(event.y)
        n = int(self.samples.identify_column(event.x).lstrip("#") or 0) - 2
        if not row or not 0 <= n < len(self.draft.internals):
            return
        j, c = int(row), self.draft.internals[n]
        if c not in self.draft.a.trace(j)["channels"]:
            return
        initial = _show(self.draft.amounts[j].get(c), self.unit)
        answer = simpledialog.askstring(self.draft.items[j]["name"], f"{isotope(c)} · {self.unit_box.get()}",
                                        initialvalue=initial, parent=self)
        if answer is not None and answer.strip() != initial:
            try:
                self.draft.amount([j], c, _ppm(answer, self.unit) if answer.strip() else None)
                self.fill_samples()
            except ValueError as exc:
                self.error(exc)

    def apply(self):
        if self.amount.get().strip():
            self.tabs.select(1)
            self.error(self.t("Назначьте введённое содержание пробам или очистите поле.",
                              "Assign the entered concentration to samples or clear the field."))
            return
        try:
            if self.comparison_only.get() and not self.draft.comparisons:
                self.tabs.select(2)
                self.error(self.t("Добавьте спектры образцов сравнения.", "Add comparison spectra."))
                return
            self.draft.comparison_only = self.comparison_only.get()
            if self.draft.commit(self.confirm):
                self.destroy()
        except (ValueError, OSError) as exc:
            self.error(exc)


class _Bindings(_Dialog):
    def __init__(self, desktop):
        t = desktop.text
        super().__init__(desktop, t("Привязка эталонов и внутренних стандартов", "Sample assignments"))
        self.draft = x = _Draft(desktop)
        bar = _bar(self.wrapper)
        for caption, kind in ((t("Все", "All"), ""), (t("Точки", "Spots"), "spot"),
                              (t("Профили", "Profiles"), "profile")):
            _button(bar, caption, lambda value=kind: self.select(value))
        ttk.Label(bar, text=t("Выделите пробы с Ctrl или Shift.", "Use Ctrl or Shift to select samples.")
                  ).pack(side="left", padx=10)
        left, right = _panes(self.wrapper, 3, 2)
        self.samples = _table(left, [(t("Проба", "Sample"), 145), (t("Эталоны", "References"), 160),
                                     (t("ВС · ppm", "IS · ppm"), 166)], True)
        self.pickers = {}
        for field, caption, entries in (
                ("reference_ids", t("Внешние эталоны", "External standards"),
                 [(j, f"№{j+1}  {x.items[j]['name']}   {x.names[j]}") for j in x.refs]),
                ("internal_ids", t("Внутренние стандарты", "Internal standards"),
                 [(c, isotope(c)) for c in x.internals])):
            choices = {"keep": t("Без изменений", "Keep current"), "auto": t("Авто", "Automatic"),
                       "manual": t("Выбранные", "Selected"), "none": t("Нет", "None")}
            if field == "reference_ids":
                choices["auto"] = t("Авто по типу", "Auto by type") if x.mode == "kind" else t("Авто · все", "Auto · all")
                if x.comparison_only:
                    choices["auto"] = t("Авто · образцы сравнения", "Auto · comparison samples")
                choices["pin"] = t("Закрепить текущие", "Pin current assignments")
            box = ttk.Combobox(right, state="readonly", values=list(choices.values()))
            box.current(0)
            box.pack(fill="x", pady=(6, 2))
            table = _table(right, [(caption, 220)], True)
            for k, label in entries:
                table.insert("", "end", iid=str(k), values=(label,))
            table.bind("<<TreeviewSelect>>", lambda _, b=box: b.current(2))
            self.pickers[field] = (box, table, list(choices))
        targets = x.samples()
        for j in targets:
            refs = rules.assigned(x.a, j)
            prefix = t("Авто · ", "Auto · ") if "reference_ids" not in x.items[j] else ""
            values = ", ".join(f"{isotope(c)} {_show(x.amounts[j].get(c), 'ppm') or '—'}"
                               for c in rules.selected_internals(x.a, j))
            self.samples.insert("", "end", iid=str(j), values=(f"№{j+1}  {x.items[j]['name']}",
                                 prefix + (", ".join(f"№{k+1}" for k in refs) or "—"), values or "—"))
        _select(self.samples, [desktop.index] if desktop.index in targets else targets[:1])
        _button(self.footer, t("Применить к выделенным", "Apply to selected"), self.apply, "right")
        _button(self.footer, t("Отмена", "Cancel"), self.destroy, "right")
        ttk.Label(self.footer, text=t("Содержание ВС задаётся в калибровке.",
                                      "Set internal concentrations in calibration.")).pack(side="left")

    def select(self, kind):
        self.samples.selection_set([str(i) for i in self.draft.samples()
                                    if not kind or self.draft.items[i]["kind"] == kind])

    def apply(self):
        ids = _ids(self.samples)
        if not ids:
            self.error(self.t("Выберите пробы.", "Select samples."))
            return
        try:
            self.draft.settings = self.draft.d.contract.calibration_editor_state(self.draft.a)
            self.draft.items = self.draft.settings["items"]
            for field, (box, table, choices) in self.pickers.items():
                keys = _ids(table) if field == "reference_ids" else list(table.selection())
                self.draft.bind(ids, field, choices[box.current()], keys)
            if self.draft.commit(self.confirm, links_only=True):
                self.destroy()
        except (ValueError, OSError) as exc:
            self.error(exc)


def calibration(desktop):
    if not any((item.get("unmarked") or item.get("included", True)) and item.get("role") != "blank"
               for item in desktop.session.analysis.items):
        return desktop.error(desktop.text("Сначала задайте фон и сигнал.", "Mark background and signal first."))
    return _Calibration(desktop)


def bindings(desktop):
    a = desktop.session.analysis
    if not a.references and not a.internals:
        return desktop.error(desktop.text("Сначала настройте калибровку.", "Set up calibration first."))
    return _Bindings(desktop)
