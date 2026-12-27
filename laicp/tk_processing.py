"""Reversible processing commands for the Tk desktop, backed by the common Shell."""
from math import isfinite
import tkinter as tk
from tkinter import ttk

from . import ui_processing
from .ui_preview import PreviewQueue
from .integration import _nearest
from .notation import isotope
from .series import (COUNT_POOLS, DEFAULT_COUNT_POOL, DEFAULT_DESPIKE_THRESHOLD,
                     DESPIKE_THRESHOLDS, require)
from .shell import KINDS, ROLES, Shell, period_options


def _number(value, optional=False):
    value = value.strip().replace(",", ".")
    if not value and optional:
        return None
    result = float(value)
    require(isfinite(result), "Введите конечное число.")
    return result


def _fmt(value):
    if value is None:
        return "—"
    return f"{value:.6g}" if isinstance(value, float) else str(value)


def select_measurement(d, index):
    """Reveal a result, region or guide target, preserving filters when possible."""
    d.contract.dispatch("select_measurement", index=index)
    key = str(index)
    d.index = index
    if not d.samples.exists(key):
        from .tk_navigation import reset
        reset(d)
    d.refresh()
    d.samples.selection_set(key)
    d.samples.focus(key)
    d.samples.see(key)


def _line(parent):
    frame = ttk.Frame(parent)
    frame.pack(fill="x", pady=4)
    return frame


def _field(parent, value=None, width=12):
    variable = tk.StringVar(parent, "" if value is None else str(value))
    ttk.Entry(parent, textvariable=variable, width=width).pack(side="left", padx=3)
    return variable


class _Choice(ttk.Combobox):
    def __init__(self, parent, options, initial, width=18):
        self.keys_by_index = tuple(options)
        super().__init__(parent, values=list(options.values()), state="readonly", width=width)
        self.pack(side="left", padx=(4, 10))
        self.choose(initial)

    def choose(self, value):
        self.current(self.keys_by_index.index(value))

    def key(self):
        return self.keys_by_index[self.current()]


def _table(parent, headers, height=10):
    box = ttk.Frame(parent)
    box.pack(fill="both", expand=True, pady=5)
    box.columnconfigure(0, weight=1)
    box.rowconfigure(0, weight=1)
    ids = list(range(len(headers)))
    tree = ttk.Treeview(box, show="headings", columns=ids, height=height)
    for i, (title, width) in enumerate(headers):
        tree.heading(i, text=title, anchor="w")
        tree.column(i, width=width, minwidth=54, anchor="w")
    bar = ttk.Scrollbar(box, command=tree.yview)
    scroll = ttk.Scrollbar(box, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=bar.set, xscrollcommand=scroll.set)
    tree.grid(row=0, column=0, sticky="nsew")
    bar.grid(row=0, column=1, sticky="ns")
    scroll.grid(row=1, column=0, sticky="ew")
    return tree


class _Dialog(tk.Toplevel):
    def __init__(self, desktop, title, *, single=False, parent=None, index=None):
        self.d, self.session, self.t = desktop, desktop.session, desktop.text
        self.contract = desktop.contract
        self.i = desktop.index if index is None else index
        self.session.check_index(self.i)
        self.shell = Shell(self.session)
        super().__init__(parent or desktop.root)
        self.transient(parent or desktop.root)
        self.title(title + " · Ablate")
        self.body = ttk.Frame(self, padding=(14, 12))
        self.body.pack(fill="both", expand=True)
        self.note = tk.StringVar(self)
        if single:
            title += f"   ·   №{self.i+1}  {self.item['name']}"
        ttk.Label(self.body, text=title, style="Head.TLabel", wraplength=700).pack(anchor="w", pady=(0, 5))

    @property
    def item(self):
        return self.session.analysis.items[self.i]

    def build(self, width, *, dismiss=("Закрыть", "Close")):
        # Reserve space for the actions before giving the table any remaining height.
        first = self.body.winfo_children()[0]
        actions = ttk.Frame(self.body)
        actions.pack(fill="x", side="bottom", before=first, pady=4)
        ttk.Label(self.body, textvariable=self.note, wraplength=width-45).pack(
            anchor="w", side="bottom", before=first, pady=4)
        ttk.Button(actions, text=self.t(*dismiss), command=self.destroy).pack(side="right")
        self.bind("<Escape>", lambda _: self.destroy())
        self.update_idletasks()
        self.geometry(f"{min(max(width, self.winfo_reqwidth()), self.winfo_screenwidth()-40)}x"
                      f"{min(self.winfo_reqheight()+24, self.winfo_screenheight()-90)}")
        self.grab_set()
        return actions

    def button(self, row, text, action, primary=False):
        b = ttk.Button(row, text=text, style="Open.TButton" if primary else "TButton",
                       command=lambda: self.run(action))
        b.pack(side="left", padx=(0, 6))
        return b

    def run(self, action):
        try:
            require(self.session is self.d.session, self.t("Проект изменился.", "Project changed."))
            self.note.set("")
            action()
        except (ValueError, OSError, ArithmeticError) as error:
            self.note.set(str(error))

    def done(self):
        self.d.refresh()
        self.destroy()

    def models(self):
        t = self.t
        row = _line(self.body)
        config = self.session.analysis.settings.get("drift", {})
        names = {"local": t("В своём окне", "Local window"), "linear": t("Линейный тренд", "Linear trend"),
                 "series": t("Между окнами одного типа", "Windows of the same type"),
                 "robust": t("Устойчивый по серии", "Robust across series"),
                 "poisson": t("Редкий счёт · Пуассон", "Low counts · Poisson")}
        ttk.Label(row, text=t("Фон всей серии", "Series background")).pack(side="left")
        self.model = _Choice(row, names, config.get("background", "local"), 28)
        ttk.Label(row, text=t("Окон для Пуассона", "Poisson windows")).pack(side="left")
        self.pool = _Choice(row, {k: str(k) if k else t("Все", "All") for k in COUNT_POOLS},
                            config.get("pool", DEFAULT_COUNT_POOL), 7)
        self.model.bind("<<ComboboxSelected>>", self.sync_pool)
        self.sync_pool()

    def sync_pool(self, *_):
        self.pool.configure(state="readonly" if self.model.key() == "poisson" else "disabled")

    def pool_args(self):
        return {"pool": self.pool.key()} if self.model.key() == "poisson" else {}

    def roles(self):
        return ROLES if self.d.lang == "ru" else {"sample": "Sample", "reference": "Standard", "blank": "Blank"}

    def kinds(self):
        return KINDS if self.d.lang == "ru" else {"spot": "Spot", "profile": "Profile"}


def _gas_fields(body, settings, t):
    from . import gases
    boxes = {}
    for key, names in gases.FIELDS.items():
        row = _line(body)
        ttk.Label(row, text=t(*names), width=25).pack(side="left")
        options = gases.choices(key, t("Не указан", "Not specified"))
        boxes[key] = _Choice(row, options, settings.get("gases", {}).get(key, ""))
    return boxes


def import_options(d, count, *, archive=False):
    from . import ui_import
    t = d.text
    win = tk.Toplevel(d.root)
    win.title(t(*ui_import.TEXT["title"]))
    if d.root.winfo_viewable():
        win.transient(d.root)
    body = ttk.Frame(win, padding=16)
    body.pack(fill="both", expand=True)
    ttk.Label(body, text=t(*ui_import.TEXT["count"]) + f" · {count}", style="Head.TLabel").pack(anchor="w")
    ttk.Label(body, text=t(*ui_import.TEXT["iolite" if archive else "tables"]),
              wraplength=410).pack(anchor="w", pady=6)

    def field(key):
        row = _line(body)
        ttk.Label(row, text=t(*ui_import.TEXT[key]), width=24).pack(side="left")
        return row

    kind = _Choice(field("kind"), {key: t(*label) for key, label in ui_import.KINDS.items()}, "auto", width=23)
    background = None if archive else _Choice(
        field("background"), {key: t(*label) for key, label in ui_import.BACKGROUND_MODELS.items()}, "local", width=23)
    laser = _field(field("laser"), width=25)
    speed_row = field("speed")
    speed = _field(speed_row, width=25)
    speed_entry = speed_row.winfo_children()[-1]
    kind.bind("<<ComboboxSelected>>", lambda _: speed_entry.configure(state="disabled" if kind.key() == "spot" else "normal"))
    boxes = _gas_fields(body, {}, t)
    ttk.Label(body, text=t(*ui_import.TEXT["gases"]),
              wraplength=410).pack(anchor="w", pady=6)
    result = {}
    error = tk.StringVar(win)
    ttk.Label(body, textvariable=error, wraplength=410).pack(anchor="w")

    def submit(*_):
        try:
            result.update(ui_import.options(kind.key(), laser.get(), speed.get(),
                                           {key: box.key() for key, box in boxes.items()},
                                           background=background.key() if background else None))
        except ValueError as exc:
            error.set(str(exc))
        else:
            win.destroy()

    buttons = _line(body)
    ttk.Button(buttons, text=t(*ui_import.TEXT["submit"]), command=submit, style="Open.TButton").pack(side="right")
    ttk.Button(buttons, text=t(*ui_import.TEXT["cancel"]), command=win.destroy).pack(side="right", padx=8)
    win.bind("<Escape>", lambda _: win.destroy())
    win.bind("<Return>", submit)
    win.grab_set()
    win.wait_window()
    return result or None


class _Parameters(_Dialog):
    def __init__(self, d):
        t = d.text
        super().__init__(d, t("Параметры измерения", "Measurement settings"), single=True)
        s = self.item
        trace = self.session.analysis.trace(self.i)
        meta = trace.get("metadata", {})
        details = (trace["source"], meta.get("instrument"), meta.get("acquired"))
        ttk.Label(self.body, text="   ·   ".join(filter(None, details)), wraplength=460).pack(anchor="w")
        row = _line(self.body)
        self.kind = _Choice(row, self.kinds(), s["kind"])
        self.role = _Choice(row, self.roles(), s.get("role", "sample"))
        row = _line(self.body)
        ttk.Label(row, text=t("Частота лазера, Гц", "Laser frequency, Hz"), width=25).pack(side="left")
        self.laser = _field(row, s["laser"])
        speed = _line(self.body)
        ttk.Label(speed, text=t("Скорость, мкм/с", "Speed, µm/s"), width=25).pack(side="left")
        self.speed = _field(speed, s["speed"])
        self.speed_entry = speed.winfo_children()[-1]
        ttk.Label(self.body, text=t("Газы всей серии · поиск наложений",
                                    "Gases for the entire series · overlap screening")).pack(anchor="w", pady=(8, 0))
        info = self.contract.dispatch("measurement_info", index=self.i)
        self.gas_boxes = _gas_fields(self.body, {"gases": info["gases"]}, t)
        self.kind.bind("<<ComboboxSelected>>", self.sync)
        self.same = tk.BooleanVar(self)
        self.same_box = ttk.Checkbutton(self.body, variable=self.same)
        self.same_box.pack(anchor="w")
        ttk.Label(self.body, text=t("Включая стандарты, кроме холостых проб.",
                                     "Includes reference materials and excludes blanks.")).pack(anchor="w")
        self.sync()
        self.button(self.build(500, dismiss=("Отмена", "Cancel")), t("Применить", "Apply"), self.apply, True)
        self.bind("<Return>", lambda _: self.run(self.apply))

    def sync(self, *_):
        profile = self.kind.key() == "profile"
        self.speed_entry.configure(state="normal" if profile else "disabled")
        self.same_box.configure(text=self.t("Применить частоту и скорость ко всем профилям",
                                               "Apply frequency and speed to all profiles") if profile else
                                      self.t("Применить частоту ко всем точкам", "Apply frequency to all spots"))

    def apply(self):
        speed = _number(self.speed.get(), True) if self.kind.key() == "profile" else self.item["speed"]
        self.contract.dispatch("configure_measurement", index=self.i, kind=self.kind.key(), role=self.role.key(),
                               laser=_number(self.laser.get(), True), speed=speed, same_kind=self.same.get(),
                               gases={key: box.key() for key, box in self.gas_boxes.items()})
        self.done()


class TkPreview(PreviewQueue):
    """Processing jobs use Worker, which releases its own grants after cancellation."""
    def __init__(self, owner, priority="interactive", delay=30):
        super().__init__(priority=priority)
        self.delay = delay
        self.owner, self.timer = owner, None
        owner.bind("<Destroy>", self.destroy, add="+")

    def arm(self):
        if self.timer is not None:
            self.owner.after_cancel(self.timer)
        if not self.disposed:
            self.timer = self.owner.after(self.delay, self.tick)

    def tick(self):
        self.timer = None
        self.poll()
        if self.busy:
            self.arm()

    def destroy(self, event):
        if event.widget is self.owner:
            if self.timer is not None:
                self.owner.after_cancel(self.timer)
            self.cancel()
            self.disposed = True
            self.close()


class _Processing(_Dialog):
    def __init__(self, d):
        t = d.text
        super().__init__(d, t("Обработка", "Processing"), single=True)
        s = self.item
        self.models()
        row = _line(self.body)
        ttk.Label(row, text=t("В окне", "Window")).pack(side="left")
        self.bg = _Choice(row, {"mean": t("Среднее", "Mean"), "median": t("Медиана", "Median"),
                                "off": t("Без вычитания", "No subtraction")}, s.get("background", "mean"))
        ttk.Label(row, text=t("Применить к", "Apply to")).pack(side="left")
        self.scope = _Choice(row, {"one": t("Текущая запись", "This measurement"),
                                   "same": t("Все этого типа", "All of this type"),
                                   "all": t("Вся серия", "Entire series")}, "one", 20)
        row = _line(self.body)
        self.spikes = tk.BooleanVar(self, s.get("despike", False))
        ttk.Checkbutton(row, variable=self.spikes, text=t("Фильтр Хампеля", "Hampel filter")).pack(side="left")
        self.threshold = _Choice(row, {k: str(k) for k in DESPIKE_THRESHOLDS},
                                 s.get("despike_threshold", DEFAULT_DESPIKE_THRESHOLD), 5)
        ttk.Label(row, text=t("Усреднение профиля", "Profile averaging")).pack(side="left")
        widths = period_options(s, self.session.analysis.trace(self.i))
        choices = {0: t("Без усреднения", "No averaging")}
        for n, width in widths.items():
            choices[n] = t(f"{n} пер. · {width} отсч.", f"{n} periods · {width} readings")
        periods = s.get("periods", 0)
        choices.setdefault(periods, t(f"{periods} пер.", f"{periods} periods"))
        self.periods = _Choice(row, choices, periods, 22)
        ttk.Label(self.body, text=t("Модель фона меняется для всей серии. Для усреднения задайте частоту лазера.",
                      "The background model applies to the series. Averaging needs a laser frequency.")).pack(anchor="w")
        self.table = _table(self.body, [(t("Канал", "Channel"), 80), (t("Фон до", "BG before"), 92),
            (t("Фон после", "BG after"), 95), (t("Чистый до", "Net before"), 110),
            (t("После", "Net after"), 96), ("2SE, CPS", 92), ("RSD, %", 80),
            (t("Заменено", "Replaced"), 90), (t("Статус", "Status"), 160)])
        row = _line(self.body)
        ttk.Label(row, text=t("По выбранным каналам этой записи", "Selected channels of this measurement")).pack(side="left")
        self.local = _Choice(row, {None: t("Вернуть общий фон", "Restore series method"),
                                  "mean": t("Местное среднее", "Local mean"), "median": t("Медиана", "Median"),
                                  "linear": t("Линейный тренд", "Linear trend")}, "mean", 23)
        self.button(row, t("Применить к каналам", "Apply to channels"), lambda: self.compute("local", True))
        row = self.build(930)
        self.button(row, t("Предпросмотр", "Preview"), lambda: self.compute("all"))
        self.button(row, t("Только фон", "Background only"), lambda: self.compute("bg", True))
        self.button(row, t("Применить всё", "Apply all"), lambda: self.compute("all", True), True)
        self.queue = TkPreview(self)
        self.show(self.session.analysis.results(self.i))

    def show(self, rows):
        prior = self.session.analysis.results(self.i)
        chosen = self.table.selection() or self.d.channels.selection()
        self.table.delete(*self.table.get_children())
        for key, row in rows.items():
            before = prior[key]
            values = [isotope(key), before["bg"], row["bg"], before["net"], row["net"], row.get("two_se"),
                      row.get("rsd"), row.get("replaced"), row.get("background_warning") or row.get("status", "")]
            self.table.insert("", "end", iid=key, values=list(map(_fmt, values)))
        self.table.selection_set([key for key in chosen if key in rows])

    def compute(self, mode, commit=False):
        if mode == "local":
            draft = self.contract.local_background_draft(self.i, self.table.selection(), self.local.key())
        else:
            scope = self.scope.key()
            targets = ([i for i, item in enumerate(self.session.analysis.items) if item.get("role") != "blank"]
                       if scope == "all" else None)
            draft = ui_processing.request(
                self.contract, self.i, self.bg.key(), self.model.key(), self.pool.key(),
                targets=targets, same_kind=scope == "same", background_only=mode == "bg",
                spikes=self.spikes.get(), threshold=self.threshold.key(), periods=self.periods.key())
        self.note.set(self.t("Расчёт…", "Calculating…"))
        self.queue.processing(self.d, draft, lambda r: self.run(lambda: self.finish(draft, commit, r)))

    def finish(self, draft, commit, result):
        if result.exception() is not None:
            self.note.set(str(result.exception()))
            return
        if commit:
            self.contract.commit_processing(draft)
            self.done()
        else:
            self.show(result.result())
            self.note.set(self.t("Предпросмотр, записей", "Preview, measurements") + f" · {len(draft.targets)}")


class _Drift(_Dialog):
    def __init__(self, d):
        from . import downhole
        t = d.text
        super().__init__(d, t("Коррекция дрейфа", "Drift correction"))
        self.models()
        config = self.session.analysis.settings.get("drift", {})
        report = self.contract.dispatch("preview_drift", config=config)
        row = _line(self.body)
        self.controls = {}
        for kind, title in self.kinds().items():
            selected = config.get(kind, "")
            options = {"": t("Без поправки", "No correction")}
            options.update({name: f"{name} · {n}" for name, n in report["groups"][kind].items() if n >= 2})
            options.setdefault(selected, selected + " · 0")
            ttk.Label(row, text=title).pack(side="left")
            self.controls[kind] = _Choice(row, options, selected, 25)
        ttk.Label(self.body, text=t("Для коррекции чувствительности нужны повторы одного эталона.",
                                     "Sensitivity correction requires repeats of the same standard.")).pack(anchor="w")
        row = _line(self.body)
        self.level = tk.BooleanVar(self, config.get("level_spots", False))
        self.downhole = tk.BooleanVar(self, config.get("downhole", False))
        ttk.Checkbutton(row, variable=self.level, text=t("Выровнять наклон для точек", "Level spot signals"),
                        command=lambda: self.downhole.set(False) if self.level.get() else None).pack(side="left")
        df = ttk.Checkbutton(row, variable=self.downhole, text=t(*downhole.TITLE),
                             command=lambda: self.level.set(False) if self.downhole.get() else None)
        df._help_topic = "downhole"
        df.pack(side="left", padx=6)
        channels = {c: isotope(c) for c in report["rows"]}
        key = next((k for k in d.channels.selection() if k in channels), next(iter(channels), ""))
        self.channel = _Choice(row, channels or {"": "—"}, key, 10)
        self.channel.bind("<<ComboboxSelected>>", lambda _: self.run(self.preview))
        self.button(row, t("Предпросмотр", "Preview"), self.preview)
        ttk.Label(self.body, text=t(*downhole.TIP), wraplength=830).pack(anchor="w")
        self.table = _table(self.body, [(t("Измерение", "Measurement"), 150), (t("Фон до", "BG before"), 95),
            (t("Фон после", "BG after"), 95), (t("Чистый до", "Net before"), 100),
            (t("После", "Net after"), 95), (t("Коэф.", "Gain"), 78),
            (t("Фон, CPS/с", "BG, CPS/s"), 130), (t("Сигнал, CPS/с", "Signal, CPS/s"), 150),
            (t("Статус", "Status"), 150)], 12)
        self.button(self.build(1000), t("Применить", "Apply"), self.apply, True)
        self.show(report)

    def config(self):
        config = dict(background=self.model.key(), level_spots=self.level.get(), **self.pool_args(),
                      **{k: box.key() for k, box in self.controls.items()})
        if self.downhole.get():
            config["downhole"] = True
        return config

    def preview(self):
        self.show(self.contract.dispatch("preview_drift", config=self.config()))

    def show(self, report):
        self.table.delete(*self.table.get_children())
        for r in report["rows"].get(self.channel.key(), []):
            values = [f"№{r['index']+1}  {r['name']}", r["bg_local"], r["bg"], r["net_before"], r["net"],
                      r["gain"], _fmt(r["bg_slope"]) + " → " + _fmt(r["bg_after"]),
                      _fmt(r["signal_slope"]) + " → " + _fmt(r["signal_after"]), r["status"]]
            self.table.insert("", "end", values=list(map(_fmt, values)))
        self.note.set(self.t("Время измерений", "Acquisition time") if report["clock"]
                      else self.t("Время неизвестно. Использован порядок записей.", "Using measurement order."))

    def apply(self):
        self.contract.dispatch("apply_drift", config=self.config())
        self.done()


class _Regions(_Dialog):
    def __init__(self, d):
        t = d.text
        super().__init__(d, t("Области", "Regions"))
        row = _line(self.body)
        self.button(row, t("Все", "All"), lambda: self.table.selection_set(self.table.get_children()))
        for role, name in self.roles().items():
            self.button(row, name, lambda key=role: self.table.selection_set(
                [str(r["index"]) for r in self.rows if r["role"] == key]))
        self.lock = tk.BooleanVar(self, self.session.lock_intervals)
        ttk.Checkbutton(row, variable=self.lock, text=t("Защита принятых границ", "Lock accepted intervals"),
                        command=self.toggle).pack(side="right")
        self.table = _table(self.body, [(t("Измерение", "Measurement"), 165), (t("Роль", "Role"), 110),
            (t("Тип", "Type"), 85), (t("Фон, с", "BG, s"), 130), (t("Сигнал, с", "Signal, s"), 130),
            ("N", 55), (t("В сводке", "Included"), 85), (t("Маски", "Masks"), 72),
            (t("Стандарт", "Standard"), 130), (t("ВС, ppm", "IS, ppm"), 125)], 12)
        self.table.bind("<<TreeviewSelect>>", self.pick)
        self.table.bind("<Double-1>", lambda _: self.run(self.jump))
        ttk.Label(self.body, text=t("Выделите несколько строк с Ctrl или Shift. Время в секундах, от начала записи.",
                                    "Select rows with Ctrl or Shift. Time in seconds from the start of each record.")
                  ).pack(anchor="w")
        row = _line(self.body)
        self.fields = {}
        for key, name in (("bg", t("Фон", "Background")), ("signal", t("Сигнал", "Signal"))):
            ttk.Label(row, text=name).pack(side="left")
            self.fields[key] = [_field(row), _field(row)]
        self.button(row, t("Применить к выделенным", "Apply to selection"), self.apply, True)
        row = self.build(1070)
        self.button(row, t("Открыть", "Open"), self.jump)
        self.button(row, t("Авторазметка", "Auto mark"), self.auto)
        self.button(row, t("Включить", "Include"), lambda: self.include(True))
        self.button(row, t("Исключить", "Exclude"), lambda: self.include(False))
        self.button(row, t("Исключённые участки…", "Excluded ranges…"), self.masks)
        self.reload()

    def toggle(self):
        policy = self.contract.snapshot().changes["interval_policy"]
        self.contract.dispatch("set_interval_policy", protect=self.lock.get(), limit_spots=policy["limit_spots"])

    def indices(self):
        indices = [int(i) for i in self.table.selection()]
        require(indices, self.t("Выберите строки.", "Select rows."))
        return indices

    def one(self):
        selected = self.indices()
        require(len(selected) == 1, self.t("Выберите одну запись.", "Choose one measurement."))
        return selected[0]

    def jump(self):
        select_measurement(self.d, self.one())
        self.destroy()

    def reload(self):
        keep = self.table.selection() or (str(self.i),)
        self.rows = self.contract.dispatch("list_regions")
        self.table.delete(*self.table.get_children())
        for r in self.rows:
            i = r["index"]
            s = self.session.analysis.items[i]
            state = "—" if s.get("unmarked") else ("✓" if r["included"] else "×")
            pairs = [" – ".join(map(_fmt, r[key])) if r[key] else "—" for key in ("bg", "signal")]
            role = self.t("Образец сравнения", "Comparison sample") if s.get("comparison") else self.roles()[r["role"]]
            self.table.insert("", "end", iid=str(i), values=(f"№{i+1}  {r['name']}", role,
                              self.kinds()[r["kind"]], *pairs, r["count"], state,
                              len(s.get("masks", [])), r["external"], r["internal"]))
        self.table.selection_set(keep)
        self.table.see(keep[0])
        self.pick()

    def pick(self, *_):
        if len(self.table.selection()) != 1:
            return
        r = self.rows[self.one()]
        for key, entries in self.fields.items():
            for entry, value in zip(entries, r[key] or ["", ""]):
                entry.set(str(value))

    def auto(self):
        result = self.contract.auto_intervals(self.indices(), ask_spikes=lambda rows: self.d.ask_spikes(rows, self))
        self.update_table()
        self.note.set(self.t("Размечено", "Marked") + f" · {len(result['applied'])}    " +
                      self.t("Пропущено", "Skipped") + f" · {len(result['skipped'])}")

    def include(self, enabled):
        ids = self.indices()
        require(not enabled or all(self.contract.dispatch("measurement_info", index=i)["marked"] for i in ids),
                self.t("Сначала задайте фон и сигнал.", "Mark background and signal first."))
        self.contract.dispatch("set_included", indices=list(ids), enabled=enabled)
        self.update_table()

    def apply(self):
        ids = self.indices()
        require(all(self.rows[i]["role"] != "blank" for i in ids),
                self.t("Уберите из выделения холостые пробы.", "Deselect blanks first."))
        bounds = {k: [_number(entry.get()) for entry in pair] for k, pair in self.fields.items()
                  if any(entry.get().strip() for entry in pair)}
        if len(ids) == len(bounds) == 1:
            i = ids[0]
            key, (a, b) = next(iter(bounds.items()))
            self.contract.dispatch("create_measurement_window", index=i, key=key, begin=a, end=b)
        else:
            self.contract.dispatch("integrate_measurements", groups={"all": bounds}, kind="all", indices=list(ids))
        self.update_table()

    def update_table(self):
        self.d.refresh()
        self.reload()

    def masks(self):
        i = self.one()
        _editable(self.d, i)
        dialog = _Exclusions(self.d, index=i, parent=self)
        self.wait_window(dialog)
        self.grab_set()
        self.reload()


class _Exclusions(_Dialog):
    def __init__(self, d, pair=None, **options):
        t = d.text
        super().__init__(d, t("Исключения сигнала", "Signal exclusions"), single=True, **options)
        trace = self.session.analysis.trace(self.i)
        self.times = trace["time"]
        self.table = _table(self.body, [(t("Начало, с", "Start, s"), 100), (t("Конец, с", "End, s"), 100),
                                        (t("Каналы", "Channels"), 210), (t("Причина", "Reason"), 230)], 6)
        self.table.configure(selectmode="browse")
        self.table.bind("<<TreeviewSelect>>", self.pick)
        row = _line(self.body)
        ttk.Label(row, text=t("Участок, с", "Range, s")).pack(side="left")
        self.start, self.end = _field(row), _field(row)
        ttk.Label(row, text=t("Причина", "Reason")).pack(side="left")
        self.reason = _field(row, width=28)
        self.keys = list(trace["channels"])
        self.all = tk.BooleanVar(self, True)
        ttk.Checkbutton(self.body, variable=self.all, text=t("Все каналы", "All channels"),
                        command=self.sync).pack(anchor="w")
        box = _line(self.body)
        self.channels = tk.Listbox(box, selectmode="extended", exportselection=False, height=5, relief="flat")
        self.channels.insert("end", *map(isotope, self.keys))
        bar = ttk.Scrollbar(box, command=self.channels.yview)
        bar.pack(side="right", fill="y")
        self.channels.configure(yscrollcommand=bar.set)
        self.channels.pack(fill="both", expand=True)
        self.sync()
        row = self.build(680)
        self.button(row, t("Добавить", "Add"), lambda: self.save("add"), True)
        self.button(row, t("Изменить", "Edit"), lambda: self.save("edit"))
        self.button(row, t("Удалить", "Delete"), lambda: self.save("delete"))
        self.table.bind("<Delete>", lambda _: self.run(lambda: self.save("delete")))
        if pair:
            self.set_pair(*pair)
        self.reload()

    def sync(self):
        self.channels.configure(state="disabled" if self.all.get() else "normal")

    def set_pair(self, start, end):
        self.start.set(str(self.times[start]))
        self.end.set(str(self.times[end]))

    def reload(self):
        self.table.delete(*self.table.get_children())
        measurement = self.contract.dispatch("measurement_info", index=self.i)
        for j, mask in enumerate(measurement["exclusions"]):
            self.table.insert("", "end", iid=str(j), values=(
                _fmt(self.times[mask["start"]]), _fmt(self.times[mask["end"]]),
                ", ".join(map(isotope, mask["channels"])) or self.t("Все", "All"), mask["note"]))
        lo, hi = measurement["signal"]
        self.note.set(self.t("Сигнал, с", "Signal, s") + f"   {_fmt(self.times[lo])} – {_fmt(self.times[hi])}")

    def pick(self, *_):
        if not self.table.selection():
            return
        measurement = self.contract.dispatch("measurement_info", index=self.i)
        mask = measurement["exclusions"][int(self.table.selection()[0])]
        self.set_pair(mask["start"], mask["end"])
        self.reason.set(mask["note"])
        self.channels.configure(state="normal")
        self.channels.selection_clear(0, "end")
        for key in mask["channels"]:
            self.channels.selection_set(self.keys.index(key))
        self.all.set(not mask["channels"])
        self.sync()

    def save(self, op):
        measurement = self.contract.dispatch("measurement_info", index=self.i)
        masks = measurement["exclusions"]
        if op != "add":
            require(self.table.selection(), self.t("Выберите исключение.", "Select a range."))
            index = int(self.table.selection()[0])
        if op == "delete":
            masks.pop(index)
        else:
            a, b = _number(self.start.get()), _number(self.end.get())
            lo, hi = measurement["signal"]
            require(self.times[lo] <= a <= b <= self.times[hi],
                    self.t("Выберите участок внутри сигнала.", "Choose a range inside the signal."))
            selected = [] if self.all.get() else [self.keys[j] for j in self.channels.curselection()]
            require(self.all.get() or selected, self.t("Укажите каналы.", "Choose channels."))
            mask = dict(start=_nearest(self.times, a), end=_nearest(self.times, b),
                        channels=selected, note=self.reason.get().strip())
            if op == "add":
                masks.append(mask)
            else:
                masks[index] = mask
        self.contract.dispatch("set_exclusions", index=self.i, exclusions=masks)
        self.d.refresh()
        self.reload()


def _editable(desktop, index):
    desktop.session.check_index(index)
    item = desktop.session.analysis.items[index]
    require(not item.get("unmarked") and item.get("role") != "blank",
            desktop.text("Выберите запись с фоном и сигналом.", "Select a marked measurement."))


def processing(desktop):
    _editable(desktop, desktop.index)
    return _Processing(desktop)


def parameters(desktop):
    return _Parameters(desktop)


def drift(desktop):
    return _Drift(desktop)


def regions(desktop):
    return _Regions(desktop)


def exclusions(desktop, pair=None):
    _editable(desktop, desktop.index)
    return _Exclusions(desktop, pair)
