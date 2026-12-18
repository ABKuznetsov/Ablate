"""Permission-checked Tk views of passive packs and hosted scientific methods."""
from decimal import Decimal
from queue import Empty, SimpleQueue
from threading import Event, Thread
import tkinter as tk
from tkinter import messagebox, ttk

from .notation import channels, isotope, species
from .series import require


def _guard(d, action):
    try:
        return action()
    except (ValueError, KeyError, OSError, ArithmeticError, RuntimeError) as exc:
        d.error(exc)


def _check(manager, name, method, *extra):
    from . import sci_runtime
    if method in ("guide", "periodic"):
        manager.require(name, "ui." + method)
    elif name in manager.host.scientific:
        obj = manager.host.scientific[name]
        require(obj.manifest["method"] == method)
        sci_runtime.authorize(manager, name, "ui.menu", *extra)
    else:
        require(method in manager.host.details[name]["methods"])
        manager.require(name, "ui.menu", *manager.schema["methods"][method]["requires"], *extra)
    manager.host.verify(name)


def attach(d):
    """Rebuild only our menu tail each time the menu opens, including after a policy change."""
    for menu in (d.help, d.plugins):
        end = menu.index("end")
        start = 0 if end is None else end + 1
        menu.configure(postcommand=lambda menu=menu, start=start: _populate(d, menu, start))


def _populate(d, menu, start):
    from . import extensions, sci_runtime
    if menu.index("end") is not None and menu.index("end") >= start:
        menu.delete(start, "end")
    try:
        manager = extensions.controller()
        for name in manager.center.inventory():
            spec = manager.host.details[name]
            allowed = manager.center.allowed
            if "guide" in spec and allowed(name, "ui.guide"):
                actions = [("guide", d.text("Гид по обработке", "Processing guide"))]
            elif "periodic" in spec and allowed(name, "ui.periodic"):
                actions = [("periodic", d.text("Таблица Менделеева с изотопами", "Periodic table and isotopes"))]
            elif menu is d.plugins and allowed(name, "ui.menu"):
                actions = []
                obj = manager.host.scientific.get(name)
                for code in spec.get("methods", {}):
                    rights = sci_runtime.rights(obj) if obj else manager.schema["methods"][code]["requires"]
                    if all(allowed(name, key) for key in rights):
                        title = spec["title"]
                        if not obj:
                            title += " · " + (manager.schema["methods"][code]["label"] if d.lang == "ru" else code)
                        actions.append((code, title))
            else:
                continue
            for code, label in actions:
                if menu.index("end") == start-1:
                    menu.add_separator()
                menu.add_command(label=label + "…", command=lambda name=name, code=code:
                                 _guard(d, lambda: open_plugin(d, manager, name, code)))
    except (OSError, KeyError, ValueError) as exc:
        d.status.set(str(exc))


def open_plugin(d, manager, name, code):
    _check(manager, name, code)
    if code == "periodic":
        return _Periodic(d, manager.host.details[name])
    if code == "guide":
        return _Guide(d, manager, name)
    d.session.check_index(d.index)
    return _Method(d, manager, name, code)


def _position(z):
    if 57 <= z <= 71:
        return 8, z-54
    if 89 <= z <= 103:
        return 9, z-86
    last = 0
    for row, end in enumerate((2, 10, 18, 36, 54, 86, 118), 1):
        if z <= end:
            column = z-last
            return row, column if column <= (1 if row == 1 else 2) else 18-(end-z)
        last = end
    raise ValueError(z)


def _percent(value):
    if value.startswith("["):
        return " – ".join(format(Decimal(v).scaleb(2), "f") for v in value[1:-1].split(","))
    number, _, spread = value.partition("(")
    result = format(Decimal(number).scaleb(2), "f")
    if spread:
        error = Decimal(spread[:-1]).scaleb(2 - len(number.partition(".")[2]))
        result += " ± " + format(error, "f")
    return result


class _Periodic(tk.Toplevel):
    def __init__(self, d, document):
        from .tk_processing import _line, _table
        super().__init__(d.root)
        t = self.t = d.text
        self.title(t("Таблица Менделеева с изотопами", "Periodic table and isotopes"))
        self.bind("<Escape>", lambda _: self.destroy())
        self.elements = document["periodic"]
        self.lang = 1 if d.lang == "ru" else 2
        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        top = _line(body)
        self.selection = ttk.Combobox(top, state="readonly", width=28, values=[
            f"{z}   {r[0]}  ·  {r[self.lang]}" for z, r in enumerate(self.elements, 1)])
        self.selection.pack(side="left")
        self.selection.bind("<<ComboboxSelected>>", lambda _: self.show(self.selection.current()+1))
        ttk.Label(top, text=document["source"]).pack(side="right")
        grid = ttk.Frame(body)
        grid.pack(fill="both", expand=True)
        for col in range(1, 19):
            grid.columnconfigure(col, weight=1, uniform="element")
        self.buttons = {}
        for z, entry in enumerate(self.elements, 1):
            r, c = _position(z)
            grid.rowconfigure(r, weight=1)
            color = "#e7d8f6" if r > 7 else "#eee7fa" if c in (1, 2, 18) else "#f9f7fe"
            button = tk.Button(grid, text=f"{z}\n{entry[0]}", relief="flat", background=color,
                               activebackground="#d9bcef", width=4, padx=1, pady=1, cursor="hand2",
                               command=lambda k=z: self.show(k))
            button.grid(row=r, column=c, sticky="nsew", padx=1, pady=(7 if r == 8 else 1, 1))
            self.buttons[z] = (button, color)
        self.card = ttk.Label(grid, style="Head.TLabel", anchor="center")
        self.card.grid(row=1, column=3, rowspan=3, columnspan=10, sticky="nsew")
        self.masses = _table(body, [(t("Изотоп", "Isotope"), 100), (t("Доля, %", "Abundance, %"), 220)], 5)
        self.selected = None
        self.show(1)

    def show(self, z):
        if self.selected:
            button, color = self.buttons[self.selected]
            button.configure(background=color, foreground="black")
        self.selected = z
        self.selection.current(z-1)
        self.buttons[z][0].configure(background="#7134a5", foreground="white")
        row = self.elements[z-1]
        self.card.configure(text=f"{row[0]}   ·   {row[self.lang]}\nZ = {z}      Aᵣ = {row[3]}")
        self.masses.delete(*self.masses.get_children())
        for mass, value in sorted(row[4].items(), key=lambda pair: int(pair[0])):
            self.masses.insert("", "end", values=(isotope(row[0]+mass), _percent(value)))
        if not row[4]:
            self.masses.insert("", "end", values=("—", self.t("Нет данных в источнике", "No reported abundances")))


class _Guide(tk.Toplevel):
    def __init__(self, d, manager, name):
        from .guide_decisions import Decisions
        from .tk_processing import _line, _table
        super().__init__(d.root)
        t = self.t = d.text
        self.d, self.manager, self.name = d, manager, name
        self.data = manager.host.details[name]["guide"]
        self.suffix = "_en" if d.lang == "en" else ""
        self.field = "en" if self.suffix else "text"
        self.title(t("Гид по обработке", "Processing guide"))
        self.bind("<Escape>", lambda _: self.destroy())
        self.session = None
        self.decisions = Decisions()
        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        row = _line(body)
        self.task = ttk.Combobox(row, state="readonly", width=46,
                                 values=[s["title"+self.suffix] for s in self.data["scenarios"]])
        self.task.pack(side="left")
        self.task.current(0)
        self.task.bind("<<ComboboxSelected>>", lambda _: _guard(d, self.refresh))
        ttk.Button(row, text=t("Обновить", "Refresh"), command=lambda: _guard(d, self.refresh)).pack(side="right")
        from .tk_workbench import _help
        ttk.Button(row, text=t("Методика расчёта", "Calculation method"), command=lambda: _help(d)).pack(side="right", padx=6)
        self.steps = _table(body, [(t("Этап", "Step"), 240), (t("Проверка", "Check"), 490)], 9)
        self.steps.configure(selectmode="browse")
        self.steps.bind("<<TreeviewSelect>>", lambda _: self.details())
        self.info = ttk.Label(body, wraplength=725)
        self.info.pack(anchor="w", pady=5)
        self.issues = _table(body, [(t("Измерение", "Measurement"), 165), (t("Канал", "Channel"), 78),
                              (t("Замечание", "Issue"), 370), (t("Решение", "Decision"), 112)], 5)
        self.states = {"accepted": t("Принято", "Accepted"), "skipped": t("Пропущено", "Skipped"),
                       "open": t("Проверить", "Review")}
        row = _line(body)
        for key, label in (("accepted", t("Принять", "Accept")), ("skipped", t("Пропустить", "Skip")),
                           ("open", t("Вернуть", "Reopen"))):
            ttk.Button(row, text=label, command=lambda k=key: _guard(d, lambda: self.mark(k))).pack(side="left", padx=2)
        self.go = ttk.Button(row, text=t("Открыть", "Open"), command=lambda: _guard(d, self.open_step),
                             style="Open.TButton")
        self.go.pack(side="right")
        self.issues.bind("<Double-1>", lambda _: _guard(d, self.open_step))
        ttk.Label(body, text=t("Отметки временные. Расчёты и исходные данные остаются без изменений.",
                                "Review marks are temporary. They do not change calculations or data.")).pack(anchor="w")
        self.refresh()

    def refresh(self):
        from . import workflow_inspector
        from .guide_decisions import Decisions, auto_issue
        from .review import Review
        _check(self.manager, self.name, "guide")
        if self.session is not self.d.session:
            self.session = self.d.session
            self.decisions = Decisions()
        a = self.snapshot = self.session.analysis
        self.decisions.bind(a)
        scenario = self.data["scenarios"][self.task.current()]
        i = self.d.index
        rows = None
        review = Review()
        if a.items:
            item = a.items[i]
            rows = {} if item.get("unmarked") or item.get("role") == "blank" else a.results(i)
            review.update(a, i, rows)
        self.report = workflow_inspector.inspect(a, review, scenario["kind"], index=i, rows=rows,
                                                 accepted_auto=self.decisions.accepted_auto)
        # Keep a way to reopen accepted automatic reference assignments.
        self.report["external"]["issues"].extend(auto_issue(j) for j in sorted(self.decisions.accepted_auto)
                                                 if scenario["kind"] in ("all", a.items[j]["kind"]))
        previous = self.steps.selection()
        self.steps.delete(*self.steps.get_children())
        for n, key in enumerate(scenario["steps"], 1):
            row = self.report[key]
            mark = {"ok": "✓", "warn": "⚠", "missing": "!", "todo": "○"}.get(row["state"], "·")
            title = self.data["steps"][key]["title"+self.suffix]
            self.steps.insert("", "end", iid=key, values=(f"{n}   {title}", mark+"  "+row[self.field]))
        self.steps.selection_set(previous[0] if previous and self.steps.exists(previous[0]) else scenario["steps"][0])
        self.details()

    def details(self):
        if not self.steps.selection():
            return
        self.key = self.steps.selection()[0]
        step = self.data["steps"][self.key]
        self.info.configure(text=step["how"+self.suffix]+"\n"+step["why"+self.suffix])
        self.issues.delete(*self.issues.get_children())
        self.problems = self.report[self.key]["issues"]
        for j, issue in enumerate(self.problems):
            i = issue["index"]
            label = f"№{i+1}  {self.snapshot.items[i]['name']}" if i is not None else "—"
            self.issues.insert("", "end", iid=str(j), values=(label, isotope(issue["channel"]) or "—",
                               issue[self.field], self.states[self.decisions.state(issue)]))

    def valid(self):
        _check(self.manager, self.name, "guide")
        if self.d.session.analysis is not self.snapshot:
            self.refresh()
            return False
        return True

    def mark(self, state):
        if self.valid():
            chosen = [self.problems[int(k)] for k in self.issues.selection()]
            require(chosen, self.t("Выберите замечание.", "Select an issue."))
            self.decisions.mark(chosen, state)
            self.refresh()

    def open_step(self):
        from .tk_workbench import invoke
        if not self.valid():
            return
        routes = {"roles": "parameters", "intervals": "regions", "external": "calibration",
                  "internal": "calibration", "method": "protocol", "concentrations": "results",
                  "qa": "quality", "results": "series", "profiles": "parameters", "inclusions": "processing",
                  "signals": "processing", "stability": "drift", "export": "publication",
                  "background": "processing", "bindings": "bindings"}
        key = self.key
        if self.issues.selection():
            issue = self.problems[int(self.issues.selection()[0])]
            key = issue["target"] if issue["target"] in routes else key
            i = issue["index"]
            if i is not None:
                from .tk_processing import select_measurement
                select_measurement(self.d, i)
                if issue["channel"] and self.d.channels.exists(issue["channel"]):
                    self.d.channels.selection_set(issue["channel"])
        if key == "import":
            self.d.open_dialog()
            self.refresh()
        else:
            invoke(self.d, routes[key])


def _worker(manager, name, method, analysis, index, keys, events, stop):
    """Keep Tk objects on the main thread, including the per-request network prompt."""
    from . import pipeline, sci_analysis, sci_contracts

    def consent(obj, n, size, params, digest):
        answer = SimpleQueue()
        events.put(("consent", (obj.url, n, size, params, digest, answer)))
        while not stop.is_set():
            try:
                return answer.get(timeout=.1)
            except Empty:
                pass
        return False

    try:
        _check(manager, name, method)
        if method in sci_contracts.CONTRACTS:
            proposal = sci_analysis.preview(manager, analysis, index, name, method, keys, menu=True)
        else:
            proposal = pipeline.preview(manager, analysis, index, keys[0], {method: name}, consent=consent)
    except Exception as exc:
        events.put(("error", str(exc) or type(exc).__name__))
    else:
        events.put(("result", proposal))


class _Method(tk.Toplevel):
    def __init__(self, d, manager, name, method):
        from . import sci_contracts
        from .tk_processing import _line
        super().__init__(d.root)
        t = self.t = d.text
        self.d, self.manager, self.name, self.method = d, manager, name, method
        self.snapshot, self.index = d.session.analysis, d.index
        self.stage = method not in sci_contracts.CONTRACTS
        self.proposal = self.events = self.preview = None
        self.stop = Event()
        self.bind("<Destroy>", lambda event: self.stop.set() if event.widget is self else None)
        self.bind("<Escape>", lambda _: self.destroy())
        spec = manager.host.details[name]
        self.title(spec["title"] + " · Ablate")
        box = ttk.Frame(self, padding=14)
        box.pack(fill="both", expand=True)
        ttk.Label(box, text=spec["title"] + "   " + manager.host.pins[name].version,
                  style="Head.TLabel", wraplength=560).pack(anchor="w")
        ttk.Label(box, text=spec["description"], wraplength=560).pack(anchor="w", pady=6)
        scope = spec.get("manifest", {}).get("scope")
        batch = scope in sci_contracts.BATCH
        if batch:
            self.channels = list(dict.fromkeys(k for tr in self.snapshot.raw["traces"] for k in tr["channels"]))
            self.target = t("Вся серия", "Entire series")
        else:
            self.channels = list(self.snapshot.trace(d.index)["channels"])
            self.target = f"№{d.index+1}   {self.snapshot.items[d.index]['name']}"
        scope = scope or ("trace" if method == "despike" else "background")
        label = manager.schema["features"]["data."+scope]["label"] if d.lang == "ru" else scope
        ttk.Label(box, text=self.target+"    ·    "+label, wraplength=560).pack(anchor="w")
        area = _line(box)
        self.list = tk.Listbox(area, height=min(len(self.channels), 10), exportselection=False,
                               selectmode="browse" if self.stage else "extended")
        bar = ttk.Scrollbar(area, command=self.list.yview)
        bar.pack(side="right", fill="y")
        self.list.configure(yscrollcommand=bar.set)
        self.list.pack(fill="both", expand=True)
        visible = d.channels.selection()
        for i, key in enumerate(self.channels):
            self.list.insert("end", isotope(key))
            if key in visible and (not self.stage or not self.list.curselection()):
                self.list.selection_set(i)
        self.list.bind("<<ListboxSelect>>", lambda _: self.reset())
        self.note = tk.StringVar(self)
        ttk.Label(box, textvariable=self.note, wraplength=550).pack(anchor="w", pady=5)
        row = _line(box)
        if not self.stage:
            ttk.Button(row, text=t("Все", "All"), command=self.all).pack(side="left", padx=3)
        self.run = ttk.Button(row, text=t("Рассчитать", "Calculate"), style="Open.TButton",
                              command=lambda: _guard(d, self.calculate))
        self.run.pack(side="left", padx=3)
        self.save = ttk.Button(row, text=t("Экспорт…", "Export…"), command=lambda: _guard(d, self.export))
        self.save.pack(side="left", padx=3)
        self.commit = ttk.Button(row, text=t("Применить…", "Apply…"), command=lambda: _guard(d, self.apply))
        if self.stage or method == "intervals":
            self.commit.pack(side="left", padx=3)
        ttk.Button(row, text=t("Закрыть", "Close"), command=self.destroy).pack(side="right", padx=3)
        self.reset()

    def all(self):
        if self.events is None:
            self.reset()
            self.list.selection_set(0, "end")

    def reset(self):
        self.proposal = None
        self.commit.configure(state="disabled")
        self.save.configure(state="disabled")
        self.note.set(self.t("Выберите каналы для предпросмотра.", "Select channels for preview."))

    def authorize(self, *permissions):
        from . import pipeline, sci_analysis
        require(self.d.session.analysis is self.snapshot and self.d.index == self.index,
                self.t("Проект или измерение изменились. Откройте плагин снова.",
                       "The project or measurement changed. Reopen this plugin."))
        _check(self.manager, self.name, self.method, *permissions)
        if self.proposal is not None:
            if self.stage:
                pipeline.authorize(self.manager, self.proposal, "ui.menu", *permissions)
                obj = self.manager.host.scientific.get(self.name)
                if obj:
                    prior = self.proposal["stages"][self.method]["provenance"]["parameters"]
                    require(self.manager.host.store.parameters(obj) == prior,
                            self.t("Параметры изменились.", "Parameters changed."))
            else:
                sci_analysis.authorize(self.manager, self.proposal, self.snapshot, "ui.menu", *permissions)

    def calculate(self):
        if self.events is not None:
            return
        self.reset()
        self.authorize()
        self.selected = [self.channels[i] for i in self.list.curselection()]
        require(self.selected and (not self.stage or len(self.selected) == 1),
                self.t("Выберите канал.", "Choose a channel."))
        self.list.configure(state="disabled")
        self.run.configure(state="disabled")
        self.note.set(self.t("Идёт расчёт…", "Calculating…"))
        self.events = SimpleQueue()
        Thread(target=_worker, args=(self.manager, self.name, self.method, self.snapshot, self.index,
                                      self.selected, self.events, self.stop), daemon=True).start()
        self.after(80, self.poll)

    def poll(self):
        try:
            kind, value = self.events.get_nowait()
        except Empty:
            self.after(80, self.poll)
            return
        if kind == "consent":
            url, n, size, params, digest, answer = value
            approved = False
            try:
                self.authorize()
                prompt = self.t("Отправить время и CPS выбранного канала один раз?",
                                "Send time and CPS for this channel once?")
                approved = messagebox.askyesno(self.name, f"{prompt}\n{url}\n{self.target} · {isotope(self.selected[0])}"
                    f"\n{n} · {size} bytes\n{params}\nSHA-256 {digest}", parent=self, default="no")
                self.authorize()
            except (ValueError, KeyError, OSError):
                approved = False
            answer.put(approved)
            self.after(80, self.poll)
            return
        self.events = None
        self.list.configure(state="normal")
        self.run.configure(state="normal")
        if kind == "error":
            self.note.set(value)
            return
        self.proposal = value
        try:
            self.authorize()
            self.present()
        except (ValueError, KeyError, OSError) as exc:
            self.reset()
            self.note.set(str(exc))

    def present(self):
        from .sci_contracts import KINDS
        from .tk_results import table
        t = self.t
        if self.stage:
            before, after = self.proposal["stats"]
            notes = t("Чистый сигнал, CPS", "Net, CPS") + f"   {before['net']:.6g} → {after['net']:.6g}"
            rows = [[t("Время, с", "Time, s"), t("Исходный", "Raw"), t("До", "Before"),
                     t("После", "After"), t("Фон", "Background")], *self.proposal["rows"]]
        else:
            notes = "  ·  ".join(self.proposal.meta["diagnostics"])[:500]
            rows = self.proposal.rows
            if self.method == "overlap":
                notes = t("Совпадение m/z не доказывает помеху. Сигнал не изменён.",
                          "Matching m/z alone does not establish interference. No signal was changed.")
                rows = [[t("Канал", "Channel"), t("Помеха", "Type"), t("Ион", "Ion"),
                         t("Монитор", "Monitor"), t("Выбран", "Selected")]]
                for risk in self.proposal.result:
                    monitor = risk["monitor"]
                    kind = KINDS[risk["kind"]] if self.d.lang == "ru" else risk["kind"]
                    rows.append([isotope(risk["channel"]), kind, species(risk["species"]),
                                 isotope(monitor) or "—", "✓" if monitor in self.selected else "—"])
            else:
                rows = [[channels(k) for k in rows[0]], *rows[1:]]
        caption = self.target + "  ·  " + ", ".join(map(isotope, self.selected))[:120]
        self.note.set(caption + "   " + notes)
        proposal = self.proposal
        def compare(row):
            return _guard(self.d, lambda: self.compare(proposal, row))
        def ion_details(i):
            from .notation import ion_hint
            risk = proposal.result[i]
            return isotope(risk["channel"]) + "   ←   " + ion_hint(risk["species"], self.d.lang)
        self.preview = table(self.d, self.name, rows, note=self.note.get(), export=False,
                             details=ion_details if self.method == "overlap" else None,
                             activate=compare if self.method == "overlap" else None)
        if self.method == "overlap" and proposal.result:
            from . import gases
            from .tk_processing import _Choice
            tree = self.preview.tree
            options = gases.filters(self.snapshot.settings)
            if options:
                preview = self.preview
                ttk.Label(preview.tools, text=t("Газы серии", "Series gases")).pack(side="left")
                gas = _Choice(preview.tools, {"": t("Все ионы", "All ions"), **options}, "", 12)
                preview.row_filter = lambda i: gases.matches(proposal.result[i]["species"], gas.key())
                gas.bind("<<ComboboxSelected>>", preview.refresh)
            ttk.Button(self.preview.tools, text=t("Вычесть вклад…", "Compare contribution…"),
                       command=lambda: tree.selection() and compare(int(tree.selection()[0]))).pack(side="right")
        for button, right in ((self.commit, "project.apply"), (self.save, "export.csv")):
            if self.manager.center.allowed(self.name, right):
                button.configure(state="normal")

    def compare(self, proposal, row):
        self.authorize()
        require(proposal is self.proposal and not self.stop.is_set(),
                self.t("Повторите расчёт.", "Run the analysis again."))
        return _Contribution(self, proposal, proposal.result[row])

    def apply(self):
        from . import pipeline, sci_analysis
        if self.proposal is None or not (self.stage or self.method == "intervals"):
            return
        self.authorize("project.apply")
        t = self.t
        prompt = t("Заменить интервалы?", "Replace the integration intervals?")
        if self.stage:
            prompt = t("Применить расчёт к каналу? Предыдущие этапы плагинов этого канала будут заменены.",
                       "Apply to the channel? This replaces previous plugin stages for this channel.")
        if not messagebox.askyesno(self.name, prompt+"\n"+self.target+" · "+", ".join(map(isotope, self.selected)),
                                   parent=self, default="no"):
            return
        self.authorize("project.apply")
        if self.stage:
            pipeline.apply(self.manager, self.d.session, self.proposal)
        else:
            sci_analysis.apply_intervals(self.manager, self.proposal, self.d.session)
        self.d.refresh()
        self.destroy()

    def export(self):
        from . import sci_analysis
        from .export import csv_bytes
        from .tk_shell import _write
        if self.proposal is None:
            return
        self.authorize("export.csv")
        path = self.d.target(".csv" if self.stage else ".zip")
        if path:
            self.authorize("export.csv")
            if self.stage:
                payload = csv_bytes([["time_s", "raw_cps", "before_cps", "after_cps", "background_cps"],
                                     *self.proposal["rows"]])
            else:
                payload = sci_analysis.archive(self.manager, self.proposal, self.snapshot,
                                               self.t("Предварительные результаты", "Preliminary results"))
            _write(path, payload)
            self.note.set(str(path))


class _Contribution(tk.Toplevel):
    """The host compares signals locally. The mass lookup never receives CPS."""
    def __init__(self, owner, proposal, risk):
        from .tk_processing import _Choice, _field, _line
        super().__init__(owner.preview)
        self.owner, self.proposal, self.risk = owner, proposal, risk
        t = owner.t
        target = risk["channel"]
        self.title(t("Вычитание помехи", "Interference comparison"))
        self.bind("<Escape>", lambda _: self.destroy())
        body = ttk.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        self.caption = f"{owner.target}   ·   {isotope(target)}   ·   {species(risk['species'])}"
        ttk.Label(body, text=self.caption, style="Head.TLabel").pack(anchor="w")
        ttk.Label(body, text=t("Только предпросмотр. Из чистого сигнала вычитается сигнал монитора × k.",
                               "Preview only. Subtract the monitor signal × k from the net signal."), wraplength=480
                  ).pack(anchor="w", pady=6)
        row = _line(body)
        ttk.Label(row, text=t("Монитор", "Monitor")).pack(side="left")
        choices = {"": t("Выберите канал", "Choose channel")}
        choices.update({c: isotope(c) for c in owner.channels if c != target})
        self.monitor = _Choice(row, choices, risk["monitor"] if risk["monitor"] in choices else "")
        ttk.Label(row, text="k").pack(side="left")
        self.factor = _field(row)
        row = _line(body)
        ttk.Label(row, text=t("Источник k", "Source of k")).pack(side="left")
        self.source = _field(row, width=36)
        ttk.Button(body, text=t("Сравнить", "Compare"), style="Open.TButton",
                   command=lambda: _guard(owner.d, self.calculate)).pack(anchor="e", pady=(8, 0))

    def check(self, *permissions):
        self.owner.authorize(*permissions)
        require(self.owner.proposal is self.proposal and not self.owner.stop.is_set(),
                self.owner.t("Повторите расчёт.", "Run the analysis again."))

    def calculate(self):
        from . import overlap
        from .tk_processing import _number
        from .tk_results import table
        self.check()
        owner, t = self.owner, self.owner.t
        monitor, k, source = self.monitor.key(), _number(self.factor.get()), self.source.get()
        result = overlap.preview(owner.snapshot, owner.index, self.risk, monitor, k, source)
        header = [t("Время, с", "Time, s"), t("До", "Before"), isotope(monitor), t("Вклад", "Contribution"),
                  t("После", "After")]
        fields = ("time_s", "original", "monitor", "contribution", "corrected")
        rows = [header, *zip(*(result[field] for field in fields), strict=True)]
        preview = table(owner.d, self.caption, rows, note=f"CPS   ·   k = {k}   ·   {source}", export=False)
        if owner.manager.center.allowed(owner.name, "export.csv"):
            ttk.Button(preview.tools, text="ZIP…", command=lambda: _guard(owner.d, lambda: self.export(result))
                       ).pack(side="right")
        return preview

    def export(self, result):
        from .overlap import archive
        from .tk_shell import _write
        self.check("export.csv")
        path = self.owner.d.target(".zip")
        if path:
            self.check("export.csv")
            _write(path, archive(result))
