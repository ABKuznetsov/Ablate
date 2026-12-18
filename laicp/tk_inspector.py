"""Right-side Tk inspector. Only explicit commands calculate or change a revision."""
import tkinter as tk
from tkinter import simpledialog, ttk

from . import calibration, units
from .integration import edit_interval
from .notation import isotope
from .series import DEFAULT_COUNT_POOL, DEFAULT_DESPIKE_THRESHOLD, require
from .shell import Shell, period_options
from .tk_processing import _fmt, _number
from .ui_intervals import INTERVALS
from .ui_processing import PROCESSING, Controls


class _Page(ttk.Frame):
    def __init__(self, book, name):
        super().__init__(book)
        book.add(self, text=name)
        bg = ttk.Style(self).lookup("TFrame", "background")
        self.canvas = c = tk.Canvas(self, width=260, height=180, highlightthickness=0, bg=bg)
        self.scroll = ttk.Scrollbar(self, orient="vertical", command=c.yview)
        c.configure(yscrollcommand=self.scroll.set)
        c.pack(side="left", fill="both", expand=True)
        self.inner = ttk.Frame(c, padding=(9, 8))
        self.window = c.create_window(0, 0, window=self.inner, anchor="nw")
        c.bind("<Configure>", self.layout)
        self.inner.bind("<Configure>", self.layout)

    def layout(self, *_):
        c = self.canvas
        width, height = c.winfo_width(), self.inner.winfo_reqheight()
        if width <= 1:
            return
        if height > c.winfo_height():
            if not self.scroll.winfo_manager():
                self.scroll.pack(side="right", fill="y", before=c)
        elif self.scroll.winfo_manager() and height < c.winfo_height()-10:
            self.scroll.pack_forget()
        c.itemconfigure(self.window, width=width)
        c.configure(scrollregion=(0, 0, width, max(c.winfo_height(), height)))


class _Choice(ttk.Combobox):
    def __init__(self, parent):
        super().__init__(parent, state="readonly", width=5)
        self.pack(fill="x", expand=True, side="left", padx=2)

    def options(self, values, current):
        self.keys_by_index = list(values)
        self.configure(values=list(values.values()))
        if values:
            self.current(self.keys_by_index.index(current) if current in values else 0)
        else:
            self.set("")

    def key(self):
        return self.keys_by_index[self.current()] if self.current() >= 0 else None


def _row(parent):
    row = ttk.Frame(parent)
    row.pack(fill="x", pady=3)
    return row


def _caption(parent, text="", style="TLabel"):
    label = ttk.Label(parent, text=text, style=style, wraplength=236, anchor="w", justify="left")
    label.pack(fill="x", pady=2)
    label.bind("<Configure>", lambda e: label.configure(wraplength=max(80, e.width-3))
               if int(label.cget("wraplength")) != max(80, e.width-3) else None)
    return label


def _button(parent, text, callback, *, primary=False):
    button = ttk.Button(parent, text=text, width=1, command=callback,
                        style="Open.TButton" if primary else "Inspector.TButton")
    button.pack(fill="x", expand=True, side="left", padx=1)
    return button


class Inspector(ttk.Frame):
    def __init__(self, d, body, intervals=None, tabs=None, processing=None):
        super().__init__(body, width=285)
        t = self.t = d.text
        self.d = d
        style = ttk.Style(self)
        style.configure("Inspector.TNotebook.Tab", padding=(6, 6))
        accent = style.lookup("Head.TLabel", "foreground") or "#7134a5"
        style.map("Inspector.TNotebook.Tab", foreground=[("selected", accent)])
        style.configure("Inspector.TButton", padding=(4, 5))
        style.configure("Inspector.TLabelframe", borderwidth=1, relief="solid")
        self.book = ttk.Notebook(self, width=279, height=260, style="Inspector.TNotebook")
        self.book.pack(fill="both", expand=True)
        from .ui_schema import INSPECTOR, label
        if tabs is None:
            tabs = INSPECTOR
        self.page_ids = [item["id"] for item in tabs]
        self.panels = [_Page(self.book, label(item, d.lang)) for item in tabs]
        pages = {k: panel.inner for k, panel in zip(self.page_ids, self.panels)}
        self.intervals, self.processing, self.guide = pages["intervals"], pages["processing"], pages["guide"]
        self._intervals(INTERVALS if intervals is None else intervals)
        self.proc_controls = Controls(PROCESSING if processing is None else processing, d.lang)
        self._processing()
        self.guide_title = _caption(self.guide, t("Гид по обработке", "Processing guide"), "Head.TLabel")
        self.guide_cards = ttk.Frame(self.guide)
        self.guide_cards.pack(fill="x")
        self.snapshot = self.deferred = None
        self.process_dirty = True
        self.book.bind("<<NotebookTabChanged>>", self._tab)
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            token = d.root.bind(event, self._wheel, add="+")
            self.bind("<Destroy>", lambda e, ev=event, key=token: d.root.unbind(ev, key)
                      if e.widget is self else None, add="+")

    def _wheel(self, event):
        if str(event.widget).startswith(str(self)+"."):
            c = self.panels[self.book.index("current")].canvas
            c.yview_scroll(-2 if event.num == 4 or event.delta > 0 else 2, "units")
            return "break"

    def _tool(self, key):
        from .tk_workbench import invoke
        return invoke(self.d, key)

    def _run(self, command):
        try:
            return command()
        except (ValueError, KeyError, OSError, ArithmeticError, RuntimeError) as exc:
            self.d.error(exc)

    def _intervals(self, intervals):
        page = self.intervals
        lang = self.d.lang if self.d.lang in intervals["title"] else "en"
        captions = self.captions = {k: v["label"][lang] for k, v in intervals["controls"].items()}
        row = _row(page)
        self.rename = ttk.Button(row, text="✎", style="Inspector.TButton", width=3,
                                 command=lambda: self._run(self._rename))
        self.rename.pack(side="right")
        self.title = _caption(row, style="Head.TLabel")
        self.source = _caption(page)
        self.calibration = _caption(page)
        from .blank_editor import tk_dialog
        self.blank_buttons = [ttk.Button(box, text=self.t("Обработка бланка…", "Edit blank…"),
                                        command=lambda: tk_dialog(self.d, self.index))
                              for box in (page, self.processing)]
        self.bindings = _button(_row(page), captions["bindings"], lambda: self._tool("bindings"))
        self.lock = tk.BooleanVar(self)
        self.lock_button = ttk.Checkbutton(page, text=captions["lock"], variable=self.lock, command=self._lock)
        self.lock_button.pack(anchor="w", pady=(8, 4))
        _caption(page, intervals["title"][lang], "Head.TLabel")
        self.actions = _row(page)
        self.fields, self.counts, self.entries = {}, {}, []
        self.focus_buttons = {}
        self.loading = False
        for spec in intervals["cards"]:
            key = spec["id"]
            card = ttk.LabelFrame(page, padding=(8, 4), style="Inspector.TLabelframe")
            header = ttk.Frame(card)
            ttk.Label(header, text=spec["label"][lang]).pack(side="left")
            count = self.counts[key] = ttk.Label(header, style="Muted.TLabel")
            count.pack(side="left", padx=8)
            zoom = self.focus_buttons[key] = ttk.Button(header, text="⛶", width=2, padding=(1, 0),
                    command=lambda k=key: self._run(lambda: self._focus(k)))
            zoom.pack(side="left")
            if hasattr(self.d, "hint"):
                zoom.bind("<Enter>", lambda _, text=spec["focus"]["label"][lang]: self.d.hint.configure(text=text))
                zoom.bind("<Leave>", lambda _: self.d.hint.configure(text=self.d.summary))
            card.configure(labelwidget=header)
            card.pack(fill="x", pady=5)
            self.fields[key] = {}
            for col in range(spec["columns"]):
                card.columnconfigure(col, weight=1, uniform="time")
            for field_spec in spec["fields"]:
                field, text = field_spec["id"], field_spec["label"][lang]
                variable = self.fields[key][field] = tk.StringVar(self)
                variable.trace_add("write", self._edited)
                ttk.Label(card, text=text).grid(row=field_spec["label_row"], column=field_spec["label_column"],
                                                sticky="w", padx=2)
                entry = ttk.Entry(card, textvariable=variable, width=5)
                entry.grid(row=field_spec["row"], column=field_spec["column"], sticky="ew", padx=2, pady=3)
                entry.bind("<Return>", lambda _: self._run(lambda: self.accept(False)))
                self.entries.append(entry)
        row = _row(page)
        self.state = ttk.Label(row)
        self.state.pack(side="left", padx=(0, 6))
        self.accept_button = _button(row, captions["accept"], lambda: self._run(self.accept), primary=True)
        self.mask = _button(_row(page), captions["exclusions"], lambda: self._tool("exclusions"))
        self.batch = _button(_row(page), captions["regions"], lambda: self._tool("regions"))
        self.stability = _button(_row(page), captions["stability"]+"…", lambda: self._tool("stability"))

    def _focus(self, key):
        d = self.d
        require(self.snapshot is d.session.analysis and self.index == d.index)
        times = self.snapshot.trace(self.index)["time"]
        left, right = (times[i] for i in self.snapshot.items[self.index][key])
        if d.mode.get() != "signal" or d.stage_key == "ppm":
            d.stage.current(0)
            d.show_mode("signal")
        margin = (right-left)*.1
        d.bounds = (max(times[0], left-margin), min(times[-1], right+margin))
        d.redraw()

    def _edited(self, *_):
        if not self.loading:
            self.accept_button.configure(text=self.t("Применить", "Apply"))
            self.state.configure(text=self.t("Изменено", "Modified"))

    def _rename(self):
        a, i = self.snapshot, self.index
        value = simpledialog.askstring("Ablate", self.t("Измерение", "Measurement"),
                                       initialvalue=a.items[i]["name"], parent=self.d.root)
        if value is None or self.d.session.analysis is not a:
            return
        value = value.strip()
        require(0 < len(value) <= 160 and value.isprintable(), self.t("Проверьте название.", "Check the name."))
        settings = self.d.session.history.settings
        settings["items"][i]["name"] = value
        self.d.session.edit(settings)
        self.d.rebuild()

    def _lock(self):
        self.d.session.lock_intervals = self.lock.get()
        self.d.refresh()

    def update_units(self):
        if self.snapshot and self.snapshot.items and self.snapshot.items[self.index].get("role") != "blank":
            self.calibration.configure(text=self._scope())

    def _scope(self):
        a, i, t = self.snapshot, self.index, self.t
        if i in a.references or a.items[i].get("role") == "reference":
            role = t("Образец сравнения", "Comparison sample") if a.items[i].get("comparison") else t("Эталон", "Standard")
            material = a.materials.get(i) or a.items[i].get("pending_standard", {}).get("material")
            return role + "   ·   " + (material or a.items[i]["name"])
        refs = calibration.assigned(a, i)
        lines = []
        if refs:
            names = [f"№{j+1} {a.materials.get(j) or a.items[j]['name']}" for j in refs[:5]]
            if len(refs) > 5:
                names.append(f"+{len(refs)-5}")
            lines.append(", ".join(names))
        unit = self.d.concentration_unit()
        internal = [isotope(k)+" "+_fmt(units.convert(calibration.internal_value(a, i, k), unit))
                    for k in calibration.selected_internals(a, i)]
        if internal:
            lines.append(t("ВС", "IS")+"  ·  "+", ".join(internal)+" "+self.d.unit_name())
        return "\n".join(lines) or t("Без калибровки", "Not calibrated")

    def _pair(self, key, times):
        values = {k: v.get().strip() for k, v in self.fields[key].items()}
        changes = {k for k in values if values[k] != self.original[key][k]}
        current = self.snapshot.items[self.index][key]
        if not changes:
            return current
        if current and len(changes) == 1:
            field = next(iter(changes))
            return edit_interval(times, current, field, _number(values[field]))
        require(not {"duration", "end"} <= changes, self.t("Задайте конец или длительность.",
                                                              "Specify either end or duration."))
        begin = _number(values["start"])
        start = edit_interval(times, [0, len(times)-1], "start", begin)[0]
        field = "duration" if "duration" in changes else "end"
        return edit_interval(times, [start, len(times)-1], field, _number(values[field]))

    def accept(self, advance=True):
        require(self.snapshot is self.d.session.analysis and self.index == self.d.index)
        times = self.snapshot.trace(self.index)["time"]
        bg, signal = (self._pair(k, times) for k in ("bg", "signal"))
        require(bg or signal, self.t("Задайте интервал.", "Set an interval."))
        item = self.snapshot.items[self.index]
        require(not item.get("unmarked") or bg != item["bg"] or signal != item["signal"],
                self.t("Задайте также второй интервал.", "Set the other interval as well."))
        if not item["auto"] and bg == item["bg"] and signal == item["signal"]:
            if not advance:
                return
            for i in range(self.index+1, len(self.snapshot.items)):
                if self.snapshot.items[i].get("role") != "blank" and self.d.samples.exists(str(i)):
                    self.d.samples.selection_set(str(i))
                    self.d.samples.see(str(i))
                    self.d.index = i
                    break
            else:
                self.state.configure(text=self.t("Конец списка", "End of list"))
                return
        else:
            Shell(self.d.session).intervals(self.index, bg, signal)
        self.d.refresh()

    def _processing(self):
        page, t = self.processing, self.t
        spec = self.proc_controls
        caption = spec.label
        self.proc_name = _caption(page, style="Head.TLabel")
        row = _row(page)
        ttk.Label(row, text=caption("channel")).pack(side="left")
        self.channel = _Choice(row)
        self.channel.bind("<<ComboboxSelected>>", self._values)
        self.basic = _button(_row(page), caption("basic"), lambda: self._run(self._basic_preview))
        card = ttk.LabelFrame(page, text=caption("model"),
                              padding=6, style="Inspector.TLabelframe")
        card.pack(fill="x", pady=5)
        self.model = _Choice(_row(card))
        self.model.bind("<<ComboboxSelected>>", self._sync_model)
        self.pool_line = _row(card)
        ttk.Label(self.pool_line, text=caption("pool")).pack(side="left")
        self.pool = _Choice(self.pool_line)
        row = _row(card)
        ttk.Label(row, text=caption("bg")).pack(side="left")
        self.bg = _Choice(row)
        if hasattr(self.d, "baseline"):
            self.show_bg = ttk.Checkbutton(card, text=caption("show_bg"), variable=self.d.baseline,
                                           command=self.d.redraw)
            self.show_bg.pack(anchor="w", pady=2)
        self.apply_bg = _button(_row(card), caption("apply_bg"),
                                lambda: self._run(lambda: self.compute("bg")), primary=spec.items["apply_bg"]["primary"])
        self.more = _button(_row(card), caption("individual_bg"), lambda: self._tool("processing"))
        self.spikes, self.same = tk.BooleanVar(self), tk.BooleanVar(self)
        ttk.Checkbutton(page, text=caption("spikes"), variable=self.spikes).pack(anchor="w")
        row = _row(page)
        ttk.Label(row, text=caption("threshold")).pack(side="left")
        self.threshold = _Choice(row)
        _caption(page, caption("periods"))
        self.periods = _Choice(_row(page))
        ttk.Checkbutton(page, variable=self.same, text=t("Для всех этого типа", "All of this type")).pack(anchor="w", pady=4)
        frame = ttk.Frame(page, padding=6, relief="solid", borderwidth=1)
        frame.pack(fill="x", pady=5)
        fields = {"bg": t("Фон", "Background"), "mean": t("Среднее", "Mean"), "net": t("Чистый", "Net"),
                  "two_se": "2SE", "rsd": "RSD, %", "replaced": t("Заменено", "Replaced")}
        self.metrics = {}
        for j, text in enumerate(("CPS", t("Сейчас", "Current"), t("После", "After"))):
            ttk.Label(frame, text=text).grid(row=0, column=j, sticky="e" if j else "w")
            frame.columnconfigure(j, weight=1)
        for n, (key, name) in enumerate(fields.items(), 1):
            ttk.Label(frame, text=name).grid(row=n, column=0, sticky="w")
            for j in (1, 2):
                value = self.metrics[key, j] = ttk.Label(frame, text="—")
                value.grid(row=n, column=j, sticky="e")
        self.check = _caption(page)
        self.preview = _button(_row(page), t("Предпросмотр", "Preview"), lambda: self._run(self.compute))
        actions = {"reset": self._reset_processing, "apply": lambda: self._run(lambda: self.compute("all")),
                   "fft": lambda: self.d.show_mode("fft"), "profile": lambda: self.d.show_mode("profile"),
                   "parameters": lambda: self._tool("parameters"), "drift": lambda: self._tool("drift")}
        self.tool_buttons = {}
        for keys in spec.button_rows("commit", "correction", "plots", "measurement"):
            row = _row(page)
            for key in keys:
                self.tool_buttons[key] = _button(row, caption(key), actions[key],
                                                 primary=spec.items[key].get("primary", False))
        self.reset, self.apply_all = self.tool_buttons["reset"], self.tool_buttons["apply"]
        self.fft, self.profile = self.tool_buttons["fft"], self.tool_buttons["profile"]
        self.parameters, self.drift = self.tool_buttons["parameters"], self.tool_buttons["drift"]

    def _reset_processing(self):
        self.process_dirty = True
        self._tab()

    def _basic_preview(self):
        for combo, value in ((self.model, "local"), (self.bg, "mean"), (self.periods, 0)):
            combo.current(combo.keys_by_index.index(value))
        self.spikes.set(False)
        self._sync_model()
        self.compute()

    def _sync_model(self, *_):
        self.pool.configure(state="readonly" if self.model.key() == "poisson" else "disabled")

    def _values(self, *_):
        channel = self.channel.key()
        for (key, j), cell in self.metrics.items():
            value = self.rows[j-1].get(channel, {}).get(key)
            cell.configure(text=f"{value:.5g}" if isinstance(value, float) else _fmt(value))
        row = self.rows[1].get(channel, {})
        self.check.configure(text=row.get("background_warning") or row.get("status", ""))

    def compute(self, mode="preview"):
        require(self.snapshot is self.d.session.analysis and self.index == self.d.index)
        shell = Shell(self.d.session)
        options = dict(model=self.model.key(), same_kind=self.same.get())
        if self.model.key() == "poisson":
            options["pool"] = self.pool.key()
        if mode == "bg":
            draft = shell.background_draft(self.index, self.bg.key(), **options)
        else:
            if self.spikes.get():
                options["despike_threshold"] = self.threshold.key()
            draft = shell.processing_draft(self.index, self.bg.key(), self.spikes.get(), self.periods.key(), **options)
        rows = draft.compute()
        if mode == "preview":
            self.rows = (self.snapshot.results(self.index), rows)
            self._values()
        else:
            pending = self.spikes.get(), self.threshold.key(), self.periods.key(), self.same.get()
            shell.commit_processing(draft)
            self.d.refresh()
            if mode == "bg":
                spikes, threshold, periods, same = pending
                self.spikes.set(spikes)
                self.same.set(same)
                self.threshold.current(self.threshold.keys_by_index.index(threshold))
                if periods in self.periods.keys_by_index:
                    self.periods.current(self.periods.keys_by_index.index(periods))

    def _reload_processing(self, item, active):
        t = self.t
        self.rows = ({}, {})
        self.proc_name.configure(text=item.get("name", "Ablate"))
        config = self.snapshot.settings.get("drift", {})
        choices = self.proc_controls.choices
        self.model.options(choices("model"), config.get("background", "local"))
        self.bg.options(choices("bg"), item.get("background", "mean"))
        self.pool.options(choices("pool"), config.get("pool", DEFAULT_COUNT_POOL))
        self._sync_model()
        self.spikes.set(item.get("despike", False))
        self.threshold.options(choices("threshold"), item.get("despike_threshold", DEFAULT_DESPIKE_THRESHOLD))
        self.same.set(False)
        options = {0: t("Без усреднения", "No averaging")}
        keys = {}
        selected = ()
        if item:
            trace = self.snapshot.trace(self.index)
            keys = {k: isotope(k) for k in trace["channels"]}
            selected = self.d.channels.selection()
            if active:
                for n, width in period_options(item, trace).items():
                    options[n] = t(f"{n} пер. · {width} отсч.", f"{n} periods · {width} readings")
        self.channel.options(keys, next(iter(selected), None))
        self.periods.options(options, item.get("periods", 0))
        self._values()
        if not active:
            self.check.configure(text="" if item.get("role") == "blank" else t("Сначала задайте фон и сигнал.", "Set background and signal first."))
        for button in (self.basic, self.reset, self.preview, self.apply_all, self.apply_bg, self.more, self.profile):
            button.configure(state="normal" if active else "disabled")
        for button in (self.parameters, self.fft, self.drift):
            button.configure(state="normal" if item else "disabled")

    def _tab(self, *_):
        if self.deferred is not None:
            self.after_cancel(self.deferred)
            self.deferred = None
        if self.snapshot is None:
            return
        current = self.page_ids[self.book.index("current")]
        if current == "processing" and hasattr(self, "show_bg"):
            self.show_bg.configure(state=self.d.baseline_btn["state"])
        if current == "processing" and self.process_dirty:
            item = self.snapshot.items[self.index] if self.snapshot.items else {}
            self._reload_processing(item, bool(item) and item.get("role") != "blank" and not item.get("unmarked"))
            self.process_dirty = False
        elif current == "guide":
            self.deferred = self.after_idle(lambda: self._run(self._guide))

    def _guide(self):
        from . import extensions, workflow_inspector
        self.deferred = None
        box = self.guide_cards
        for child in box.winfo_children():
            child.destroy()
        manager = extensions.controller()
        name = next((k for k in manager.center.inventory() if manager.center.allowed(k, "ui.guide")), None)
        if not name:
            _caption(box, self.t("Включите гид в центре плагинов.", "Enable the guide in Plugin Center."))
            _button(_row(box), self.t("Плагины…", "Plugins…"), lambda: self.d.open_tool("plugins"))
            return
        manager.require(name, "ui.guide")
        manager.host.verify(name)
        guide = manager.host.details[name]["guide"]
        suffix = "" if self.d.lang == "ru" else "_en"
        scenario = _Choice(_row(box))
        scenarios = guide["scenarios"]
        scenario.options({n: item["title"+suffix] for n, item in enumerate(scenarios)}, getattr(self, "task", 0))
        self.task = scenario.key()
        def switch(_):
            self.task = scenario.key()
            self._tab()
        scenario.bind("<<ComboboxSelected>>", switch)
        selected = scenarios[self.task]
        report = workflow_inspector.inspect(self.snapshot, None, selected["kind"], index=self.index)
        def jump(key):
            from .tk_science import open_plugin
            win = open_plugin(self.d, manager, name, "guide")
            win.task.current(self.task)
            win.refresh()
            win.steps.selection_set(key)
            win.steps.see(key)
            win.details()
        for n, key in enumerate(selected["steps"], 1):
            row = report[key]
            mark = {"ok": "✓", "warn": "⚠", "missing": "!", "todo": "○"}.get(row["state"], "·")
            title = guide["steps"][key]["title"+suffix]
            _button(_row(box), f"{n}   {title}  ›", lambda k=key: self._run(lambda: jump(k)))
            _caption(box, mark+"   "+row["text" if not suffix else "en"])

    def refresh(self):
        d, t = self.d, self.t
        if self.snapshot is not d.session.analysis or self.index != d.index:
            self.process_dirty = True
            self.rows = ({}, {})
        self.snapshot, self.index = a, i = d.session.analysis, d.index
        item = a.items[i] if a.items else {}
        editable = bool(item) and item.get("role") != "blank"
        active = editable and not item.get("unmarked")
        locked = bool(item) and d.session.intervals_locked(i)
        self.title.configure(text=item.get("name", t("Нет измерений", "No measurements")))
        self.source.configure(text=a.trace(i)["source"] if item else t("Откройте проект или данные.", "Open a project or data."))
        from .blanks import caption
        from .language import tr
        self.calibration.configure(text=self._scope() if editable else caption(a, i, tr) if item else "")
        for button, before in zip(self.blank_buttons, (self.calibration, self.proc_name)):
            if item and not editable:
                button.pack(fill="x", before=before, pady=4)
            else:
                button.pack_forget()
        self.lock.set(d.session.lock_intervals)
        info = Shell(d.session).window_info(i) if editable else {}
        self.loading = True
        self.original = {}
        for key, fields in self.fields.items():
            data = info.get(key, {})
            n = data.get("count", 0)
            self.focus_buttons[key].configure(state="normal" if n else "disabled")
            self.counts[key].configure(text=f"{n} "+t("отсч.", "readings") if n else t("Не задан", "Unset"))
            self.original[key] = {}
            for field, variable in fields.items():
                value = f"{data[field]:.10g}" if data else ""
                self.original[key][field] = value
                variable.set(value)
        self.loading = False
        pending = item.get("auto") or not active
        self.state.configure(text="—" if not editable else t("Проверьте", "Review") if pending else "✓ "+t("Принято", "Accepted"))
        self.accept_button.configure(text=self.captions["accept" if pending else "next"])
        for widget in self.entries:
            widget.configure(state="normal" if editable and not locked else "disabled")
        for widget, enabled in ((self.rename, item), (self.bindings, editable), (self.accept_button, editable),
                                (self.batch, item), (self.mask, active), (self.stability, active)):
            widget.configure(state="normal" if enabled else "disabled")
        self._tab()
