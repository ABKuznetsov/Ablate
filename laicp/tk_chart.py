"""Tk chart controls. Views and exports borrow data from the same headless Shell."""
from bisect import bisect_left, bisect_right
from dataclasses import replace
from itertools import chain
from math import ceil, log10
import tkinter as tk
from tkinter import font, ttk

from . import units
from .display.motion import MotionPreview
from .display.series import RenderPlan, crop_chart as crop
from .navigation import ZOOM_STEP, axis, bound_x, trackpad_view, wheel_factor, zoom_x
from .integration import _nearest
from .notation import isotope
from .presentation import PALETTE, compose_chart
from .shell import SIGNAL_STAGES, Shell, View, period_options
from .ui_chart import SERIES_LAYERS, SERIES_PRELOAD, caption, ordered, ordered_ids

from .typography import FONT


class ChartCanvas(tk.Canvas):
    def __init__(self, master, **options):
        super().__init__(master, **options)
        self.chart_font = font.nametofont("TkDefaultFont", root=master).copy()
        self.chart_font.configure(family=FONT)

    def create_text(self, *args, **options):
        options.setdefault("font", self.chart_font)
        return super().create_text(*args, **options)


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


class ChartTools:
    def chart_controls(self):
        t = self.text
        self.bounds = self.cache_key = None
        self.data, self.handles = {}, []
        self._series_motion = MotionPreview(shared=True)
        self._series_source = None
        self._series_session = self.session
        self._series_yrange = (0., 1.)
        self._zoom_idle = None
        self.heat = tk.BooleanVar(self.root)
        self.baseline = tk.BooleanVar(self.root)
        self.separate = tk.BooleanVar(self.root)
        self.gallery = tk.BooleanVar(self.root)
        from .tk_gallery import GalleryView
        self.gallery_view = GalleryView(self)
        self.cursor_font = font.nametofont("TkDefaultFont", root=self.root).copy()
        self.cursor_font.configure(family=FONT, size=9)
        self.canvas._help_topic = "plot"
        self.canvas.bind("<Motion>", self.inspect_point, add="+")
        self.canvas.bind("<Leave>", lambda _: self.canvas.delete("cursor_values"), add="+")
        tabs, row = self.chart_bar, self.chart_options
        self.chart_tabs = {}
        from .tk_icons import set_icon
        for tab in self.chart_spec["tabs"]:
            button = ttk.Radiobutton(tabs, text=" "+t(tab["ru"], tab["en"]), style="Tab.Toolbutton", value=tab["id"],
                                     variable=self.mode, command=self.refresh)
            button.pack(side="left", padx=1)
            set_icon(self, button, tab["icon"])
            self.chart_tabs[tab["id"]] = button
        def toggle_gallery():
            self.mode.set("series")
            self.refresh()
        self.gallery_button = ttk.Checkbutton(tabs, text=t("Галерея", "Gallery"), style="Toolbutton",
                                              variable=self.gallery, command=toggle_gallery)
        set_icon(self, self.gallery_button, "panels")
        self.gallery_button.pack(side="left", padx=3)
        compact = ttk.Menubutton(tabs, text=t("График", "Plot"))
        menu = self.chart_menu = tk.Menu(compact, tearoff=False)
        compact.configure(menu=menu)
        layers = ttk.Menubutton(tabs, text=caption("series_layers", self.lang))
        layer_menu = tk.Menu(layers, tearoff=False)
        layers.configure(menu=layer_menu)
        self.series_layers = {}
        for key, ru, en in SERIES_LAYERS:
            option = self.series_layers[key] = tk.BooleanVar(self.root, True)
            layer_menu.add_checkbutton(label=t(ru, en), variable=option, command=self.redraw)
        self.series_preload = tk.BooleanVar(self.root)
        layer_menu.add_separator()
        layer_menu.add_checkbutton(label=t(*SERIES_PRELOAD), variable=self.series_preload, command=self._toggle_series_preload)
        menu.add_cascade(label=caption("series_layers", self.lang), menu=layer_menu)
        layer_menu_index = menu.index("end")
        menu.add_separator()
        checks, buttons = [], []
        def toggle(key):
            if key == "separate" and self.separate.get():
                self.heat.set(False)
            if key == "heatmap" and self.heat.get():
                self.separate.set(False)
            self.redraw()
        flags = {"log_y": self.log, "heatmap": self.heat, "all_backgrounds": self.baseline, "separate": self.separate}
        for key in ordered_ids("tools", flags):
            widget = ttk.Checkbutton(tabs, text=caption(key, self.lang, compact=True),
                                     variable=flags[key], command=lambda k=key: toggle(k))
            checks.insert(0, widget)
            menu.add_checkbutton(label=caption(key, self.lang), variable=flags[key], command=lambda k=key: toggle(k))
            if key == "all_backgrounds":
                self.baseline_btn = widget
                self.background_menu_index = menu.index("end")
        menu.add_separator()
        zoom = {"fit": self.reset_zoom, "zoom_in": lambda: self.scale(1 / ZOOM_STEP),
                "zoom_out": lambda: self.scale(ZOOM_STEP)}
        for key in ordered_ids("tools", zoom):
            label = caption(key, self.lang, compact=True)
            buttons.insert(0, ttk.Button(tabs, text=label, width=len(label)+1, command=zoom[key]))
            menu.add_command(label=caption(key, self.lang), command=zoom[key])
        menu.add_separator()
        menu.add_command(label=t("Видимые ряды · OriginPro…", "Visible series · OriginPro…"),
                         command=self.context_help.intercept("export", self.graph_origin))

        def resize(event=None):
            series = self.mode.get() == "series" and not self.gallery.get()
            menu.entryconfigure(layer_menu_index, state="normal" if series else "disabled")
            available_checks = checks + [layers] if series else checks
            space = tabs.winfo_width() - sum(w.winfo_reqwidth()+2 for w in self.chart_tabs.values()) - self.gallery_button.winfo_reqwidth()-6
            zoom = sum(w.winfo_reqwidth()+2 for w in buttons)
            full = space >= zoom + sum(w.winfo_reqwidth()+8 for w in available_checks)
            visible = buttons if full or space >= zoom+compact.winfo_reqwidth()+6 else []
            visible = visible + (available_checks if full else [compact])
            for widget in buttons + checks + [layers, compact]:
                if widget not in visible and widget.winfo_manager():
                    widget.pack_forget()
            for widget in visible:
                if not widget.winfo_manager():
                    widget.pack(side="right", padx=4 if widget in available_checks else 1)

        self._resize_plot_tools = resize
        tabs.bind("<Configure>", resize, add="+")
        self.stage = ttk.Combobox(row, state="readonly", width=25)
        self.average = ttk.Combobox(row, state="readonly", width=16)
        average = ttk.Label(row, text=caption("averaging", self.lang), style="Muted.TLabel")
        for box in ordered("options", {"mode": self.stage, "averaging": average, "signal_average": self.average}):
            box.pack(side="left", padx=2)
        self.stage.bind("<<ComboboxSelected>>", lambda _: self.refresh())
        self.average.bind("<<ComboboxSelected>>", lambda _: self.redraw())
        compare = ttk.Button(row, text=caption("compare", self.lang), command=self.compare)
        compare.pack(side="right")

        def resize_options(event):
            digits = font.nametofont("TkDefaultFont", root=self.root).measure("0")
            space = max(14, (event.width-compare.winfo_reqwidth()-average.winfo_reqwidth()-62)//max(1, digits))
            self.stage.configure(width=min(25, int(space*.61)))
            self.average.configure(width=min(16, int(space*.39)))

        row.bind("<Configure>", resize_options, add="+")

    def graph_origin(self):
        from . import origin_data, tk_publish
        try:
            snapshot = origin_data.chart_snapshot(crop(self.visible(), self.bounds), self.graph_options, self.lang)
            return tk_publish.graph(self, snapshot)
        except (ValueError, OSError) as exc:
            return self.error(exc)

    def split_channels(self):
        self.separate.set(not self.separate.get())
        self.heat.set(False)
        if self.gallery.get():
            self.show_mode("series")
        else:
            self.redraw()

    def show_mode(self, mode):
        self.gallery.set(mode == "gallery")
        self.mode.set("series" if mode == "gallery" else mode)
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
        point = min(hi, max(lo, p.viewport.time_at(event.x-LEFT)))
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
        if mode != "series" or not item:
            self.gallery.set(False)
        if self._series_session is not self.session or not item:
            self._series_session = self.session
            self._series_motion.invalidate()
            self._series_source = None
            self._series_yrange = (0., 1.)
        self._resize_plot_tools()
        self.gallery_button.configure(text=t("Временная шкала", "Timeline") if self.gallery.get() else t("Галерея", "Gallery"),
                                      state="normal" if item else "disabled")
        if not self.gallery.get():
            self.gallery_view.place_forget()
            self.gallery_view.key = self.gallery_view.data = None
        self.update_stages()
        has_background = mode in ("signal", "series") and self.stage_key in ("raw", "filtered")
        self.baseline_btn.configure(state="normal" if has_background else "disabled")
        self.chart_menu.entryconfigure(self.background_menu_index, state="normal" if has_background else "disabled")
        self.manual = (bool(item) and mode in ("signal", "series") and self.stage_key != "ppm"
                       and item["role"] != "blank" and not self.gallery.get())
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
        baseline = self.baseline.get() and self.series_layer_visible("baseline")
        key = (view, unit, baseline)
        if key != self.cache_key:
            self.chart, self.data = chart_data(self.session, *view, self.colors, unit, baseline)
            self.cache_key = key
        return replace(self.chart, log=self.log.get())

    def series_layer_visible(self, layer):
        return self.mode.get() != "series" or self.series_layers[layer].get()

    def _toggle_series_preload(self):
        self._series_motion.set_preload(self.series_preload.get())
        self.redraw()

    def reset_zoom(self, *_):
        self.bounds = None
        self.redraw()

    def screen_plan(self, chart, width, height):
        if chart.joined:
            limits = self.bounds or (chart.x[0], chart.x[-1])
            if not self.series_layer_visible("curves"):
                return RenderPlan(width, height, {}, limits, self._series_yrange, chart.colors)
            count = bisect_right(chart.x, limits[1]) - bisect_left(chart.x, limits[0])
            if count > width:
                current = self._series_source
                if current is None or current[0] is not chart.x or current[1] is not chart.series or current[2] != chart.log:
                    self._series_motion.retain_if_equal(chart.x, chart.series, chart.log)
                    self._series_motion.prime(chart.x, chart.series, chart.log)
                    self._series_source = chart.x, chart.series, chart.log
                moving = self._zoom_idle is not None
                window = self._series_motion.preview if moving else self._series_motion.window
                prepared = window(limits, width)
                if prepared is not None:
                    plan = chart.plan_from_curves(width, height, limits, prepared, fast=moving)
                    self._series_yrange = plan.ylim
                    return plan
        # Keep adjacent samples for drawing across the edge, but never snap
        # the viewport to the sampling grid during a continuous gesture.
        plan = crop(chart, self.bounds).plan(width, height)
        if chart.joined:
            self._series_yrange = plan.ylim
        if self.bounds and plan.xlim[0] <= self.bounds[0] < self.bounds[1] <= plan.xlim[1]:
            return replace(plan, xlim=self.bounds)
        return plan

    def range_x(self, start, span):
        lo, hi = self.chart.x[0], self.chart.x[-1]
        self.bounds = bound_x(start, span, (lo, hi))
        if self.chart.joined:
            if self._zoom_idle is not None:
                self.root.after_cancel(self._zoom_idle)
            self._zoom_idle = self.root.after(110, self._finish_series_zoom)
        self.redraw()

    def _finish_series_zoom(self):
        self._zoom_idle = None
        if self.mode.get() == "series":
            self.redraw()

    def bind_zoom(self):
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.canvas.bind(event, self.zoom)
        self.canvas.bind("<Double-Button-1>", self.reset_zoom)
        if self.canvas.tk.call("tk", "windowingsystem") == "aqua":
            from .tk_trackpad import attach
            attach(self.canvas, self.trackpad)
        try:
            self.canvas.bind("<TouchpadScroll>", self._touchpad_scroll)
        except tk.TclError:
            pass  # Tk 8.6 only reports MouseWheel.

    def _touchpad_scroll(self, event):
        dx, dy = self.canvas.tk.call("tk::PreciseScrollDeltas", event.delta)
        if self.trackpad(event.x, event.y, dx=int(dx), dy=int(dy)):
            return "break"

    def trackpad(self, x, y, **motion):
        p = self.plan
        if (not p or self.drag or self.chart is None or len(self.chart.x) < 2
                or not LEFT <= x <= LEFT+p.width or not TOP <= y <= TOP+p.height):
            return False
        times = self.chart.x
        extent = (times[0], times[-1])
        bounds = self.bounds or extent
        target = trackpad_view(bounds, extent, p.width, x-LEFT, **motion)
        if target != bounds and bisect_right(times, target[1]) - bisect_left(times, target[0]) >= 2:
            self.bounds = None if target == extent else target
            self.redraw()
        return True

    def zoom(self, event):
        if not self.plan or self.drag:
            return
        wheel = getattr(event, "num", None) not in (4, 5)
        if wheel and not event.delta:
            return
        if (wheel and self.canvas.tk.call("tk", "windowingsystem") == "aqua"
                and abs(event.delta) < 120):
            if self.trackpad(event.x, event.y, dy=event.delta):
                return "break"
            return
        ratio = max(0, min(1, (event.x-LEFT)/self.plan.width))
        if wheel:
            delta = event.delta
        else:
            delta = 120 if event.num == 4 else -120
        self.scale(1 / wheel_factor(delta), ratio)
        return "break"

    def scale(self, factor, ratio=.5):
        if not self.plan or self.chart is None:
            return
        lo, hi = self.bounds or self.plan.xlim
        x = self.chart.x
        span = min(x[-1]-x[0], max((x[-1]-x[0])/(len(x)-1), (hi-lo)*factor))
        left, right = zoom_x((lo, hi), (hi-lo)/span, ratio)
        self.range_x(left, right-left)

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
        if event.y < TOP and self.mode.get() == "series":
            for center, index in getattr(self, "series_labels", ()):
                if abs(event.x-center) <= 8:
                    from .tk_processing import select_measurement
                    bounds = self.bounds
                    select_measurement(self, index)
                    self.bounds = bounds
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
            stamp = min(hi, max(lo, self.plan.viewport.time_at(point-LEFT))) - self.region_offset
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
            view = axis(lo, hi, self.plan.width).pan(self.drag[1]-event.x)
            self.range_x(view.start, hi-lo)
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
                a, i = self.session.analysis, self.index
                start, end = [a.trace(i)["time"][j] for j in pair]
                try:
                    self.contract.dispatch("set_blank_window", index=i, begin=start, end=end,
                                           anchor=a.items[i].get("blank_anchor", False), clear_exclusions=False)
                except ValueError as exc:
                    return self.error(exc)
                bounds = self.bounds
                self.refresh()
                self.bounds = bounds
            else:
                self.edit(key, pair)

    def change_mask(self, index, pair=None):
        try:
            self.contract.dispatch("edit_exclusion", index=self.index, position=index,
                                   span=None if pair is None else list(pair))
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
        from .display.axis import timeline_labels
        self.series_labels = []
        segments = self.data.get("segments", ())
        px = lambda t: LEFT + plan.x(t)
        names = self.series_layer_visible("measurements")
        intervals = self.series_layer_visible("regions")
        labels = timeline_labels(segments, self.index, px, LEFT, LEFT+plan.width, 16) if names or intervals else ()
        stamps = self.data.get("x", ())
        for s in segments:
            if "origin" in s:
                self.region_offset = stamps[s["offset"]] - s["origin"]
        for s, left, right, center, label, active, ink in labels:
            if active and intervals:
                c.create_rectangle(left, TOP, right, TOP+plan.height, fill="#f3e8fc", outline="")
            elif intervals and s.get("windows"):
                for key, color in (("bg", "#eef0f6"), ("signal", "#e2f1ef")):
                    if s["windows"].get(key):
                        x1, x2 = [px(stamps[s["offset"]+j]) for j in s["windows"][key]]
                        if x2 > left and x1 < right:
                            c.create_rectangle(max(left, x1), TOP, min(right, x2), TOP+plan.height,
                                               fill=color, outline="", tags="passive")
            if not names:
                continue
            c.create_rectangle(left, TOP-5, right, TOP-2, fill=ink, outline="")
            if abs(center-label) > 1:
                c.create_line(center, TOP-5, label, TOP-11, fill=ink)
            if not self.series_labels or label-self.series_labels[-1][0] >= 12:
                self.series_labels.append((label, s["index"]))
                name = s["name"]
                c.create_text(label, TOP-10, angle=90, anchor="w", text=name if len(name)<=6 else name[:5]+"…",
                              fill=ink, font=(FONT, 8))
        if self.series_layer_visible("baseline") and not self.heat.get() and not self.separate.get():
            self.draw_background(plan)
        if not intervals:
            return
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
            if segments:
                color = "#d7d1ec" if key == "bg" else "#c1d5e0"
            region = c.create_rectangle(left, TOP, right, TOP+plan.height, fill=color, outline="")
            if not segments:
                c.tag_lower(region)
            for x in (x1, x2):
                if left <= x <= right:
                    c.create_line(x, TOP, x, TOP+plan.height, fill="#8e7bb3", dash=(3, 4))
            ink = "#6856aa" if key == "bg" else "#007869"
            width = min(right-left, 9*len(label)+30)
            middle = (left+right)/2
            y = TOP+12 if segments else TOP-12
            c.create_rectangle(middle-width/2, y-10, middle+width/2, y+10, fill="#f6fcfd", outline=ink)
            c.create_text(middle, y, text="↔ "+label if width > 8*len(label)+14 else "↔", fill=ink)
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
        intensity = axis(low, high, 1)
        for row, (key, points) in enumerate(plan.curves.items()):
            y = TOP+row*step
            cells = {}
            for point in points:
                if point and plan.xlim[0] <= point[0] <= plan.xlim[1]:
                    x = int(plan.x(point[0])//3)
                    cells[x] = max(cells.get(x, low), point[1])
            for x, value in cells.items():
                k = max(0, min(1, intensity.x(value)))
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
        self.d = desktop
        self.session = desktop.session
        t = desktop.text
        self.title(t("Сравнение измерений", "Compare measurements"))
        self.geometry("900x540")
        self.bind("<Escape>", lambda _: self.destroy())
        self.log = tk.BooleanVar(self, desktop.log.get())
        footer = ttk.Frame(self, padding=8)
        footer.pack(side="bottom", fill="x")
        ttk.Button(footer, text=t("Закрыть", "Close"), command=self.destroy).pack(side="right")
        left = ttk.Frame(self, padding=8)
        left.pack(side="left", fill="y")
        self.channel = ttk.Combobox(left, state="readonly", values=list(desktop.colors))
        self.channel.set(next(iter(desktop.channels.selection()), next(iter(desktop.colors))))
        self.channel.pack(fill="x")
        self.channel.bind("<<ComboboxSelected>>", self.paint)
        ttk.Checkbutton(left, text=t("Лог Y", "Log Y"), variable=self.log, command=self.paint).pack()
        ttk.Label(left, text=t("Найти измерение", "Find measurement")).pack(anchor="w")
        self.search = tk.StringVar(self)
        ttk.Entry(left, textvariable=self.search).pack(fill="x")
        toolbar = ttk.Frame(left)
        toolbar.pack(fill="x", pady=4)
        ttk.Button(toolbar, text=t("Все", "All"), width=4, command=lambda: self.bulk(True)).pack(side="left")
        ttk.Button(toolbar, text=t("Снять", "Clear"), width=5, command=lambda: self.bulk(False)).pack(side="left")
        ttk.Button(toolbar, text=t("Из выделения", "From selection"), command=self.add_selection).pack(side="right")
        self.list = tk.Listbox(left, selectmode="extended", exportselection=False)
        self.list.pack(fill="both", expand=True)
        self.ids = []
        self.selected = {desktop.index}
        self.list.bind("<<ListboxSelect>>", self.selection_changed)
        self.canvas = ChartCanvas(self, bg="white", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self.paint)
        self.search.trace_add("write", self.filter)
        self.filter()

    def filter(self, *_):
        self.list.delete(0, "end")
        query = self.search.get().strip().casefold()
        self.ids = []
        for i, item in enumerate(self.session.analysis.items):
            caption = f"{i+1}   {item['name']}"
            if query not in caption.casefold():
                continue
            row = len(self.ids)
            self.ids.append(i)
            self.list.insert("end", caption)
            self.list.itemconfigure(row, foreground=PALETTE[i % len(PALETTE)])
            if i in self.selected:
                self.list.select_set(row)
        self.paint()

    def selection_changed(self, *_):
        self.selected.difference_update(self.ids)
        self.selected.update(self.ids[row] for row in self.list.curselection())
        self.paint()

    def bulk(self, enabled):
        if enabled:
            self.selected.update(self.ids)
        else:
            self.selected.difference_update(self.ids)
        self.filter()

    def add_selection(self):
        if self.session is self.d.session:
            self.selected.update(int(key) for key in self.d.samples.selection() if key.isdigit())
            self.filter()

    def paint(self, *_):
        from .presentation import raw_chart
        from .display.axis import ticks
        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width()-110, c.winfo_height()-75
        if min(w, h) <= 0:
            return
        channel = self.channel.get()
        series = []
        for i in sorted(self.selected):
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
            for pt in chain(p.projected(channel), (None,)):
                if pt is not None:
                    line.extend((80+pt[0], 30+pt[1]))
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
        options = self.d.graph_options
        for x, label in ticks(xlim, w//90, step=options["x_step"], ordinary=True):
            c.create_text(80+p.x(x), 45+h, text=label)
        for y, label in ticks(ylim, h//55, self.log.get(), notation=options["y_notation"]):
            c.create_text(72, 30+p.y(y), anchor="e", text=label)
        c.create_text(80+w/2,h+64,text="t, s")
