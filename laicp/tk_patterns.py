"""Tk adapter for the same element plot and numeric series as Qt."""
from dataclasses import replace
from pathlib import Path
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, ttk

from . import element_patterns as ep, folders, notation, pattern_style as fmt
from .tk_processing import _Choice, _line


def _button(parent, text, cmd, side="left"):
    widget = ttk.Button(parent, width=0, text=text, command=cmd)
    widget.pack(side=side, padx=2)
    return widget


def paint(canvas, figure):
    """Use the figure's publication layout including gaps and tick locations."""
    canvas.delete("all")
    if not figure:
        return
    w, h = canvas.winfo_width(), canvas.winfo_height()
    k, dx, dy = figure.project(w, h)
    for kind, coords, ink, size, data in figure.parts:
        xy = [v*k + (dy if i % 2 else dx) for i, v in enumerate(coords)]
        if kind == "text":
            text, anchor, vertical = data
            x, y = xy
            shift = size*k*.35
            canvas.create_text(x-shift if vertical else x, y if vertical else y-shift, text=text,
                               anchor={"start":"w", "middle":"center", "end":"e"}[anchor], fill=ink,
                               font=(figure.font, -max(1, round(size*k))), angle=90 if vertical else 0)
        elif kind == "circle":
            x, y = xy
            r = size*k
            canvas.create_oval(x-r,y-r,x+r,y+r,fill=ink,outline=ink,width=.4)
        elif data:
            canvas.create_polygon(*xy, fill=data, outline=ink if size else "", width=max(.5, size*k))
        else:
            dash = {"dash":(5,3), "dot":(1,2)}.get(kind)
            canvas.create_line(*xy, fill=ink, width=max(.6,size*k),
                               dash=tuple(max(1,round(v*k)) for v in dash) if dash else None)


class _Appearance(ttk.Frame):
    def __init__(self, panes, dialog):
        super().__init__(panes, width=285, padding=(7,2))
        self.dialog = dialog
        self.fields, self.values = {}, fmt.defaults()
        self.custom = fmt.load()
        t = dialog.t
        heading = _line(self)
        ttk.Label(heading,text=t("Оформление", "Appearance"),style="Head.TLabel").pack(side="left")
        _button(heading,t("Сбросить","Reset"),lambda: self.apply(fmt.defaults()),"right")
        self.preset = _Choice(_line(self),fmt.preset_names(t,self.custom),"paper",27)
        self.preset.bind("<<ComboboxSelected>>", self.select)
        _button(_line(self), t("Сохранить как мой формат","Save as my preset"), self.remember)
        tabs = ttk.Notebook(self)
        tabs.pack(fill="both", expand=True)
        choices = fmt.options(t)
        for tab, groups in fmt.pages(t):
            page = ttk.Frame(tabs)
            tabs.add(page, text=tab)
            canvas = tk.Canvas(page, width=255, height=235, highlightthickness=0,
                               bg=ttk.Style(self).lookup("TFrame","background") or self.winfo_toplevel().cget("background"))
            scroll = ttk.Scrollbar(page,command=canvas.yview)
            canvas.configure(yscrollcommand=scroll.set)
            scroll.pack(side="right",fill="y")
            canvas.pack(side="left",fill="both",expand=True)
            stack = ttk.Frame(canvas, padding=4)
            slot = canvas.create_window((0,0),window=stack,anchor="nw")
            canvas.bind("<Configure>",lambda e,c=canvas,i=slot:c.itemconfigure(i,width=e.width))
            stack.bind("<Configure>",lambda e,c=canvas:c.configure(scrollregion=c.bbox("all")))
            for heading, items in groups:
                ttk.Label(stack,text=heading,style="Head.TLabel").pack(anchor="w", pady=5)
                for k,text in items:
                    if k == "dpi":
                        continue
                    val = self.values[k]
                    parent = ttk.Frame(stack)
                    parent.pack(fill="x",pady=2)
                    wide = k in ("x_label","y_label","title")
                    if type(val) is not bool:
                        ttk.Label(parent,text=text).pack(side="top" if wide else "left",anchor="w")
                    if k in choices:
                        field = _Choice(parent,choices[k],val,12)
                        field.pack_configure(fill="x",expand=True,padx=(3,0))
                        field.bind("<<ComboboxSelected>>",self.changed)
                    elif type(val) is bool:
                        field = tk.BooleanVar(self,val)
                        ttk.Checkbutton(parent,text=text,variable=field,command=self.changed).pack(anchor="w")
                    else:
                        field = tk.StringVar(self,str(val))
                        if k in fmt.RANGES:
                            lo,hi,step = fmt.RANGES[k]
                            w = ttk.Spinbox(parent, from_=lo, to=hi, increment=step,textvariable=field,width=7)
                        else:
                            w = ttk.Entry(parent,textvariable=field,width=8)
                        w.pack(side="right",fill="x",expand=wide)
                        field.trace_add("write",self.changed)
                    self.fields[k] = field
                    if k == "y_max":
                        _button(_line(stack),t("Автомасштаб Y","Auto Y range"),
                                lambda:self.apply({"y_min":"","y_max":""}))
        self.updating = False
        self.error = ""

    def select(self, *_):
        if self.preset.key() != "custom":
            self.apply(fmt.preset(self.preset.key(),self.custom))

    def apply(self, values):
        self.updating = True
        for key,v in values.items():
            w = self.fields.get(key)
            if isinstance(w,_Choice):
                w.choose(v)
            elif w is not None:
                w.set(v)
            else:
                self.values[key] = v
        self.updating = False
        self.changed()

    def changed(self, *_):
        if self.updating:
            return
        self.error = ""
        for key,w in self.fields.items():
            v = w.key() if isinstance(w,_Choice) else w.get()
            if key in fmt.RANGES:
                lo,hi,_ = fmt.RANGES[key]
                try:
                    v = type(fmt.DEFAULTS[key])(v.replace(",","."))
                    if not lo <= v <= hi:
                        raise ValueError()
                except ValueError:
                    self.error = self.dialog.t("Допустимый диапазон", "Allowed range") + f"  {lo} – {hi}"
                    break
            self.values[key] = v
        self.preset.choose(fmt.matching(self.values,self.custom))
        self.dialog.queue()

    def remember(self):
        if self.error:
            return
        try:
            self.custom = fmt.save(self.values)
            names = fmt.preset_names(self.dialog.t,self.custom)
            self.preset.keys_by_index = tuple(names)
            self.preset.configure(values=list(names.values()))
            self.preset.choose("saved")
        except OSError as exc:
            messagebox.showerror("Ablate",str(exc),parent=self)


class PatternDialog(tk.Toplevel):
    def __init__(self, desktop):
        super().__init__(desktop.root)
        self.d = desktop
        picked = [int(x) for x in desktop.samples.selection() if x.isdigit()]
        self.book = b = ep.Book(desktop.session.analysis, desktop.lang, desktop.index, picked, desktop.unit.get())
        self.t = t = b.t
        self.title(t("Анализ по элементам", "Element plots") + "  ·  Ablate")
        self.geometry(f"{min(1200,self.winfo_screenwidth()-60)}x{min(800,self.winfo_screenheight()-96)}")
        self.minsize(750, 520)
        self.bind("<Escape>", lambda _: self.destroy())
        self.delay = self.poll = self.future = self.fig = None
        self.bind("<Destroy>", self.closed)
        self.enabled = set(b.channels)
        self.order = b.channels.copy()
        top = _line(self)
        self.mode = _Choice(top, {k:t(*v) for k,v in ep.MODES.items()}, b.mode, 30)
        _button(top,t("Оформление","Appearance"), self.toggle_panel,"right")
        self.ratio_box, self.pair_box = ttk.Frame(top), ttk.Frame(top)
        ttk.Label(self.ratio_box, text=t("Делить на", "Divide by")).pack(side="left")
        self.norm = _Choice(self.ratio_box, {k: notation.isotope(k) for k in b.channels} or {"":"—"},
                            b.denominator, 10)
        self.pair = _Choice(self.pair_box, b.pairs, None, 30)
        footer = ttk.Frame(self, padding=8)
        footer.pack(side="bottom", fill="x")
        _button(footer, t("Закрыть", "Close"), self.destroy, "right")
        self.downloads = [_button(footer, "SVG…", lambda: self.save("svg"), "right"),
                          _button(footer, "OriginPro…", lambda: self.save("origin"), "right"),
                          _button(footer, t("Данные CSV…", "Data CSV…"), lambda: self.save("csv"), "right")]
        self.status = tk.StringVar(self)
        ttk.Label(footer, textvariable=self.status).pack(side="left", fill="x", expand=True)
        self.panes = panes = ttk.Panedwindow(self, orient="horizontal")
        panes.pack(fill="both", expand=True, padx=8)
        side = ttk.Panedwindow(panes, orient="vertical", width=290)
        panes.add(side, weight=0)
        right = ttk.Frame(panes)
        panes.add(right, weight=1)
        self.appearance = _Appearance(panes, self)
        panes.add(self.appearance, weight=0)
        fields = self.appearance.fields
        self.log = fields["log"]
        self.title_text = fields["title"]
        self.legend, self.legend_size = fields["legend"], fields["legend_size"]
        self.legend_position = (.97, .04)
        self.grab_offset = None
        self.preview = tk.Canvas(right, bg="white", highlightthickness=0, height=180, width=300)
        self.preview.pack(fill="both", expand=True)
        self.preview.bind("<ButtonPress-1>", self.press)
        self.preview.bind("<Motion>", self.move_legend)
        self.preview.bind("<ButtonRelease-1>", self.release)
        self.preview.bind("<Configure>", lambda _: paint(self.preview, self.fig))
        self.search, self.name = tk.StringVar(self), tk.StringVar(self)
        for first in (True, False):
            block = ttk.Frame(side)
            side.add(block, weight=1)
            header = _line(block)
            text = t("Измерения", "Measurements") if first else t("Каналы X", "X channels")
            ttk.Label(header, text=text, style="Head.TLabel").pack(side="left")
            _button(header, t("Снять","Clear"), lambda first=first: self.check(first, False), "right")
            _button(header, t("Все","All"), lambda first=first: self.check(first, True), "right")
            if first:
                ttk.Entry(block, textvariable=self.search).pack(fill="x", padx=2, pady=2)
                self.search.trace_add("write", lambda *_: self.populate_samples())
            tools = ttk.Frame(block, padding=3)
            tools.pack(side="bottom", fill="x")
            tree = ttk.Treeview(block, show="tree", height=7, selectmode="extended" if first else "browse")
            tree.column("#0", width=194)
            scroll = ttk.Scrollbar(block, command=tree.yview)
            tree.configure(yscrollcommand=scroll.set)
            scroll.pack(side="right", fill="y")
            tree.pack(fill="both", expand=True)
            tree.bind("<Button-1>", lambda e, first=first: self.toggle(e, first))
            tree.bind("<space>", lambda e, first=first: self.toggle(e, first))
            if first:
                self.samples = tree
                tree.bind("<<TreeviewSelect>>", self.controls)
                self.name_field = ttk.Entry(tools, textvariable=self.name, width=10)
                self.name_field.pack(side="left", fill="x", expand=True)
                self.name_field.bind("<KeyRelease>", lambda _: self.change(name=self.name.get()))
                self.shape = _Choice(tools, dict(enumerate(ep.SHAPES)), 0, 3)
                self.shape.bind("<<ComboboxSelected>>", lambda _: self.change(shape=self.shape.key()))
                _button(tools, t("Цвет","Color"), self.pick_color)
            else:
                self.channels = tree
                _button(tools,t("С графика","From plot"), self.visible)
                _button(tools, "↓", lambda: self.move_channel(1), "right")
                _button(tools, "↑", lambda: self.move_channel(-1), "right")
        for field in (self.mode, self.norm, self.pair):
            field.bind("<<ComboboxSelected>>", self.queue)
        self.populate_samples()
        if b.selected:
            key = str(min(b.selected))
            self.samples.selection_set(key)
            self.samples.see(key)
        self.queue()
        self.grab_set()

    def toggle_panel(self):
        if str(self.appearance) in self.panes.panes():
            self.panes.forget(self.appearance)
        else:
            self.panes.add(self.appearance, weight=0)

    def closed(self, event):
        if event.widget is self:
            for timer in (self.delay, self.poll):
                if timer:
                    self.after_cancel(timer)
            self.book.close()

    def sample_text(self, i):
        line = self.book.styles[i]
        key = str(i)
        if key not in self.swatches:
            self.swatches[key] = tk.PhotoImage(master=self, width=10, height=10)
        self.swatches[key].put(line.color, to=(0,0,10,10))
        text = ("☑" if i in self.book.selected else "☐") + f"  {ep.SHAPES[line.shape]}  №{i+1}   {line.name}"
        self.samples.item(key, image=self.swatches[key], text=text)

    def populate_samples(self):
        self.samples.delete(*self.samples.get_children())
        self.swatches = {}
        term = self.search.get().strip().casefold()
        for i, line in self.book.styles.items():
            if term in (str(i+1) + " " + line.name).casefold():
                self.samples.insert("", "end", iid=str(i))
                self.sample_text(i)

    def controls(self, *_):
        keys = self.samples.selection()
        self.name_field.configure(state="normal" if len(keys)==1 else "disabled")
        self.name.set(self.book.styles[int(keys[0])].name if len(keys)==1 else "")
        if keys:
            self.shape.choose(self.book.styles[int(keys[0])].shape)

    def change(self, **fields):
        for key in self.samples.selection():
            i = int(key)
            line = replace(self.book.styles[i], **fields)
            self.book.styles[i] = line if line.name.strip() else replace(line, name=self.book.names[i])
            self.sample_text(i)
        self.queue()

    def pick_color(self):
        if self.samples.selection():
            color = colorchooser.askcolor(parent=self)[1]
            if color:
                self.change(color=color)

    def move_channel(self, delta):
        if not self.channels.selection():
            return
        key = self.channels.selection()[0]
        order = list(self.channels.get_children())
        index = order.index(key) + delta
        if 0 <= index < len(order):
            i, j = self.order.index(key), self.order.index(order[index])
            self.order[i], self.order[j] = self.order[j], self.order[i]
            self.queue()

    def visible(self):
        self.enabled = set(self.d.channels.selection())
        self.queue()

    def check(self, first, on):
        if first:
            for key in self.samples.get_children():
                (self.book.selected.add if on else self.book.selected.discard)(int(key))
                self.sample_text(int(key))
        else:
            self.enabled = set(self.order) if on else set()
        self.queue()

    def toggle(self, event, first):
        tree = event.widget
        key = tree.focus() if event.keysym == "space" else tree.identify_row(event.y)
        if not key or first and event.keysym != "space" and event.x > 63:
            return
        if first:
            self.book.selected.symmetric_difference_update([int(key)])
            self.sample_text(int(key))
        else:
            self.enabled.symmetric_difference_update([key])
            tree.selection_set(key)
        self.queue()
        if not first or event.keysym == "space":
            return "break"

    def viewport(self):
        return self.fig.project(self.preview.winfo_width(), self.preview.winfo_height())

    def press(self, event):
        if self.fig:
            self.grab_offset = self.fig.grab(event.x, event.y, self.viewport())
            self.start_pos = event.x, event.y

    def move_legend(self, event):
        if not self.fig:
            return
        if self.grab_offset:
            _, (x, y, w, h) = self.fig.drag(event.x, event.y, self.viewport(), self.grab_offset)
            self.preview.delete("legend_move")
            self.preview.create_rectangle(x, y, x+w, y+h, outline="#8052be", dash=(4, 2), tags="legend_move")
        over = self.grab_offset or self.fig.grab(event.x, event.y, self.viewport())
        self.preview.configure(cursor="fleur" if over else "")

    def release(self, event):
        self.preview.delete("legend_move")
        grab, self.grab_offset = self.grab_offset, None
        if not grab or not self.fig:
            return
        x, y = self.start_pos
        if abs(event.x-x)+abs(event.y-y) > 3:
            self.legend_position, _ = self.fig.drag(event.x, event.y, self.viewport(), grab)
            self.legend.choose("manual")
            self.queue()

    def spec(self):
        return self.book.spec(sorted(self.book.selected), [k for k in self.order if k in self.enabled],
                              self.mode.key(), self.norm.key(), self.pair.key(), self.log.get(), False,
                              self.legend.key(), self.title_text.get(), self.appearance.values["width"], self.legend_size.key(),
                              self.legend_position, fmt.style(self.appearance.values))

    def queue(self, *_):
        spec = self.spec()
        self.ratio_box.pack_forget()
        self.pair_box.pack_forget()
        if spec.mode in ep.RATIOS:
            self.ratio_box.pack(side="left")
        elif spec.mode == "ppm":
            self.pair_box.pack(side="left")
        current = self.channels.selection()
        scroll = self.channels.yview()
        self.channels.delete(*self.channels.get_children())
        for key in self.order:
            if key != spec.denominator:
                self.channels.insert("", "end", iid=key,
                                     text=("☑   " if key in self.enabled else "☐   ") + notation.isotope(key))
        if current and self.channels.exists(current[0]):
            self.channels.selection_set(current)
            self.channels.focus(current[0])
        if scroll:
            self.channels.yview_moveto(scroll[0])
        if self.delay:
            self.after_cancel(self.delay)
        if self.poll:
            self.after_cancel(self.poll)
            self.poll = None
        if self.future:
            self.future.cancel()
        for button in self.downloads:
            button.configure(state="disabled")
        if self.appearance.error:
            self.status.set(self.appearance.error)
            self.delay = None
            return
        self.status.set(self.t("Построение…", "Preparing plot…"))
        self.delay = self.after(110, self.calculate)

    def calculate(self):
        self.delay = None
        self.future = self.book.pool.submit(self.book.compute, self.spec())
        self.finish()

    def finish(self):
        self.poll = None
        if not self.future.done():
            self.poll = self.after(40, self.finish)
            return
        try:
            self.fig = self.future.result()
            self.status.set(self.fig.status(self.book.lang))
            for button in self.downloads:
                button.configure(state="normal")
        except Exception as exc:
            self.fig = None
            self.status.set(str(exc))
        paint(self.preview, self.fig)

    def save(self, kind):
        if self.d.session.analysis is not self.book.a or not self.fig:
            return
        if kind == "origin":
            from .tk_publish import graph
            return graph(self.d, self.fig.origin(), self)
        from .tk_shell import _write
        stem = "elements-" + (self.spec().denominator or self.mode.key()) + ("-log" if self.log.get() else "")
        path = filedialog.asksaveasfilename(parent=self, initialdir=str(folders.last("figures")),
                    initialfile=stem+"."+kind, defaultextension="."+kind, filetypes=[(kind.upper(),"*."+kind)])
        if path:
            try:
                if Path(path).suffix.lower() != "."+kind:
                    raise ValueError(self.t("Ожидается расширение ", "Expected extension ")+"."+kind)
                _write(Path(path), self.fig.csv if kind == "csv" else self.fig.svg())
                folders.remember("figures", Path(path))
                self.status.set(self.t("Сохранено — ", "Saved — ") + Path(path).name)
            except (OSError, ValueError) as exc:
                messagebox.showerror(self.title(), str(exc), parent=self)
