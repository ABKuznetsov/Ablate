"""Publication figures, PlotBook and Origin worksheets for the Tk shell."""
from functools import partial
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk

from . import folders, origin_export
from .export import SEPARABLE
from .file_io import export_stem, write_file
from .notation import isotope
from .presentation import PALETTE
from .shell import Shell
from .tk_calibration import _Dialog, _bar, _button, _panes, _select, _table
from .tk_chart import display_unit


def _available():
    supported = origin_export.available()
    return [k for k in ("ascii", "opju", "opj", "book") if k in supported]


def _article_file(session, index, channel, spec, label, package):
    if package:
        return Shell(session).publish(index, channel, spec, result_label=label, unit=spec["unit"])
    a = session.analysis
    periods = a.items[index].get("periods", 0)
    return a.batch("figure", index, channel, periods, figure=spec)[0]


def _choice(parent, title, labels, default):
    row = _bar(parent)
    ttk.Label(row, text=title, width=14).pack(side="left", padx=(0, 5))
    box = ttk.Combobox(row, state="readonly", values=list(labels.values()), width=24)
    box.current(list(labels).index(default))
    box.pack(side="left", fill="x", expand=True)
    return box


class _Export(_Dialog):
    def __init__(self, desktop, title, width, height, *, series=False):
        super().__init__(desktop, title, width=width, height=height)
        self.session = desktop.session
        self.a = self.session.analysis
        self.index = desktop.index
        self.item = self.a.items[self.index]
        self.unit = desktop.unit.get() if hasattr(desktop, "unit") else "ppm"
        self.current = list(self.a.trace(self.index)["channels"])
        self.every = list(dict.fromkeys(c for tr in self.a.raw["traces"] for c in tr["channels"]))
        self.shown = list(desktop.channels.selection())
        self.first = next((k for k in self.shown if k in self.current), self.current[0])
        self.label = (desktop.result_label() if hasattr(desktop, "result_label") else
                      self.t("Предварительные результаты", "Preliminary results"))
        title = (self.a.settings["name"] if series else self.item["name"]) + "   ·   " + display_unit(self.unit, desktop.lang) + "   ·   " + self.label
        if self.a.raw.get("demo"):
            title = self.t("Демо", "Demo") + "   ·   " + title
        ttk.Label(self.wrapper, text=title, wraplength=width-45, style="Head.TLabel").pack(fill="x", pady=(1, 8))
        self.job = self.poll = None
        self.progress = ttk.Progressbar(self.footer, mode="indeterminate", length=125)
        self.actions = ttk.Frame(self.footer)
        self.actions.pack(side="right")
        _button(self.footer, self.t("Отмена", "Cancel"), self.destroy)

    def plotbook_option(self):
        from .plotbook_export import OPEN
        self.open_after = tk.BooleanVar(self)
        ttk.Checkbutton(self.wrapper, variable=self.open_after, text=self.t(*OPEN)).pack(anchor="w", pady=4)

    def start(self, extension, produce=None, *, location="export", options=None):
        if self.job:
            return
        if hasattr(self.d, "confirm_export") and not self.d.confirm_export():
            return
        stem = export_stem(self.a.settings["name"], self.a.raw.get("demo"))
        folder = folders.last(location)
        if extension == ".pbf":
            from . import plotbook_export as pb
            name = pb.suggestion(folder, stem).name
        else:
            name = stem + ("-Origin" if location == "export" else "-Figure") + extension
        target = filedialog.asksaveasfilename(
            parent=self, title=self.title(), initialdir=str(folder),
            initialfile=name, defaultextension=extension,
            filetypes=[(extension[1:].upper(), "*" + extension)])
        if not target:
            return
        path = Path(target)
        if path.suffix.lower() != extension:
            self.error(self.t("Нужно расширение ", "Required extension ") + extension)
            return
        if self.a is not self.d.session.analysis:
            self.error(self.t("Откройте экспорт заново.", "Reopen the export dialog."))
            return
        if extension == ".pbf":
            try:
                path = pb.destination(path)
                produce = pb.task(self.a, self.session.history, path, self.index, options)
            except (OSError, ValueError) as exc:
                self.error(exc)
                return
        for button in self.actions.winfo_children():
            button.state(["disabled"])
        self.progress.pack(side="left", padx=12)
        self.progress.start()
        self.job = origin_export.exports.submit(produce)
        self.finish(path, location)

    def finish(self, path, location):
        if not self.job.done():
            self.poll = self.after(80, self.finish, path, location)
            return
        job, self.job, self.poll = self.job, None, None
        self.progress.stop()
        self.progress.pack_forget()
        for button in self.actions.winfo_children():
            button.state(["!disabled"])
        try:
            data = job.result()
            if self.a is not self.d.session.analysis:
                if path.suffix.lower() == ".pbf":
                    data.close()
                raise ValueError(self.t("Проект изменился. Повторите экспорт.", "Project changed. Repeat export."))
            if path.suffix.lower() == ".pbf":
                from .plotbook_export import save
                save(path, data)
            else:
                write_file(path, data)
        except Exception as exc:
            self.error(exc)
            return
        folders.remember(location, path)
        message = str(path)
        if path.suffix.lower() == ".pbf" and self.open_after.get():
            from . import plotbook_export as pb
            if not pb.open_saved(path):
                message = self.t(*pb.SAVED_ONLY) + " · " + message
        self.d.status.set(message)
        self.destroy()

    def destroy(self):
        if self.poll:
            self.after_cancel(self.poll)
        if self.job:
            self.job.cancel()
        super().destroy()


class _Publication(_Export):
    def __init__(self, d):
        t = d.text
        super().__init__(d, t("Рисунок для статьи", "Publication figure"), 820, 605)
        left, right = _panes(self.wrapper, 1, 3)
        self.channel_list = _table(left, [(t("Каналы · Ctrl / Shift", "Channels · Ctrl / Shift"), 178)], True)
        for key in self.every:
            self.channel_list.insert("", "end", iid=key, values=(isotope(key),))
        _select(self.channel_list, [self.first] if d.mode.get() == "trend" else self.shown or [self.first])
        _button(_bar(left), t("Как на графике", "Visible channels"),
                lambda: _select(self.channel_list, self.shown))
        ttk.Label(right, text=t("Заголовок", "Figure title")).pack(anchor="w")
        self.caption = ttk.Entry(right)
        self.caption.pack(fill="x", pady=(3, 10))
        self.options = dict(raw=t("Исходный сигнал", "Raw signal"),
                            timeline=t("Серия · исходный сигнал", "Series · raw signal"),
                            net=t("Чистый сигнал · профиль", "Net profile"),
                            ratio=t("Отношение к ВС · профиль", "Ratio to IS · profile"),
                            ppm=t("Концентрации · профиль", "Concentration profile"),
                            spots=t("Точки · чистый сигнал ± SD", "Spots · net signal ± SD"),
                            spots_ppm=t("Точки · концентрации", "Spots · concentration"),
                            trend=t("Тренд · фон и сигнал", "Trend · background and net"),
                            fft=t("Фурье", "Fourier"))
        if self.item.get("unmarked") or self.item.get("role") == "blank":
            for key in ("net", "ratio", "ppm"):
                del self.options[key]
        first = {"series": "timeline", "trend": "trend", "fft": "fft"}.get(d.mode.get(), d.stage_key)
        first = first if first in self.options else "raw"
        self.panels = []
        for n in range(3):
            values = self.options if not n else {"": "—", **self.options}
            box = _choice(right, t("Панель ", "Panel ") + str(n+1), values, first if not n else "")
            box.bind("<<ComboboxSelected>>", self.update_controls)
            self.panels.append((box, list(values)))
        self.width = _choice(right, t("Ширина", "Width"), {k: f"{k} mm" for k in (85, 120, 180)}, 180)
        self.language = _choice(right, t("Подписи", "Labels"), {"ru": "Русский", "en": "English"}, d.lang)
        self.fft = _choice(right, t("Канал БПФ", "FFT channel"),
                           {k: isotope(k) for k in self.current}, self.first)
        row = _bar(right)
        self.log = tk.BooleanVar(self, d.log.get())
        self.split = tk.BooleanVar(self)
        self.distance = tk.BooleanVar(self, bool(self.item.get("speed")))
        ttk.Checkbutton(row, text="Log Y", variable=self.log).pack(side="left")
        self.by_channel = ttk.Checkbutton(row, variable=self.split, text=t("По каналам", "Separate channels"),
                                          command=self.update_controls)
        self.by_channel.pack(side="left", padx=9)
        self.path_box = ttk.Checkbutton(row, variable=self.distance, text=t("Расстояние, мкм", "Distance, µm"))
        self.path_box.pack(side="left")
        self.description = ttk.Label(right, wraplength=420, justify="left")
        self.description.pack(fill="x", pady=(6, 2))
        ttk.Label(self.wrapper, text=t("В ZIP войдут SVG, таблицы, проект ACF и история расчёта.",
                                       "The ZIP includes the SVG, tables, ACF project and calculation history.")
                  ).pack(anchor="w")
        _button(self.actions, t("Сохранить SVG…", "Save SVG…"), self.save)
        _button(self.actions, t("Пакет ZIP…", "ZIP package…"), lambda: self.save(True))
        self.update_controls()

    def modes(self):
        return [keys[box.current()] for box, keys in self.panels if keys[box.current()]]

    def update_controls(self, *_):
        modes = self.modes()
        split_allowed = len(modes) == 1 and modes[0] in SEPARABLE
        if not split_allowed:
            self.split.set(False)
        self.by_channel.state(["!disabled" if split_allowed else "disabled"])
        profile = bool(set(modes) & {"net", "ratio", "ppm"})
        self.path_box.state(["!disabled" if self.item.get("speed") and profile else "disabled"])
        self.fft.configure(state="readonly" if "fft" in modes else "disabled")
        if "trend" in modes:
            hint = self.t("Тренд занимает две панели. Выберите один канал.",
                          "Trend uses two panels. Choose one channel.")
        elif modes == ["fft"]:
            hint = self.t("Для спектра выберите канал БПФ.", "Choose the FFT channel for the spectrum.")
        elif self.split.get():
            hint = self.t("До трёх каналов с общей осью X.", "Up to three channels with a shared X axis.")
        else:
            hint = self.t("Выберите от 1 до 12 каналов.", "Choose 1 to 12 channels.")
        if profile:
            hint += self.t(" Профиль строится по интервалу сигнала.", " Profiles use the signal interval.")
        self.description.configure(text=hint)

    def spec(self):
        modes = self.modes()
        fft = self.current[self.fft.current()]
        channels = [fft] if set(modes) == {"fft"} else list(self.channel_list.selection())
        if not 1 <= len(channels) <= 12:
            raise ValueError(self.t("Выберите от 1 до 12 каналов.", "Choose 1 to 12 channels."))
        colors = {k: self.d.colors.get(k, PALETTE[i % len(PALETTE)]) for i, k in enumerate(self.every)}
        return fft, dict(panels=modes, channels=channels, colors=colors,
                         width=(85, 120, 180)[self.width.current()], lang=("ru", "en")[self.language.current()],
                         title=self.caption.get(), log=self.log.get(), separate=self.split.get(),
                         distance=self.distance.get(), unit=self.unit, trend_role="all")

    def save(self, package=False):
        try:
            channel, spec = self.spec()
        except ValueError as exc:
            self.error(exc)
            return
        build = partial(_article_file, self.session, self.index, channel, spec, self.label, package)
        self.start(".zip" if package else ".svg", build, location="figures")


class _Origin(_Export):
    def destroy(self):
        # Release Tk variables on their owning thread before a worker can collect the widget cycle.
        self.modes.clear()
        self.svg = None
        super().destroy()

    def __init__(self, d):
        t = d.text
        super().__init__(d, t("Экспорт в OriginPro", "Export to OriginPro"), 645, 535)
        names = {"ascii": t("TXT в ZIP · без Origin", "TXT in ZIP · no Origin required"),
                 "opju": "OPJU · Origin", "opj": "OPJ · OrgLab", "book": "OPJU · OrgLab"}
        self.kinds = _available()
        self.kind = _choice(self.wrapper, t("Формат", "Format"), {k: names[k] for k in self.kinds}, "ascii")
        self.kind.bind("<<ComboboxSelected>>", self.options)
        self.scope = _choice(self.wrapper, t("Измерения", "Measurements"),
                             {0: t("Текущее", "Current"), 1: t("Все", "All")}, 0)
        self.scope.bind("<<ComboboxSelected>>", self.options)
        self.channel_scope = _choice(self.wrapper, t("Каналы", "Channels"),
                                     {0: t("Как на графике", "Visible"), 1: t("Все", "All")}, 0)
        self.modes, self.checks = {}, {}
        data = ttk.LabelFrame(self.wrapper, text=t("Таблицы", "Worksheets"), padding=8)
        data.pack(fill="x", pady=6)
        start = {"series": "series", "trend": "results", "profile": "profile"}.get(d.mode.get(), d.stage_key)
        for n, (key, titles) in enumerate(origin_export.MODES.items()):
            self.modes[key] = tk.BooleanVar(self, key == start)
            box = self.checks[key] = ttk.Checkbutton(data, text=t(*titles), variable=self.modes[key])
            box.grid(row=n//2, column=n%2, sticky="w", padx=6, pady=3)
            data.columnconfigure(n%2, weight=1)
        _button(_bar(self.wrapper), t("Выбрать всё", "Select all"), self.all)
        self.svg = tk.BooleanVar(self)
        ttk.Checkbutton(self.wrapper, variable=self.svg, command=self.options,
                        text=t("Добавить рисунки SVG в ZIP", "Include SVG figures in ZIP")).pack(anchor="w", pady=4)
        self.note = ttk.Label(self.wrapper, wraplength=575, justify="left")
        self.note.pack(anchor="w", pady=(8, 0))
        _button(self.actions, t("Экспорт…", "Export…"), self.save)
        self.options()
        if not any(v.get() for v in self.modes.values()):
            self.modes["raw"].set(True)

    def options(self, *_):
        enabled = origin_export.enabled_modes(self.a, self.index, self.scope.current())
        for key, box in self.checks.items():
            box.state(["!disabled" if key in enabled else "disabled"])
            if key not in enabled:
                self.modes[key].set(False)
        kind = self.kinds[self.kind.current()]
        ext = origin_export.suffix(kind, self.svg.get())
        text = self.t("Доступные форматы зависят от установленных Origin и OrgLab. Исходные данные сохраняются "
                      "со всеми отсчётами. Причины пропусков в серии записываются на лист Skipped.",
                      "Other formats depend on installed Origin and OrgLab. Raw signals keep all readings. "
                      "See Skipped for omitted worksheets in a series.")
        self.note.configure(text=ext + "   ·   " + text)

    def all(self):
        self.scope.current(1)
        self.channel_scope.current(1)
        self.options()
        for key, value in self.modes.items():
            value.set(not self.checks[key].instate(["disabled"]))

    def save(self):
        kind = self.kinds[self.kind.current()]
        formats = ["svg"] if self.svg.get() else []
        modes = [k for k, v in self.modes.items() if v.get()]
        channels = self.every if self.channel_scope.current() else self.shown
        if not modes or not channels:
            self.error(self.t("Выберите каналы и таблицы.", "Select channels and worksheets."))
            return
        params = dict(modes=modes, channels=channels, unit=self.unit, label=self.label,
                      all_measurements=bool(self.scope.current()))
        build = partial(origin_export.prepare, self.a.fork(self.a.settings), self.index, params, kind, formats)
        self.start(origin_export.suffix(kind, formats), build)


def _open(desktop, dialog):
    if not desktop.session.analysis.items:
        return desktop.error(desktop.text("Откройте измерение.", "Open a measurement."))
    return dialog(desktop)


def publication(desktop):
    return _open(desktop, _Publication)


def origin(desktop):
    return _open(desktop, _Origin)


class _PlotBook(_Export):
    def destroy(self):
        if self.job:
            from .plotbook_export import discard_job
            self.job.add_done_callback(discard_job)
        self.open_after = None
        super().destroy()

    def __init__(self, d):
        from . import plotbook_export as pb
        t = d.text
        super().__init__(d, t("Отчёт PlotBook", "PlotBook report"), 615, 384, series=True)
        self.templates = list(pb.TEMPLATES)
        self.template = _choice(self.wrapper, t("Отчёт", "Report"),
                                {k: t(*texts) for k,texts in pb.TEMPLATES.items()}, "full")
        self.fonts = list(pb.REPORT_FONTS)
        self.report_font = _choice(self.wrapper, t("Шрифт", "Font"),
                                   {k: t(*texts) for k,texts in pb.REPORT_FONTS.items()}, pb.FONT)
        self.channel_scope = _choice(self.wrapper, t("Каналы", "Channels"),
                                     {0: t("Все", "All"), 1: t("Видимые", "Visible")}, 0)
        note = ttk.Label(self.wrapper, wraplength=560, justify="left")
        note.pack(anchor="w", pady=6)

        def describe(*_):
            note.configure(text=t(*pb.HELP[self.templates[self.template.current()]]))

        self.template.bind("<<ComboboxSelected>>", describe)
        describe()
        ttk.Label(self.wrapper, wraplength=560,
                  text=t("Каждый экспорт создаёт новую версию отчёта. Исходные сигналы остаются в Ablate.",
                         "Saves a new file for each export. Raw data stays in Ablate.")).pack(anchor="w")
        self.plotbook_option()
        _button(self.actions, t("Экспорт…", "Export…"), self.save)

    def save(self):
        channels = self.shown if self.channel_scope.current() else self.every
        self.start(".pbf", options=dict(template=self.templates[self.template.current()], channels=channels,
                                        font=self.fonts[self.report_font.current()], unit=self.unit, label=self.label))


def plotbook(desktop):
    return _open(desktop, _PlotBook)


class _GraphOrigin(_Export):
    def __init__(self, desktop, snapshot, parent=None):
        t = desktop.text
        super().__init__(desktop, t("График и данные · OriginPro", "Graph and data · OriginPro"), 535, 260)
        if parent is not None:
            self.transient(parent)
        self.snapshot = snapshot
        kinds = origin_export.available()
        names = {"opju": "OPJU · OriginPro", "ascii": t("ZIP · TXT и SVG", "ZIP · TXT and SVG")}
        choices = {k: label for k, label in names.items() if k in kinds}
        self.kind = _choice(self.wrapper, t("Формат", "Format"), choices, next(iter(choices)))
        self.kinds = list(choices)
        ttk.Label(self.wrapper, text=t("OPJU содержит редактируемый график и листы данных. ZIP содержит "
                                      "рисунок SVG, таблицы TXT и назначения столбцов.",
                                      "OPJU contains an editable graph and worksheets. ZIP contains "
                                      "the SVG figure, data tables and column designations."), wraplength=485).pack(anchor="w", pady=6)
        _button(self.actions, t("Экспорт…", "Export…"), self.save)

    def save(self):
        kind = self.kinds[self.kind.current()]
        self.start(origin_export.suffix(kind, ()), partial(origin_export.graph, self.snapshot, kind))


def graph(desktop, snapshot, parent=None):
    return _GraphOrigin(desktop, snapshot, parent)
