"""Tk chart controls. Views and exports borrow data from the same headless Shell."""
from bisect import bisect_left, bisect_right
from dataclasses import replace
from math import ceil, log10
import tkinter as tk
from tkinter import font, ttk

from . import units
from .integration import _nearest
from .notation import isotope
from .presentation import PALETTE, compose_chart
from .shell import SIGNAL_STAGES, Shell, View, period_options
from .ui_chart import CHART_TABS, caption, ordered, ordered_ids


LEFT, TOP = 100, 54
_EN = dict(raw="Raw signal, CPS", filtered="Despiked, CPS", background_net="Background subtracted, CPS",
           net="Net signal, CPS", ratio="Internal standard ratio", ppm="Concentration, ppm",
           raw_net="Raw − background, CPS")
_X = {"Время, с": "Time, s", "Условное время серии, с": "Relative series time, s",
      "Время от первого отсчёта серии, с": "Time from first reading, s", "Частота, Гц": "Frequency, Hz",
      "Время от начала сигнала, с": "Time from signal start, s", "Расстояние, мкм": "Distance, µm"}


def chart_data(session, index, channels, mode, stage, average, lang, colors, unit="ppm", trends=False):
    a = session.analysis
    title = a.items[index]["name"]
    en = lang == "en"
    first = channels[0]
    kind = {"series": "timeline", "fft": "fft", "trend": "trend"}.get(mode, stage)
    view = View(index, first, channels, mode=kind, timeline_mode=stage, role="all", trends=trends,
                full_record=mode == "signal", smooth=max(0, average), periods=max(0, -average))
    data = Shell(session).chart(view)
    if data.get("error"):
        raise ValueError(data["error"])
    if mode == "trend":
        rows = data["rows"]
        if not rows:
            raise ValueError("No integrated measurements." if en else "Сначала задайте фон и сигнал.")
        values = {("Background" if en else "Фон"): [r["bg"] for r in rows],
                  ("Net" if en else "Чистый"): [r["net"] for r in rows]}
        if any(r["net"] != r["net_before"] for r in rows):
            values["Before correction" if en else "До коррекции"] = [r["net_before"] for r in rows]
        data.update(x=[r["index"]+1 for r in rows], series=values, xlabel="Measurement no." if en else "№ измерения",
                    ylabel="CPS")
        # A single integration is a marker, never a line to another invented value.
        if len(rows) == 1:
            data["x"].append(data["x"][0]+1)
            for y in values.values():
                y.append(None)
        title = isotope(first) + "   ·   " + "   ".join(values)
        colors = None
    else:
        if mode == "series":
            title = a.settings.get("name") or ("Series" if en else "Серия")
        if mode == "fft":
            title += "   ·   " + isotope(first)
        if en:
            data.update(xlabel=_X.get(data["xlabel"], data["xlabel"]),
                        ylabel="Amplitude, CPS" if mode == "fft" else _EN[stage])
        if stage == "ppm" and mode != "fft" and unit != "ppm":
            data["ylabel"] = data["ylabel"].replace("ppm", display_unit(unit, lang))
            data["series"] = {k: [units.convert(value, unit) for value in line]
                              for k, line in data["series"].items()}
    return compose_chart(data, title, colors), data


def display_unit(unit, lang):
    if lang == "en":
        return {"wt": "wt. %", "gt": "g/t"}.get(unit, unit)
    return units.title(unit)


def crop(chart, bounds):
    """Keep the original sampling grid and at least two adjacent readings."""
    if bounds is None:
        return chart
    x = chart.x
    start = min(len(x)-2, max(0, bisect_right(x, bounds[0])-1))
    stop = min(len(x), max(start+2, bisect_left(x, bounds[1])+1))
    return replace(chart, x=x[start:stop], series={k: y[start:stop] for k, y in chart.series.items()})


class ChartTools:
    def chart_controls(self):
        t = self.text
        self.bounds = self.cache_key = None
        self.data, self.handles = {}, []
        self.heat = tk.BooleanVar(self.root)
        self.baseline = tk.BooleanVar(self.root)
        self.cursor_font = font.nametofont("TkDefaultFont", root=self.root).copy()
        self.cursor_font.configure(size=9)
        self.canvas.bind("<Motion>", self.inspect_point, add="+")
        self.canvas.bind("<Leave>", lambda _: self.canvas.delete("cursor_values"), add="+")
        tabs, row = self.chart_bar, self.chart_options
        self.chart_tabs = {}
        for tab in CHART_TABS:
            button = ttk.Radiobutton(tabs, text=t(tab.ru, tab.en), style="Toolbutton", value=tab.id,
                                     variable=self.mode, command=self.refresh)
            button.pack(side="left", padx=1)
            self.chart_tabs[tab.id] = button
        compact = ttk.Menubutton(tabs, text=t("График", "Plot"))
        menu = self.chart_menu = tk.Menu(compact, tearoff=False)
        compact.configure(menu=menu)
        checks, buttons = [], []
        flags = {"log_y": self.log, "heatmap": self.heat, "all_backgrounds": self.baseline}
        for key in ordered_ids("tools", flags):
            widget = ttk.Checkbutton(tabs, text=caption(key, self.lang, compact=True),
                                     variable=flags[key], command=self.redraw)
            checks.insert(0, widget)
            menu.add_checkbutton(label=caption(key, self.lang), variable=flags[key], command=self.redraw)
            if key == "all_backgrounds":
                self.baseline_btn = widget
                self.background_menu_index = menu.index("end")
        menu.add_separator()
        zoom = {"fit": self.reset_zoom, "zoom_in": lambda: self.scale(.72), "zoom_out": lambda: self.scale(1/.72)}
        for key in ordered_ids("tools", zoom):
            label = caption(key, self.lang, compact=True)
            buttons.insert(0, ttk.Button(tabs, text=label, width=len(label)+1, command=zoom[key]))
            menu.add_command(label=caption(key, self.lang), command=zoom[key])

        def resize(event):
            space = event.width - sum(w.winfo_reqwidth()+2 for w in self.chart_tabs.values())
            zoom = sum(w.winfo_reqwidth()+2 for w in buttons)
            full = space >= zoom + sum(w.winfo_reqwidth()+8 for w in checks)
            visible = buttons if full or space >= zoom+compact.winfo_reqwidth()+6 else []
            visible = visible + (checks if full else [compact])
            for widget in buttons + checks + [compact]:
                if widget not in visible and widget.winfo_manager():
                    widget.pack_forget()
            for widget in visible:
                if not widget.winfo_manager():
                    widget.pack(side="right", padx=4 if widget in checks else 1)

        tabs.bind("<Configure>", resize, add="+")
        self.stage = ttk.Combobox(row, state="readonly", width=25)
        self.average = ttk.Combobox(row, state="readonly", width=16)
        for box in ordered("options", {"mode": self.stage, "signal_average": self.average}):
            box.pack(side="left", padx=2)
        self.stage.bind("<<ComboboxSelected>>", lambda _: self.refresh())
        self.average.bind("<<ComboboxSelected>>", lambda _: self.redraw())
        compare = ttk.Button(row, text=caption("compare", self.lang), command=self.compare)
        compare.pack(side="right")

        def resize_options(event):
            digits = font.nametofont("TkDefaultFont", root=self.root).measure("0")
            space = max(14, (event.width-compare.winfo_reqwidth()-62)//max(1, digits))
            self.stage.configure(width=min(25, int(space*.61)))
            self.average.configure(width=min(16, int(space*.39)))

        row.bind("<Configure>", resize_options, add="+")

    def show_mode(self, mode):
        self.mode.set(mode)
        self.refresh()

    def inspect_point(self, event):
        c, p, chart = self.canvas, self.plan, self.chart
        tag = "cursor_values"
        c.delete(tag)
        if not p or not chart or self.drag or self.pending is not None:
            return
        hit = self._hit_region(event.x, event.y)
        cursor = ("fleur" if hit[2] == "move" else "sb_h_double_arrow") if hit and not self.tool.get() else (
            "crosshair" if self.tool.get() else "")
        if c.cget("cursor") != cursor:
            c.configure(cursor=cursor)
        if not (LEFT <= event.x <= LEFT+p.width and TOP <= event.y <= TOP+p.height):
            return
        lo, hi = p.xlim
        point = min(hi, max(lo, lo+(event.x-LEFT)*(hi-lo)/p.width))
        i = _nearest(chart.x, point)
        if self.mode.get() == "trend" and i >= len(self.data["rows"]):
            return
        x = LEFT+p.x(chart.x[i])
        c.create_line(x, TOP, x, TOP+p.height, fill="#7f719b", dash=(3, 3), tags=tag)
        font = self.cursor_font
        line = font.metrics("linespace")+3
        labels = list(chart.series)
        rows = max(1, min(len(labels), int(p.height//line)-2))
        col_width = max(122, max(font.measure(chart.labels[k]) for k in labels)+94)
        columns = max(1, min(ceil(len(labels)/rows), int(p.width//col_width)))
        extra = len(labels)-columns*rows
        title = f"{chart.x[i]:.6g}   ·   {chart.xlabel}"
        if extra > 0:
            title += f"  (+{extra})"
        width = min(p.width, max(columns*col_width, font.measure(title)+18))
        height = line*(rows+1)+10
        left = x+11 if x+width+11 <= LEFT+p.width else max(LEFT, x-width-11)
        top = max(TOP, min(event.y+8, TOP+p.height-height))
        c.create_rectangle(left, top, left+width, top+height, outline="#c7bbd9", fill="white", tags=tag)
        c.create_text(left+8, top+4+line/2, text=title, fill="#413153", font=font, anchor="w", tags=tag)
        for n, key in enumerate(labels[:columns*rows]):
            col, row = divmod(n, rows)
            a, b = left+col*col_width, top+4+(row+1.5)*line
            value = chart.series[key][i]
            c.create_oval(a+7, b-3, a+13, b+3, fill=chart.colors[key], outline="", tags=tag)
            c.create_text(a+18, b, text=chart.labels[key], fill="#413153", font=font, anchor="w", tags=tag)
            c.create_text(a+col_width-7, b, text="—" if value is None else f"{value:.6g}",
                          fill="#413153", font=font, anchor="e", tags=tag)

    def concentration_unit(self):
        control = getattr(self, "unit", None)
        return control.get() if control is not None else "ppm"

    def unit_name(self):
        return display_unit(self.concentration_unit(), self.lang)

    @property
    def concentrations(self):
        return self.mode.get() not in ("trend", "fft") and self.stage_key == "ppm"

    def update_stages(self):
        mode = self.mode.get()
        stages = SIGNAL_STAGES if self.lang == "ru" else _EN
        selected = self.stage_key if self.stage.current() >= 0 else "raw"
        self.stages = list(("net", "ratio", "ppm") if mode == "profile" else stages)
        choices = [stages[k].replace("ppm", self.unit_name()) for k in self.stages]
        self.stage.configure(values=choices, state="disabled" if mode in ("fft", "trend") else "readonly")
        self.stage.current(self.stages.index(selected) if selected in self.stages else 0)

    def setup_chart(self, item):
        self.bounds = self.cache_key = self.chart = None
        self.data = {}
        t, mode = self.text, self.mode.get()
        self.update_stages()
        has_background = mode in ("signal", "series") and self.stage_key in ("raw", "filtered")
        self.baseline_btn.configure(state="normal" if has_background else "disabled")
        self.chart_menu.entryconfigure(self.background_menu_index, state="normal" if has_background else "disabled")
        self.manual = bool(item) and mode in ("signal", "series") and self.stage_key != "ppm" and item["role"] != "blank"
        averages = {0: t("Без усреднения", "No averaging")}
        if item and mode not in ("fft", "trend") and (self.stage_key != "ppm" or mode == "profile"):
            if mode != "profile":
                averages.update({i: str(i)+t(" отсч.", " scans") for i in (3, 5, 11, 21)})
            a = self.session.analysis
            indices = range(len(a.items)) if mode == "series" else [self.index]
            periods = {1, 3, 5, 10}
            for i in indices:
                periods.intersection_update(period_options(a.items[i], a.trace(i), full_record=mode != "profile"))
                if not periods:
                    break
            averages.update({-i: str(i)+t(" пер. лазера", " laser cycles") for i in sorted(periods)})
        self.averages = list(averages)
        previous = self.average.get()
        self.average.configure(values=list(averages.values()), state="readonly" if len(averages)>1 else "disabled")
        self.average.current(list(averages.values()).index(previous) if previous in averages.values() else 0)
        self.mask_btn.configure(state="normal" if self.manual and not item.get("unmarked") else "disabled")

    @property
    def stage_key(self):
        return self.stages[self.stage.current()]

    def visible(self):
        channels = self.channels.selection()
        if not channels or not self.session.analysis.items:
            raise ValueError(self.text("Выберите измерение и каналы.", "Choose a measurement and channels."))
        mode = self.mode.get()
        if mode in ("fft", "trend"):
            focused = self.channels.focus()
            channels = (focused if focused in channels else channels[0],)
        view = (self.index, channels, mode, self.stage_key, self.averages[self.average.current()], self.lang)
        unit = self.concentration_unit() if self.concentrations else "ppm"
        key = (view, unit, self.baseline.get())
        if key != self.cache_key:
            self.chart, self.data = chart_data(self.session, *view, self.colors, unit, self.baseline.get())
            self.cache_key = key
        return replace(self.chart, log=self.log.get())

    def reset_zoom(self, *_):
        self.bounds = None
        self.redraw()

    def range_x(self, start, span):
        lo, hi = self.chart.x[0], self.chart.x[-1]
        span = min(span, hi-lo)
        start = min(max(start, lo), hi-span)
        self.bounds = (start, min(hi, start+span))
        self.redraw()

    def zoom(self, event):
        if not self.plan:
            return
        ratio = max(0, min(1, (event.x-LEFT)/self.plan.width))
        factor = .72 if getattr(event, "delta", 0) > 0 or getattr(event, "num", 0) == 4 else 1/.72
        self.scale(factor, ratio)

    def scale(self, factor, ratio=.5):
        if not self.plan or self.chart is None:
            return
        lo, hi = self.bounds or self.plan.xlim
        x = self.chart.x
        span = min(x[-1]-x[0], max((x[-1]-x[0])/(len(x)-1), (hi-lo)*factor))
        self.range_x(lo+ratio*(hi-lo-span), span)

    def _hit_region(self, x, y):
        if not self.plan or not (TOP-24 <= y <= TOP+self.plan.height):
            return
        locked = self.session.intervals_locked(self.index) if self.handles else False
        for key, left, right, pair in self.handles:
            mask = isinstance(key, int)
            if mask:
                if y < TOP:
                    continue
                middle = (max(LEFT, left)+min(LEFT+self.plan.width, right))/2
                if abs(x-middle) <= 8 and y <= TOP+17:
                    return key, pair, "move"
            if (not mask and locked) or not left-5 <= x <= right+5:
                continue
            if y >= TOP and right-left > 12:
                if abs(x-left) <= 5:
                    return key, pair, "left"
                if abs(x-right) <= 5:
                    return key, pair, "right"
            return key, pair, "move"

    def press(self, event):
        self.canvas.delete("cursor_values")
        p = self.plan
        if not p:
            return
        if event.x < 30 and TOP < event.y < TOP+p.height:
            self.log.set(not self.log.get())
            self.redraw()
            return
        if not (0 <= event.x-LEFT <= p.width and TOP-24 <= event.y <= TOP+p.height):
            return
        if self.tool.get():
            if self.mode.get() == "series":
                times = self.session.analysis.trace(self.index)["time"]
                if not LEFT+p.x(times[0]+self.region_offset)-1 <= event.x <= LEFT+p.x(times[-1]+self.region_offset)+1:
                    self.status.set(self.text("Начните выделение в активной записи.",
                                              "Start the selection within the active trace."))
                    return
            self.drag = ("new", event.x, self.tool.get())
            return
        hit = self._hit_region(event.x, event.y)
        if hit and not (getattr(event, "state", 0) & 1):
            key, pair, action = hit
            self.drag = ("region", event.x, key, pair, action)
            return
        self.drag = ("pan", event.x, self.bounds or p.xlim)

    def pair_at(self, x):
        times = self.session.analysis.trace(self.index)["time"]
        lo, hi = self.plan.xlim
        def index(point):
            stamp = min(hi, max(lo, lo+(point-LEFT)*(hi-lo)/self.plan.width)) - self.region_offset
            return _nearest(times, max(times[0], min(stamp, times[-1])))
        first, last = index(self.drag[1]), index(x)
        if self.drag[0] == "new":
            return sorted((first, last))
        start, end = self.drag[3]
        if isinstance(self.drag[2], int):
            low, high = self.session.analysis.items[self.index]["signal"]
            last = max(low, min(last, high))
            if self.drag[4] == "left":
                return [min(last, end), end]
            if self.drag[4] == "right":
                return [start, max(last, start)]
            delta = min(high-end, max(low-start, last-first))
            return [start+delta, end+delta]
        item = self.session.analysis.items[self.index]
        other = [] if item.get("role") == "blank" else item["signal" if self.drag[2] == "bg" else "bg"]
        low = other[1]+1 if other and other[1] < start else 0
        high = other[0]-1 if other and end < other[0] else len(times)-1
        if self.drag[4] == "left":
            return [max(low, min(last, end-1)), end]
        if self.drag[4] == "right":
            return [start, min(high, max(last, start+1))]
        delta = min(high-end, max(low-start, last-first))
        return [start+delta, end+delta]

    def move(self, event):
        if not self.drag or not self.plan:
            return
        if self.drag[0] == "pan":
            lo, hi = self.drag[2]
            self.range_x(lo+(self.drag[1]-event.x)*(hi-lo)/self.plan.width, hi-lo)
            return
        p = self.plan
        times = self.session.analysis.trace(self.index)["time"]
        pair = self.pair_at(event.x)
        x1, x2 = [LEFT+max(0, min(p.width, p.x(times[i]+self.region_offset))) for i in pair]
        color = {"bg": "#7664aa", "signal": "#008477"}.get(self.drag[2], "#c73a43")
        if self.canvas.find_withtag("drag"):
            self.canvas.coords("drag", x1, TOP, x2, TOP+p.height)
        else:
            self.canvas.create_rectangle(x1, TOP, x2, TOP+p.height, outline=color,
                                         dash=(4, 2), width=2, tags="drag")
        self.status.set(f"{times[pair[0]]:.6g} – {times[pair[1]]:.6g} " + self.text("с", "s") +
                        f"   ·   N = {pair[1]-pair[0]+1}")

    def release(self, event):
        if not self.drag or not self.plan:
            return
        if self.drag[0] == "pan":
            self.drag = None
            return
        pair, key, initial = self.pair_at(event.x), self.drag[2], self.drag
        self.cancel()
        if initial[0] == "region" and (list(initial[3]) == pair or event.x == initial[1]):
            return
        if isinstance(key, int):
            self.change_mask(key, pair)
        elif key == "mask":
            from .tk_processing import exclusions
            exclusions(self, pair)
        elif pair[0] < pair[1]:
            if self.session.analysis.items[self.index].get("role") == "blank":
                from . import blanks
                a, i = self.session.analysis, self.index
                start, end = [a.trace(i)["time"][j] for j in pair]
                try:
                    blanks.apply(self.session, i, start, end, a.items[i].get("blank_anchor", False))
                except ValueError as exc:
                    return self.error(exc)
                bounds = self.bounds
                self.refresh()
                self.bounds = bounds
            else:
                self.edit(key, pair)

    def change_mask(self, index, pair=None):
        try:
            settings = self.session.history.settings
            item = settings["items"][self.index]
            if pair is None:
                item["masks"].pop(index)
                if not item["masks"]:
                    del item["masks"]
            else:
                item["masks"][index].update(start=pair[0], end=pair[1])
            self.session.edit(settings)
        except ValueError as exc:
            return self.error(exc)
        bounds = self.bounds
        self.refresh()
        self.bounds = bounds

    def mask_menu(self, event):
        hit = self._hit_region(event.x, event.y)
        if not hit or not isinstance(hit[0], int):
            return
        if getattr(self, "_mask_menu", None):
            self._mask_menu.destroy()
        menu = self._mask_menu = tk.Menu(self.canvas, tearoff=False)
        menu.add_command(label=self.text("Удалить исключение", "Remove exclusion"),
                         command=lambda: self.change_mask(hit[0]))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def regions(self, plan):
        t, c = self.text, self.canvas
        self.handles = []
        self.region_offset = 0.
        for value, label in self.data.get("markers", []):
            if plan.xlim[0] <= value <= plan.xlim[1]:
                x = LEFT+plan.x(value)
                c.create_line(x, TOP, x, TOP+plan.height, fill="#9150bb", dash=(3, 4))
                c.create_text(x, TOP-12, text=label)
        rightmost = 0
        for s in self.data.get("segments", []):
            if "origin" in s:
                self.region_offset = self.data["x"][s["offset"]] - s["origin"]
                if self.manual:
                    continue
            if plan.xlim[0] <= s["start"] <= plan.xlim[1]:
                x = LEFT+plan.x(s["start"])
                c.create_line(x, TOP, x, TOP+plan.height, fill="#bbb2d1")
                if x > rightmost:
                    c.create_text(x+3, TOP-12, anchor="w", text=s["name"][:12], fill="#534862")
                    rightmost = x+95
        if not self.heat.get():
            self.draw_background(plan)
        if not self.manual and not (self.mode.get() in ("signal", "series") and self.data.get("windows")):
            return
        if self.mode.get() == "series" and not any("origin" in s for s in self.data["segments"]):
            return
        item = self.session.analysis.items[self.index]
        times = self.session.analysis.trace(self.index)["time"]
        def screen(i):
            return plan.x(times[i] + self.region_offset)
        windows = self.data.get("windows") or {}
        for key, label, color in (("bg", t("Фон", "Background"), "#f0ecfc"),
                                  ("signal", t("Сигнал", "Signal"), "#e6f7f5")):
            if not windows.get(key):
                continue
            x1, x2 = [LEFT+screen(i) for i in windows[key]]
            left, right = max(LEFT, x1), min(LEFT+plan.width, x2)
            if left >= right:
                continue
            region = c.create_rectangle(left, TOP, right, TOP+plan.height, fill=color, outline="")
            c.tag_lower(region)
            for x in (x1, x2):
                if left <= x <= right:
                    c.create_line(x, TOP, x, TOP+plan.height, fill="#8e7bb3", dash=(3, 4))
            ink = "#6856aa" if key == "bg" else "#007869"
            width = min(right-left, 9*len(label)+30)
            middle = (left+right)/2
            c.create_rectangle(middle-width/2, TOP-23, middle+width/2, TOP-1, fill=color, outline=ink)
            c.create_text(middle, TOP-12, text="↔ "+label if width > 8*len(label)+14 else "↔", fill=ink)
            self.handles.append((key, x1, x2, windows[key]))
        visible = set(self.channels.selection())
        for index, mask in enumerate(item.get("masks", ())):
            if mask["channels"] and not visible.intersection(mask["channels"]):
                continue
            lo, hi = max(mask["start"], item["signal"][0]), min(mask["end"], item["signal"][1])
            if lo > hi:
                continue
            left, right = max(0, screen(lo)), min(plan.width, screen(hi))
            if left <= right:
                self.handles.insert(0, (index, LEFT+screen(lo), LEFT+screen(hi), [lo, hi]))
                c.create_rectangle(LEFT+left, TOP, LEFT+right, TOP+plan.height,
                                   fill="#ffdadc", outline="#c73a43", tags="mask")
                mid = LEFT+(left+right)/2
                c.create_rectangle(mid-7, TOP+2, mid+7, TOP+16, fill="white", outline="#c73a43", tags="mask")
                c.create_text(mid, TOP+9, text="×", fill="#b7283a", tags="mask")

    def draw_background(self, plan):
        """Clip the fitted segments in CPS, then apply the same Y transform as the curves."""
        logarithmic = self.log.get()
        low, high = plan.ylim
        if logarithmic:
            low, high = 10**max(-323., low), 10**min(308., high)
        for key, parts in self.data.get("trends", {}).items():
            for fit in parts.values():
                x0, x1 = fit["time"]
                y0, y1 = fit["fit"]
                if x0 >= x1 or x1 < plan.xlim[0] or x0 > plan.xlim[1] or min(y0, y1) > high or max(y0, y1) < low:
                    continue
                a = max(0., (plan.xlim[0]-x0)/(x1-x0))
                b = min(1., (plan.xlim[1]-x0)/(x1-x0))
                if y0 != y1:
                    start, end = sorted(((low-y0)/(y1-y0), (high-y0)/(y1-y0)))
                    a, b = max(a, start), min(b, end)
                if b <= a:
                    continue
                points = []
                steps = 20 if logarithmic and y0 != y1 else 1
                for j in range(steps+1):
                    f = a + (b-a)*j/steps
                    value = max(low, min(high, y0+(y1-y0)*f))
                    points.extend((LEFT+plan.x(x0+(x1-x0)*f), TOP+plan.y(log10(value) if logarithmic else value)))
                self.canvas.create_line(points, fill=plan.colors[key], dash=(3, 3), tags="background")

    def heatmap(self, plan, chart):
        """One vertical band per channel, and one shared intensity scale."""
        c = self.canvas
        step = plan.height/len(plan.curves)
        low, high = plan.ylim
        for row, (key, points) in enumerate(plan.curves.items()):
            y = TOP+row*step
            cells = {}
            for point in points:
                if point:
                    x = int(plan.x(point[0])//3)
                    cells[x] = max(cells.get(x, low), point[1])
            for x, value in cells.items():
                k = max(0, min(1, (value-low)/(high-low)))
                color = "#%02x%02x%02x" % (int(246-163*k), int(240-210*k), int(253-111*k))
                c.create_rectangle(LEFT+3*x, y, LEFT+3*x+3, y+step, fill=color, outline="")
            if step >= 13:
                c.create_text(LEFT-7, y+step/2, text=chart.labels[key], anchor="e")

    def compare(self):
        if not self.session.analysis.items:
            return self.error(self.text("Сначала откройте проект.", "Open a project first."))
        Compare(self)


class Compare(tk.Toplevel):
    """A comparison always uses the same acquisition units and channel."""
    def __init__(self, desktop):
        super().__init__(desktop.root)
        self.session = desktop.session
        self.title(desktop.text("Сравнение сигналов", "Compare signals"))
        self.geometry("900x540")
        self.log = tk.BooleanVar(self, desktop.log.get())
        left = ttk.Frame(self, padding=8)
        left.pack(side="left", fill="y")
        self.channel = ttk.Combobox(left, state="readonly", values=list(desktop.colors))
        self.channel.set(next(iter(desktop.channels.selection()), next(iter(desktop.colors))))
        self.channel.pack(fill="x")
        self.channel.bind("<<ComboboxSelected>>", self.paint)
        ttk.Checkbutton(left, text=desktop.text("Лог Y", "Log Y"), variable=self.log, command=self.paint).pack()
        self.list = tk.Listbox(left, selectmode="extended", exportselection=False)
        self.list.pack(fill="both", expand=True)
        for i, item in enumerate(self.session.analysis.items):
            self.list.insert("end", f"{i+1}   {item['name']}")
            self.list.itemconfigure(i, foreground=PALETTE[i % len(PALETTE)])
        self.list.select_set(desktop.index)
        self.list.see(desktop.index)
        self.list.bind("<<ListboxSelect>>", self.paint)
        self.canvas = tk.Canvas(self, bg="white", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self.paint)

    def paint(self, *_):
        from .presentation import raw_chart
        from scientific_web_adapter.svg import _ticks
        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width()-110, c.winfo_height()-75
        if min(w, h) <= 0:
            return
        channel = self.channel.get()
        series = []
        for i in self.list.curselection():
            if channel not in self.session.analysis.trace(i)["channels"]:
                continue
            chart = raw_chart(self.session, i, channel=channel, log=self.log.get())
            try:
                series.append((i, chart.plan(w, h)))
            except ValueError:
                continue
        if not series:
            c.create_text(w/2+80, h/2, text="—")
            return
        xlim, ylim = [(min(pair[0] for pair in ranges), max(pair[1] for pair in ranges))
                      for ranges in ([p.xlim for _, p in series], [p.ylim for _, p in series])]
        for i, plan in series:
            p = replace(plan, xlim=xlim, ylim=ylim)
            line = []
            for pt in [*p.curves[channel], None]:
                if pt is not None:
                    line.extend((80+p.x(pt[0]), 30+p.y(pt[1])))
                elif line:
                    color = PALETTE[i % len(PALETTE)]
                    if len(line)>2:
                        c.create_line(line, fill=color)
                    else:
                        x, y = line
                        c.create_oval(x-1,y-1,x+1,y+1,fill=color,outline="")
                    line.clear()
        c.create_text(80, 14, anchor="w", text=isotope(channel)+" · CPS")
        c.create_line(80,30,80,30+h,80+w,30+h)
        for x, label in _ticks(xlim,w//90):
            c.create_text(80+p.x(x), 45+h, text=label)
        for y, label in _ticks(ylim,h//55,self.log.get()):
            c.create_text(72, 30+p.y(y), anchor="e", text=label)
        c.create_text(80+w/2,h+64,text="t, s")
