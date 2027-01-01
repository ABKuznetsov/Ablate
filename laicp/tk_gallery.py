"""Tk drawing of the same visible recording tiles as the Qt desktop."""
import tkinter as tk
from tkinter import ttk

from .display.gallery import Gallery, SCALES, TILE
from .navigation import axis
from .display.series import Chart
from .language import tr
from .notation import isotope, shown
from .shell import SIGNAL_STAGES
from .tk_chart import ChartCanvas


class GalleryView(ttk.Frame):
    def __init__(self, desktop):
        super().__init__(desktop.canvas)
        self.d = desktop
        self.key = self.data = None
        self.channels = ()
        controls = ttk.Frame(self)
        controls.pack(fill="x", pady=(0, 5))
        def choice(values, width):
            widget = ttk.Combobox(controls, width=width, state="readonly", values=values)
            widget.pack(side="left", padx=2)
            if values:
                widget.current(0)
            widget.bind("<<ComboboxSelected>>", self.refresh)
            return widget
        self.channel = choice([], 11)
        self.mode = choice([tr(v) for v in SIGNAL_STAGES.values()], 23)
        self.scale = choice([tr(v) for v in SCALES.values()], 16)
        self.group = tk.BooleanVar(self)
        ttk.Checkbutton(controls, text=tr("Группа"), variable=self.group, command=self.refresh).pack(side="left")
        self.grid_canvas = c = ChartCanvas(self, highlightthickness=0, bg="white", yscrollincrement=24)
        scroll = ttk.Scrollbar(self, orient="vertical", command=self.scroll)
        scroll.pack(side="right", fill="y")
        c.configure(yscrollcommand=scroll.set)
        c.pack(fill="both", expand=True)
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            c.bind(event, lambda e: self.scroll("scroll", -3 if e.delta > 0 or e.num == 4 else 3, "units"))
        c.bind("<Configure>", self.paint)
        c.bind("<Button-1>", self.select)
        c.bind("<Double-Button-1>", lambda e: self.select(e, True))

    def scroll(self, *args):
        self.grid_canvas.yview(*args)
        self.paint()

    def select(self, event, activate=False):
        if not self.data:
            return
        pos = int(self.grid_canvas.canvasy(event.y)//TILE)*self.cols + int(event.x//self.width)
        if not 0 <= pos < len(self.data.rows):
            return
        from .tk_processing import select_measurement
        index = self.data.rows[pos][0]
        if activate:
            self.d.mode.set("signal")
        select_measurement(self.d, index)
        if activate:
            key = self.channels[self.channel.current()]
            if self.d.channels.exists(key):
                self.d.channels.selection_set(key)
                self.d.channels.focus(key)

    def refresh(self, *_):
        d = self.d
        if not d.colors:
            return
        a = d.session.analysis
        keys = tuple(d.colors)
        if keys != self.channels:
            self.channels = keys
            self.channel.configure(values=[isotope(k) for k in keys])
            active = d.channels.focus()
            self.channel.current(keys.index(active) if active in keys else 0)
        channel = self.channels[self.channel.current()]
        mode = list(SIGNAL_STAGES)[self.mode.current()]
        scale = list(SCALES)[self.scale.current()]
        indices = tuple(sorted(d.visible_ids))
        if self.group.get() and d.samples.exists(str(d.index)):
            parent = d.samples.parent(str(d.index))
            indices = tuple(int(i) for i in d.samples.get_children(parent))
        key = (a, indices, channel, mode, scale, d.unit.get())
        if key != self.key:
            try:
                self.data = Gallery(*key, d.colors[channel])
                self.key = key
            except (ArithmeticError, ValueError) as exc:
                self.key = self.data = None
                d.status.set(str(exc))
            self.grid_canvas.yview_moveto(0)
        self.paint()

    def paint(self, *_):
        c = self.grid_canvas
        c.delete("all")
        if not self.data:
            return
        self.cols = max(1, c.winfo_width()//235)
        self.width = c.winfo_width()/self.cols
        n = len(self.data.rows)
        c.configure(scrollregion=(0, 0, c.winfo_width(), ((n+self.cols-1)//self.cols)*TILE))
        first = max(0, int(c.canvasy(0)//TILE)*self.cols)
        last = min(n, (int(c.canvasy(c.winfo_height())//TILE)+1)*self.cols)
        for pos in range(first, last):
            self.tile(pos, *self.data.rows[pos])

    def tile(self, pos, i, item, times, values, lo, hi):
        c = self.grid_canvas
        x, y = pos%self.cols*self.width + 10, pos//self.cols*TILE + 6
        w, h = self.width-20, TILE-69
        if w < 20:
            return
        current = i == self.d.index
        c.create_rectangle(x-6, y, x+w+6, y+TILE-10, fill="#f9f5ff" if current else "white",
                           outline="#8544b6" if current else "#d7dce8", width=2 if current else 1)
        title = f"{i+1}  {item['name']}"
        c.create_text(x, y+13, anchor="w", text=title[:int(w//8)], fill="#64279b" if current else "#29384c")
        if lo is None:
            c.create_text(x+w/2, y+69, text=tr("Нет данных канала"))
            return
        axes = self.data.axes(times, lo, hi)
        if not axes:
            return
        span, low, high, factor = axes
        c.create_text(x, y+30, anchor="w", text=f"{shown(lo,4)}  …  {shown(hi,4)}  {self.data.unit}", fill="#50617a")
        top = y+41
        def px(t):
            return x + axis(0, span, w).x(t-times[0])
        for key, color in (("bg", "#e7ebfa"), ("signal", "#dff4ef")):
            if item.get(key) and item.get("role") != "blank":
                a, b = item[key]
                c.create_rectangle(px(times[a]), top, px(times[b]), top+h, fill=color, outline="")
        c.create_line(x, top+h, x+w, top+h, fill="#bcc6d6")
        c.create_text(x, top+h+10, anchor="w", text="0", fill="#50617a")
        c.create_text(x+w, top+h+10, anchor="e", text=shown(span,4)+tr(" с"), fill="#50617a")
        chart = Chart("", times, {"y": values}, {"y": self.data.color}, {}, "", "", joined=True)
        curve = chart.plan(int(w), h).curves["y"]
        path = []
        for point in curve:
            if point is None:
                if len(path) >= 4:
                    c.create_line(path, fill=self.data.color)
                path.clear()
            else:
                path.extend((px(point[0]), top + h - axis(low, high, h).x(point[1]/factor)))
        if len(path) >= 4:
            c.create_line(path, fill=self.data.color)

