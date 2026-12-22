"""Tk presentation of the shared handbook, result explanation and reading pages."""
import tkinter as tk
from tkinter import ttk

from . import help_model, result_explanation as calculation
from .language import tr


class ContextHelp:
    def __init__(self, desktop):
        self.desktop = desktop
        self.root = desktop.root
        self.enabled = False
        self.handbook = self.card = None
        self.tag = f"AblateHelp{id(self)}"
        self.root.bind_class(self.tag, "<ButtonPress>", self.click)
        self.root.bind_class(self.tag, "<Double-Button-1>", self.consume)
        self.root.bind_class(self.tag, "<ButtonRelease>", self.consume)
        self.root.bind_class(self.tag, "<B1-Motion>", self.consume)
        self.root.bind_class(self.tag, "<MouseWheel>", self.consume)
        self.root.bind_class(self.tag, "<Motion>", self.hover)
        self.root.bind_class(self.tag, "<Enter>", self.hover)
        self.root.bind_class(self.tag, "<KeyPress>", self.key)
        self.root.bind_class(self.tag, "<KeyRelease>", self.consume)
        self.root.bind_all("<Map>", self.map_widget, add=True)
        self.root.bind_all("<Shift-F1>", self.toggle, add=True)

    def text(self, key):
        return self.desktop.text(*help_model.UI_TEXT[key])

    def invoke(self, section, **request):
        spec = self.desktop.contract.ui["help"]
        command = spec["calculation"]["readings"] if section == "readings" else spec[section]["command"]
        return self.desktop.contract.dispatch(command, **request)

    def attach(self, menu):
        spec = self.desktop.ui["help"]["inspect"]
        self.menu = menu
        menu.add_checkbutton(label=help_model.label(spec, self.desktop.lang), accelerator=spec["shortcut"],
                             variable=self._mode(), command=self.toggle)

    def _mode(self):
        self.checked = tk.BooleanVar(self.root)
        return self.checked

    def intercept(self, key, action):
        def invoke():
            if self.enabled and key != "help":
                return self.inspect(key)
            return action()
        return invoke

    def toggle(self, _event=None):
        self.set_enabled(not self.enabled)
        return "break"

    def set_enabled(self, enabled):
        if self.enabled == enabled:
            return
        self.enabled = enabled
        self.checked.set(enabled)
        key = self.desktop.ui["help"]["inspect"]["toolbar_action"]
        button = self.desktop.buttons[key]
        button.configure(style="Open.TButton" if enabled else "Bar.TButton")
        from .tk_icons import set_icon
        set_icon(self.desktop, button, self.desktop.ui["actions"][key]["icon"], enabled)
        if enabled:
            self.cursor = self.root.cget("cursor")
            self.root.configure(cursor="question_arrow")
            self.desktop.status.set(self.text("on"))
            self._visit(self.root)
        else:
            self.root.configure(cursor=self.cursor)
            if self.card is not None and self.card.winfo_exists():
                self.card.dismiss()
            if self.desktop.status.get() == self.text("on"):
                self.desktop.status.set("")
        if self.handbook is not None and self.handbook.winfo_exists():
            self.handbook.update_mode()

    def _visit(self, widget):
        self.map_widget(widget=widget)
        for child in widget.winfo_children():
            self._visit(child)

    def map_widget(self, event=None, *, widget=None):
        widget = event.widget if event is not None else widget
        if not isinstance(widget, tk.Misc):
            return
        if self.tag not in widget.bindtags():
            widget.bindtags((self.tag, *widget.bindtags()))

    def _inspectable(self, widget):
        key = self.desktop.ui["help"]["inspect"]["toolbar_action"]
        return self.enabled and all(not getattr(node, "_help_window", False)
                                    and node is not self.desktop.buttons[key]
                                    for node in self._ancestors(widget))

    def consume(self, event):
        return "break" if self._inspectable(event.widget) else None

    def key(self, event):
        if self.enabled and (event.keysym == "Escape" or (event.keysym == "F1" and event.state & 1)):
            self.set_enabled(False)
            return "break"
        if not self._inspectable(event.widget):
            return None
        if event.keysym == "F1":
            self.show()
        return "break"

    def _target(self, widget, event, *, resolve_cell=True):
        widget = getattr(widget, "_help_anchor", None) or widget
        for node in self._ancestors(widget):
            if isinstance(node, tk.Toplevel) or node is self.root:
                break
            if pick := getattr(node, "_help_cell", None):
                x, y = event.x_root - node.winfo_rootx(), event.y_root - node.winfo_rooty()
                if resolve_cell and node.identify_region(x, y) == "cell":
                    return node, pick(int(node.identify_row(y)), int(node.identify_column(x)[1:])-1)
                return node, "results"
            topic = getattr(node, "_help_topic", "")
            if topic:
                return node, topic
            if isinstance(node, ttk.Notebook):
                try:
                    return node, node.tab(f"@{event.x},{event.y}", "text")
                except tk.TclError:
                    pass
            if isinstance(node, (tk.Button, ttk.Button, ttk.Checkbutton, ttk.Radiobutton, ttk.Menubutton, ttk.Label)):
                label = node.cget("text").strip()
                if label:
                    return node, label
        return widget, "help"

    @staticmethod
    def _ancestors(widget):
        while widget is not None:
            yield widget
            widget = widget.master

    def click(self, event):
        if not self._inspectable(event.widget):
            return None
        if event.num == 1:
            anchor, target = self._target(event.widget, event)
            point = event.x_root, event.y_root
            if isinstance(target, dict):
                self.explain(target, anchor=anchor, point=point)
            else:
                self.inspect(target, anchor=anchor, point=point)
        return "break"

    def hover(self, event):
        if self._inspectable(event.widget):
            anchor, _ = self._target(event.widget, event, resolve_cell=False)
            self._panel(anchor.winfo_toplevel()).highlight(anchor)

    def show(self, target=None, *, caption="", note=""):
        if self.handbook is None or not self.handbook.winfo_exists():
            self.handbook = Handbook(self)
        if target is not None:
            self.handbook.open_topic(target, caption, note)
        self.handbook.deiconify()
        self.handbook.lift()
        return self.handbook

    def _panel(self, parent):
        if self.card is not None and self.card.winfo_exists() and self.card.master is not parent:
            self.card.destroy()
        if self.card is None or not self.card.winfo_exists():
            self.card = HelpCard(parent, self)
        return self.card

    def _card(self, parent=None, anchor=None, point=None):
        parent = parent or (anchor.winfo_toplevel() if anchor is not None else self.root)
        card = self._panel(parent)
        if point is None:
            point = ((anchor.winfo_rootx() + anchor.winfo_width() // 2,
                      anchor.winfo_rooty() + anchor.winfo_height() // 2)
                     if anchor is not None else parent.winfo_pointerxy())
        card.point = point[0] - parent.winfo_rootx(), point[1] - parent.winfo_rooty()
        card.highlight(anchor)
        return card

    def inspect(self, target, parent=None, *, anchor=None, point=None, caption="", note=""):
        article = self.invoke("inspect", target=str(target)[:256])
        return self._card(parent, anchor, point).article(article, caption, note)

    def explain(self, selection, parent=None, *, anchor=None, point=None):
        target = selection.get("target")
        caption, note = selection.get("caption", ""), selection.get("note", "")
        if target is None:
            return self.inspect(selection["topic"], parent, anchor=anchor, point=point, caption=caption, note=note)
        try:
            report = self.invoke("calculation", target=target)
        except (ValueError, KeyError, OSError, RuntimeError, ArithmeticError) as exc:
            return self.inspect(selection["topic"], parent, anchor=anchor, point=point, caption=caption, note=str(exc))
        return self._card(parent, anchor, point).calculation(report, note)


class _HelpWindow(tk.Toplevel):
    _help_window = True

    def __init__(self, parent, controller, title, width, height):
        super().__init__(parent)
        self.controller = controller
        self.title(title + " · Ablate")
        self.geometry(f"{min(width, self.winfo_screenwidth()-45)}x{min(height, self.winfo_screenheight()-90)}")
        self.minsize(460, 320)
        self.configure(background=controller.desktop.palette["panel"])
        self.bind("<Escape>", self.escape)
        self.bind("<F1>", lambda _: controller.show())
        self.body = ttk.Frame(self, padding=10)
        self.body.pack(fill="both", expand=True)

    def escape(self, _event):
        if self.controller.enabled:
            self.controller.set_enabled(False)
        else:
            self.destroy()
        return "break"

    def copy(self, text):
        self.clipboard_clear()
        self.clipboard_append(text)

    def text_area(self, parent):
        p = self.controller.desktop.palette
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        box = tk.Text(frame, wrap="word", padx=10, pady=8, font="TkDefaultFont",
                      borderwidth=0, background=p["base"], foreground=p["text"],
                      selectbackground=p["selected"], selectforeground=p["text"], state="disabled")
        scroll = ttk.Scrollbar(frame, command=box.yview)
        box.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        box.pack(fill="both", expand=True)
        return box

    @staticmethod
    def write(box, text):
        box.configure(state="normal")
        box.delete("1.0", "end")
        box.insert("end", text)
        box.configure(state="disabled")


class Handbook(_HelpWindow):
    def __init__(self, controller):
        t = controller.text
        super().__init__(controller.root, controller, t("title"), 930, 630)
        action = ttk.Frame(self.body)
        action.pack(fill="x", side="bottom", pady=(8, 0))
        self.mode = ttk.Button(action, command=controller.toggle)
        self.mode.pack(side="left")
        ttk.Button(action, text=t("close"), command=self.destroy).pack(side="right")
        split = ttk.Panedwindow(self.body, orient="horizontal")
        split.pack(fill="both", expand=True)
        nav, page = ttk.Frame(split, width=272), ttk.Frame(split, padding=(6, 0, 0, 0))
        split.add(nav, weight=0)
        split.add(page, weight=1)
        ttk.Label(nav, text=t("search"), wraplength=255).pack(anchor="w")
        self.query = tk.StringVar(self)
        ttk.Entry(nav, textvariable=self.query, width=31).pack(fill="x", pady=(3, 6))
        p = controller.desktop.palette
        listing = ttk.Frame(nav)
        listing.pack(fill="both", expand=True)
        self.list = tk.Listbox(listing, width=30, exportselection=False, font="TkDefaultFont",
                               borderwidth=0, background=p["base"], foreground=p["text"],
                               selectbackground=p["selected"], selectforeground=p["text"])
        scroll = ttk.Scrollbar(listing, command=self.list.yview)
        self.list.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.list.pack(fill="both", expand=True)
        self.heading = ttk.Label(page, style="Head.TLabel", padding=(6, 5))
        self.heading.pack(anchor="w")
        self.related = ttk.Combobox(page, state="readonly")
        self.related.pack(side="bottom", fill="x", pady=(5, 0))
        self.related.bind("<<ComboboxSelected>>", self._related)
        self.box = self.text_area(page)
        self.query.trace_add("write", self.refresh)
        self.list.bind("<<ListboxSelect>>", self.select)
        self.ids = []
        self.update_mode()
        self.refresh()

    def update_mode(self):
        spec = self.controller.desktop.ui["help"]["inspect"]
        name = self.controller.text("off") if self.controller.enabled else help_model.label(spec, self.controller.desktop.lang)
        self.mode.configure(text=name + " · " + spec["shortcut"])

    def refresh(self, *_):
        articles = self.controller.invoke("browse", query=self.query.get()[:256])
        self.ids = [a["id"] for a in articles]
        self.list.delete(0, "end")
        for article in articles:
            self.list.insert("end", article["title"])
        if self.ids:
            self.list.selection_set(0)
            self.open_topic(self.ids[0])
        else:
            self.heading.configure(text=self.controller.text("empty"))
            self.related.configure(values=(), state="disabled")
            self.related.set("")
            self.write(self.box, "")

    def select(self, _event):
        selected = self.list.curselection()
        if selected:
            self.open_topic(self.ids[selected[0]])

    def _related(self, _event):
        i = self.related.current()
        if i >= 0:
            self.open_topic(self.related_ids[i])

    def open_topic(self, target, caption="", note=""):
        article = self.controller.invoke("inspect", target=str(target)[:256])
        self.heading.configure(text=article["title"])
        self.write(self.box, "\n\n".join(filter(None, (tr(caption), tr(note), help_model.article_text(article)))))
        self.related_ids = [a["id"] for a in article["related"]]
        self.related.configure(values=[a["title"] for a in article["related"]],
                               state="readonly" if self.related_ids else "disabled")
        self.related.set(self.controller.desktop.text("Связанные темы", "Related topics") if self.related_ids else "")
        if article["id"] in self.ids:
            pos = self.ids.index(article["id"])
            self.list.selection_clear(0, "end")
            self.list.selection_set(pos)
            self.list.see(pos)


class HelpCard(tk.Frame):
    _help_window = True
    text_area = _HelpWindow.text_area

    def __init__(self, parent, controller):
        palette = controller.desktop.palette
        super().__init__(parent, background=palette["panel"], highlightbackground=palette["edge"],
                         highlightthickness=1)
        self.controller = controller
        self.anchor = None
        self.point = (0, 0)
        self.expanded = False
        self.outline = [tk.Frame(parent, background=palette["accent"], takefocus=False) for _ in range(4)]
        self.resize_binding = parent.bind("<Configure>", self._resize, add=True)

    def destroy(self):
        self.master.unbind("<Configure>", self.resize_binding)
        for edge in self.outline:
            if edge.winfo_exists():
                edge.destroy()
        super().destroy()

    def dismiss(self):
        self.place_forget()
        for edge in self.outline:
            edge.place_forget()

    def close(self):
        self.dismiss()
        self.controller.set_enabled(False)

    def _resize(self, event):
        if event.widget is self.master:
            if any(edge.winfo_manager() == "place" for edge in self.outline):
                self.highlight(self.anchor)
            if self.winfo_manager() == "place":
                self.place_card(self.expanded)

    def highlight(self, anchor):
        parent = self.master
        self.anchor = anchor
        if anchor is not None and anchor.winfo_exists() and anchor.winfo_viewable() and anchor is not parent:
            x, y = anchor.winfo_rootx()-parent.winfo_rootx(), anchor.winfo_rooty()-parent.winfo_rooty()
            w, h = anchor.winfo_width(), anchor.winfo_height()
            for edge, rect in zip(self.outline, ((x, y, w, 2), (x, y+h-2, w, 2),
                                                 (x, y, 2, h), (x+w-2, y, 2, h)), strict=True):
                edge._help_anchor = anchor
                edge.place(x=rect[0], y=rect[1], width=rect[2], height=rect[3])
                edge.lift()
            self.lift()
        else:
            for edge in self.outline:
                edge.place_forget()

    def place_card(self, readings=False):
        self.expanded = readings
        parent = self.master
        x, y, w, h = help_model.card_geometry(parent.winfo_width(), parent.winfo_height(), *self.point,
                                               readings=readings)
        self.place(x=x, y=y, width=w, height=h)
        self.lift()
        return self

    def _reset(self, title):
        for widget in self.winfo_children():
            widget.destroy()
        body = ttk.Frame(self, padding=8)
        body.pack(fill="both", expand=True)
        head = ttk.Frame(body)
        head.pack(fill="x")
        ttk.Button(head, text=self.controller.text("close"), command=self.close).pack(side="right")
        ttk.Label(head, text=title, style="Head.TLabel", wraplength=285).pack(side="left", fill="x", expand=True)
        return body

    def article(self, article, caption, note):
        box = self.text_area(self._reset(article["title"]))
        box.configure(state="normal")
        box.tag_configure("section", font="TkHeadingFont")
        for lead in filter(None, (caption, note)):
            box.insert("end", tr(lead) + "\n\n")
        for section in article["sections"]:
            if section["title"]:
                box.insert("end", section["title"] + "\n", "section")
            box.insert("end", section["text"] + "\n\n")
        box.configure(state="disabled")
        return self.place_card()

    def calculation(self, report, note):
        t = self.controller.text
        body = self._reset(report["title"])
        action = ttk.Frame(body)
        action.pack(side="bottom", fill="x", pady=(5, 0))
        if report["sources"]:
            ttk.Button(action, text=t("readings"), command=lambda: self.readings(report, note)).pack(side="left")
        box = self.text_area(body)
        ttk.Button(action, text=t("copy"), command=lambda: self.copy(box.get("1.0", "end-1c"))).pack(side="right")
        text = calculation.explanation_text(report, self.controller.desktop.lang)
        _HelpWindow.write(box, text + ("\n\n" + tr(note) if note else ""))
        return self.place_card()

    def copy(self, text):
        self.clipboard_clear()
        self.clipboard_append(text)

    def readings(self, report, note):
        body = self._reset(self.controller.text("readings"))
        ReadingPages(body, self.controller, report["sources"], lambda: self.calculation(report, note))
        self.place_card(readings=True)


class ReadingPages:
    def __init__(self, body, controller, sources, back):
        t = controller.text
        self.controller = controller
        self.sources = sources
        self.source = ttk.Combobox(body, state="readonly", values=[s["title"] for s in sources])
        self.source.current(0)
        self.source.pack(fill="x")
        self.source.bind("<<ComboboxSelected>>", lambda _: self.load(0))
        self.file = ttk.Label(body)
        self.file.pack(anchor="w", pady=4)
        action = ttk.Frame(body)
        action.pack(side="bottom", fill="x", pady=(6, 0))
        self.prev = ttk.Button(action, text=t("previous"), command=lambda: self.load(self.offset-self.size))
        self.next = ttk.Button(action, text=t("next"), command=lambda: self.load(self.offset+self.size))
        self.prev.pack(side="left")
        self.next.pack(side="left", padx=6)
        self.status = ttk.Label(action)
        self.status.pack(side="left")
        ttk.Button(action, text=t("calculation"), command=back).pack(side="right")
        frame = ttk.Frame(body)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        self.grid = ttk.Treeview(frame, show="headings")
        self.grid.grid(row=0, column=0, sticky="nsew")
        fx = ttk.Scrollbar(frame, orient="horizontal", command=self.grid.xview)
        fy = ttk.Scrollbar(frame, orient="vertical", command=self.grid.yview)
        fx.grid(row=1, column=0, sticky="ew")
        fy.grid(row=0, column=1, sticky="ns")
        self.grid.configure(xscrollcommand=fx.set, yscrollcommand=fy.set)
        self.load(0)

    def load(self, offset):
        source = self.sources[self.source.current()]
        self.file.configure(text=source["file"])
        self.grid.delete(*self.grid.get_children())
        try:
            page = self.controller.invoke("readings", source=source, offset=max(0, offset))
        except (ValueError, KeyError, OSError, RuntimeError, ArithmeticError) as exc:
            self.prev.state(["disabled"])
            self.next.state(["disabled"])
            self.status.configure(text=str(exc))
            return
        self.offset, self.size = page["offset"], len(page["rows"])
        self.status.configure(text=f"{self.offset+1}–{self.offset+self.size} / {page['total']}")
        self.prev.state(["!disabled" if self.offset else "disabled"])
        self.next.state(["!disabled" if self.offset + self.size < page["total"] else "disabled"])
        ids = [f"c{i}" for i in range(len(page["columns"]))]
        self.grid.configure(columns=ids)
        for col, title in zip(ids, page["columns"]):
            self.grid.heading(col, text=title)
            self.grid.column(col, width=max(70 if col == "c0" else 130, len(title)*9), minwidth=45)
        for values in page["rows"]:
            self.grid.insert("", "end", values=[calculation.display(v) for v in values])
        self.grid.yview_moveto(0)

