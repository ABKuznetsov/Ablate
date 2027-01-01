"""Three-pane desktop, responsive commands and channel strip for Tk."""
import json
from pathlib import Path
import tkinter as tk
from tkinter import font, ttk

from .file_io import write_file
from . import shell_plugins, units, ui_schema, standards_workflow
from .review import inclusion_actions
from . import tk_navigation
from .language import tr
from .shell import Shell
from .ui_chart import caption
from .notation import isotope
from .tk_workbench import invoke
from .tk_chart import ChartCanvas


def _path():
    return shell_plugins._profile() / "tk-windows.json"


def _read_sizes():
    try:
        data = json.loads(_path().read_bytes())
        if isinstance(data, dict):
            return {k:v for k,v in data.items() if isinstance(v, int) and 0 <= v < 16000}
    except (ValueError, OSError):
        pass
    return {}


def remember(d):
    if not d.root.winfo_ismapped():
        return
    sizes = dict(left=d.nav.winfo_width() if str(d.nav) in d.body.panes() else d.left_size,
                 right=d.inspector.winfo_width(), hidden=int(d.hide_left))
    if d.root.state() == "normal":
        sizes.update(width=d.root.winfo_width(), height=d.root.winfo_height())
    try:
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        write_file(path, json.dumps(sizes).encode())
    except OSError:
        pass


def _panel(parent, d):
    p = d.palette
    return tk.Frame(parent, bg=p["panel"], highlightbackground=p["edge"], highlightthickness=1)


def _group(parent, d, side="left"):
    frame = _panel(parent, d)
    frame.configure(highlightbackground=d.palette["accent"], padx=2, pady=2)
    frame.pack(side=side, padx=4)
    return frame


def _controls(d, bar):
    t = d.text
    groups = []
    def button(parent, item):
        key = item["id"]
        from .tk_icons import set_icon
        icon = ""
        caption = ui_schema.label(item, d.lang, short=True)
        full = "" if item["compact"] else " " + caption
        help_key = d.ui["help"]["inspect"]["toolbar_action"]
        if item["kind"] == "menu":
            widget = ttk.Menubutton(parent, text=full, menu=d.menus[key], width=0, style="Bar.TMenubutton")
        else:
            widget = ttk.Button(parent, width=0, text=full,
                                command=d.context_help.toggle if key == help_key else d.actions[key],
                                style="Open.TButton" if item.get("primary") else "Bar.TButton")
        widget._help_topic = key
        set_icon(d, widget, item["icon"], item.get("primary", False))
        widget.pack(side="left", padx=1)
        if not item["compact"]:
            groups.append((widget, icon, full))
        return widget

    d.buttons = ui_schema.render_groups(d.ui, lambda group: _group(bar, d, group["side"]), button)

    def hover(widget, text):
        widget.bind("<Enter>", lambda e: d.hint.configure(text=text))
        widget.bind("<Leave>", lambda e: d.hint.configure(text=d.summary))
    for key, widget in d.buttons.items():
        spec = d.ui["actions"][key]
        inspect = d.ui["help"]["inspect"]
        if key == inspect["toolbar_action"]:
            spec = inspect
        hover(widget, ui_schema.label(spec, d.lang) + "   " + spec["shortcut"])

    def adapt(event):
        face = font.nametofont("TkDefaultFont", root=d.root)
        total = sum(g.winfo_reqwidth()+10 for g in bar.winfo_children())
        for widget, icon, label in groups:
            total -= face.measure(widget.cget("text")) - face.measure(icon)
        for widget, icon, label in groups:
            cost = face.measure(label) - face.measure(icon) + 2
            expand = total + cost < event.width - 12
            if expand:
                total += cost
            desired = label if expand else icon
            if widget.cget("text") != desired:
                widget.configure(text=desired)
    bar.bind("<Configure>", adapt)

    info = ttk.Frame(d.root, padding=(10, 0, 10, 4))
    info.pack(fill="x")
    d.summary = ""
    d.hint = ttk.Label(info, text="", foreground=d.palette["accent"])
    labels = [t(v, {"wt": "wt. %", "gt": "g/t"}.get(k, v)) for k, v in units.UNITS.items()]
    select = ttk.Combobox(info, width=7, state="readonly", values=labels)
    select.current(list(units.UNITS).index(d.unit.get()))
    select.bind("<<ComboboxSelected>>", lambda _: d.unit.set(list(units.UNITS)[select.current()]))
    d.unit.trace_add("write", lambda *_: select.current(list(units.UNITS).index(d.unit.get())))
    select.pack(side="right", padx=(6, 0))
    for cmd in reversed(d.ui["review"]):
        name = ui_schema.label(d.ui["actions"][cmd], d.lang, short=True)
        from .tk_icons import set_icon
        tool = ttk.Button(info, text=" "+name, width=0, style="Bar.TButton", command=d.actions[cmd])
        set_icon(d, tool, d.ui["actions"][cmd]["icon"])
        tool.pack(side="right", padx=2)
    d.next_action = ttk.Button(info, width=0, style="Bar.TButton", command=lambda: tk_navigation.review_next(d))
    d.next_action.pack(side="right", padx=2)
    d.hint.pack(side="left", expand=True, fill="x")


def _spark(d, index):
    y = d.session.plots[index]
    width, height = 43, 18
    image = tk.PhotoImage(master=d.root, width=width, height=height)
    if y:
        high, low = max(y), min(y)
        scale = (high - low) or 1
        previous = None
        for x in range(width):
            p = y[round(x*(len(y)-1)/(width-1))]
            row = int((height-2)*((high-p)/scale))
            if previous is None:
                previous = row
            image.put(d.palette["accent"], to=(x, min(row, previous), x+1, 1+max(row, previous)))
            previous = row
    return image


def _navigation(d):
    t = d.text
    nav = d.nav
    header = ttk.Frame(nav, padding=(7, 5))
    header.pack(fill="x")
    d.project_label = ttk.Label(header, text="Ablate", style="Head.TLabel")
    d.project_edit = ttk.Button(header, text="✎", style="Inspector.TButton", width=3, command=lambda: d.rename(series=True))
    d.project_edit.pack(side="right")
    d.project_label.pack(side="left", fill="x", expand=True)
    d.filter = tk.StringVar(nav)
    find = ttk.Entry(nav, textvariable=d.filter, width=13)
    find.pack(fill="x", padx=6, pady=3)
    d.root.bind("<Control-Shift-L>", lambda e: find.focus_set())
    d.filter.trace_add("write", lambda *_: samples(d))
    d.filter_type = ttk.Combobox(nav, state="readonly", width=13, values=list(d.navigation["filters"].values()))
    d.filter_type.current(0)
    d.filter_type.pack(fill="x", padx=6, pady=(0, 5))
    d.filter_type.bind("<<ComboboxSelected>>", lambda e: samples(d))
    row = ttk.Frame(nav)
    row.pack(fill="x", padx=6, pady=(0, 5))
    d.favorites = tk.BooleanVar(nav)
    ttk.Checkbutton(row, text="♥", style="Toolbutton", variable=d.favorites,
                    command=lambda: samples(d)).pack(side="right", padx=(4, 0))
    d.grouping = ttk.Combobox(row, state="readonly", width=9,
                              values=[tr(label) for label in d.navigation["groups"].values()])
    d.grouping.current(list(d.navigation["groups"]).index(d.navigation["group"]))
    d.grouping.pack(side="left", fill="x", expand=True)
    d.grouping.bind("<<ComboboxSelected>>", lambda e: samples(d))
    ttk.Button(nav, text=t("Параметры измерения…", "Measurement properties…"), width=1,
               command=lambda: invoke(d, "parameters")).pack(side="bottom", fill="x", padx=4, pady=4)
    d.demo_label = ttk.Label(nav, text=t("Демо  ·  синтетические данные", "Demo  ·  synthetic data"),
                             style="Demo.TLabel", anchor="center")
    d.count = ttk.Label(nav, style="Muted.TLabel", padding=(6, 4))
    d.count.pack(side="bottom", fill="x")
    d.samples = ttk.Treeview(nav, height=6, show="tree", selectmode="extended")
    d.samples._help_topic = "project"
    d.samples.column("#0", width=126, minwidth=60)
    d.samples.tag_configure("section", foreground=d.palette["text"], font="TkHeadingFont")
    for state in ("attention", "partial", "qc_warning", "unchecked"):
        d.samples.tag_configure(state, foreground=d.palette["warning"])
    for state in ("error", "not_calculated"):
        d.samples.tag_configure(state, foreground=d.palette["mask"])
    d.samples.tag_configure("excluded", foreground=d.palette["muted"])
    def describe(event):
        d.hint.configure(text=d.tips.get(d.samples.identify_row(event.y), d.summary))
    d.samples.bind("<Motion>", describe)
    d.samples.bind("<Leave>", lambda _: d.hint.configure(text=d.summary))
    scroll = ttk.Scrollbar(nav, command=d.samples.yview)
    d.samples.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    d.samples.pack(fill="both", expand=True)
    d.samples.bind("<<TreeviewSelect>>", d.select)
    d.samples.bind("<Button-3>", lambda e: tree_menu(d, e))
    d.samples.bind("<Double-1>", lambda e: invoke(d, "parameters")
                   if d.samples.identify_row(e.y).isdigit() else None)
    d.sparks, d.tips = {}, {}
    d.raw = None
    d.last_nav = None


def tree_menu(d, event):
    tree, t = d.samples, d.text
    target = tree.identify_row(event.y)
    if not target:
        return
    if not target.isdigit():
        tree.selection_set(tree.get_children(target))
    elif target not in tree.selection():
        tree.selection_set(target)
        tree.focus(target)
    ids = [int(x) for x in tree.selection() if x.isdigit()]
    if not ids:
        return
    if len(ids) == 1 and d.index != ids[0]:
        from .tk_processing import select_measurement
        select_measurement(d, ids[0])
    def move(key):
        try:
            d.contract.dispatch("move_measurements", indices=list(ids), destination=key)
            d.index = d.contract.dispatch("select_measurement", index=ids[0])
            d.refresh()
            if key in ("reference", "comparison"):
                d.status.set(t("Откройте «Стандарты» и назначьте материал.", "Open Standards to assign the material."))
        except ValueError as exc:
            d.error(exc)
    menu = tk.Menu(tree, tearoff=False)
    if len(ids) == 1:
        menu.add_command(label=t("Параметры измерения…", "Measurement properties…"), command=lambda: invoke(d, "parameters"))
        menu.add_command(label=t("Привязка эталонов…", "Reference assignments…"), command=lambda: invoke(d, "bindings"))
        menu.add_command(label=t("Переименовать…", "Rename…"), command=d.rename)
    options = tk.Menu(menu, tearoff=False)
    menu.add_cascade(label=t("Переместить в", "Move to"), menu=options)
    for key, names in standards_workflow.DESTINATIONS.items():
        enabled = any(standards_workflow.group(d.session.analysis, i) != key for i in ids)
        options.add_command(label=t(*names), state="normal" if enabled else "disabled",
                            command=lambda dest=key: move(dest))
    if len(ids) == 1 and d.session.analysis.items[ids[0]].get("role") == "blank":
        from .tk_blank_editor import tk_dialog
        menu.add_command(label=t("Обработка бланка…", "Edit blank…"), command=lambda: tk_dialog(d, ids[0]))
    else:
        menu.add_command(label=t("Авто · выделенные", "Auto · selected"), command=lambda: d.edit("selected"))
    menu.add_command(label=t("Стандарты…", "Standards…"), command=lambda: invoke(d, "calibration"))

    def include(subset, flag):
        try:
            Shell(d.session).include_regions(subset, flag)
            d.refresh()
            text = t("Включено в расчёт", "Included in analysis") if flag else t("Исключено из расчёта", "Excluded from analysis")
            d.status.set(f"{text} · {len(subset)}")
        except ValueError as exc:
            d.error(exc)

    for enabled, targets in inclusion_actions(d.session.analysis, ids):
        title = t("Вернуть в расчёт", "Include in analysis") if enabled else t("Исключить из расчёта", "Exclude from analysis")
        menu.add_command(label=f"{title} ({len(targets)})", command=lambda subset=targets, flag=enabled: include(subset, flag))
    if len(ids) == 1:
        if d.contract.enabled("duplicate_region"):
            menu.add_command(label=t("Добавить интервал", "Add region"), command=lambda: d.edit_region("duplicate_region"))
        if d.contract.enabled("remove_region"):
            menu.add_command(label=t("Убрать из серии", "Remove from series"), command=lambda: d.edit_region("remove_region"))
    tk_navigation.mark_menu(d, menu, ids)
    try:
        menu.tk_popup(event.x_root, event.y_root)
    finally:
        menu.grab_release()
        menu.destroy()


def samples(d, force=False):
    if not getattr(d, "resetting", False):
        tk_navigation.draw_tree(d, _spark, force)


def _strip(d, parent):
    t, p = d.text, d.palette
    row = ttk.Frame(parent)
    row.pack(fill="x", padx=3, pady=4)
    def popup():
        d.channels.winfo_toplevel().deiconify()
        d.channels.winfo_toplevel().lift()
    ttk.Button(row, text=caption("channels", d.lang), width=0, command=popup).pack(side="left")
    win = tk.Toplevel(d.root)
    win.withdraw()
    win.title(t("Каналы", "Channels"))
    win.protocol("WM_DELETE_WINDOW", win.withdraw)
    win.bind("<Escape>", lambda e: win.withdraw())
    win.geometry("310x480")
    def show_notation():
        from tkinter import messagebox
        from .notation import notation_guide
        messagebox.showinfo(t("Как читать обозначения", "Reading isotope labels"), notation_guide(d.lang), parent=win)
    ttk.Button(win, text=t("Как читать обозначения", "Reading isotope labels"), command=show_notation).pack(
        side="bottom", fill="x", padx=5, pady=5)
    d.channels = d.tree(win, t("Каналы · Ctrl / Shift", "Channels · Ctrl / Shift"), "extended")
    d.channels.bind("<<TreeviewSelect>>", lambda e: (chips(d), d.redraw()))
    d.channel_filter = tk.StringVar(row)
    txt = ttk.Entry(row, width=13, textvariable=d.channel_filter)
    txt.pack(side="left", padx=4)
    txt.bind("<Escape>", lambda _: d.channel_filter.set(""))
    d.channel_filter.trace_add("write", lambda *_: chips(d))
    def all_channels():
        ids = d.channels.get_children()
        d.channels.selection_set(ids[:1] if len(d.channels.selection()) == len(ids) else ids)
    d.all = ttk.Button(row, width=0, text=t("Все", "All"), command=all_channels)
    d.all.pack(side="right", padx=(3, 0))
    d.strip = tk.Canvas(row, height=28, width=10, highlightthickness=0, bg=p["base"], xscrollincrement=16)
    d.strip.pack(side="left", fill="x", expand=True)
    d.strip.bind("<MouseWheel>", lambda e: d.strip.xview_scroll(-2 if e.delta > 0 else 2, "units"))
    d.strip.bind("<Button-4>", lambda e: d.strip.xview_scroll(-2, "units"))
    d.strip.bind("<Button-5>", lambda e: d.strip.xview_scroll(2, "units"))
    d.strip_font = font.nametofont("TkDefaultFont", root=d.root).copy()
    d.strip_font.configure(size=max(9, d.strip_font.cget("size")-1), weight="bold")
    def select(event):
        tags = d.strip.gettags("current")
        if tags:
            k = tags[0]
            if k not in d.channels.selection() or len(d.channels.selection()) > 1:
                d.channels.selection_toggle(k)
            d.channels.focus(k)
    d.strip.bind("<Button-1>", select)
    # Restore the previous status only if no other command has replaced the hint.
    previous = current = None
    def hover(event):
        nonlocal previous, current
        from .notation import isotope_hint
        tag = d.strip.gettags("current") if event.type == tk.EventType.Motion else ()
        if current and d.status.get() != current:
            previous = current = None
        if tag and tag[0] in d.colors:
            if current is None:
                previous = d.status.get()
            current = isotope_hint(tag[0], d.lang)
            if d.status.get() != current:
                d.status.set(current)
        elif current is not None:
            d.status.set(previous)
            previous = current = None
    d.strip.bind("<Motion>", hover)
    d.strip.bind("<Leave>", hover)


def chips(d):
    p, canvas, face = d.palette, d.strip, d.strip_font
    canvas.delete("all")
    from .groups import channel_matches
    filt = d.channel_filter.get().strip()
    selected = set(d.channels.selection())
    ids = d.channels.get_children()
    left = 2
    for key in ids:
        if filt and not channel_matches(key, filt):
            continue
        color = d.colors[key] if key in selected else p["base"]
        r, g, b = canvas.winfo_rgb(color)
        ink = "#141414" if (r*.299+g*.587+b*.114)>30000 else "#ffffff"
        label = isotope(key)
        right = left + face.measure(label) + 12
        canvas.create_rectangle(left, 3, right, 25, fill=color, outline=color if key in selected else p["edge"],
                                tags=(key,))
        canvas.create_text((left+right)/2, 14, text=label, fill=ink, font=face, tags=(key,))
        left = right + 5
    canvas.configure(scrollregion=(0, 0, left, 28))
    d.all.configure(text=d.text("Один", "One") if ids and len(selected)==len(ids) else d.text("Все", "All"))


def _insert_navigation(d):
    d.body.insert(d.nav_index if d.nav_index < len(d.body.panes()) else "end", d.nav, weight=0)


def toggle(d):
    pane, left = d.body, d.nav
    if str(left) in pane.panes():
        d.left_size = max(160, left.winfo_width())
        pane.forget(left)
        d.hide_left = True
    else:
        _insert_navigation(d)
        d.hide_left = False
    restore(d, reset=False)


def restore(d, reset=True):
    pane = d.body
    if reset:
        d.left_size, _, d.right_size = d.workspace_defaults
        if str(d.nav) not in pane.panes():
            d.hide_left = True
            return toggle(d)
    w = pane.winfo_width()
    if w < 250:
        return
    form = min(d.right_size, max(240, w - 415))
    nav = min(d.left_size, max(135, w - form - 435))
    panes = pane.panes()
    if panes[0] == str(d.inspector):
        if len(panes) == 3:
            pane.sashpos(1, w - nav)
        pane.sashpos(0, form)
    else:
        pane.sashpos(len(panes)-2, w - form)
        if len(panes) == 3:
            pane.sashpos(0, nav if d.nav_index == 0 else w - form - nav)
            pane.sashpos(1, w - form)


class TkInterpreter:
    """Defer child creation until the parent exists. The SDK traverses bottom up."""

    def __init__(self, desktop):
        self.d = desktop
        self.sizes = _read_sizes()

    def component(self, node, children):
        d = self.d
        def build(parent):
            kind = node["type"]
            if kind == "column":
                for child in children:
                    child(parent)
                return parent
            if kind == "commands":
                from .tk_workbench import attach
                d.ui = node["ui"]
                attach(d)
                bar = ttk.Frame(parent, padding=(4, 7, 4, 5))
                bar.pack(fill="x")
                _controls(d, bar)
                ttk.Label(parent, textvariable=d.status, style="Bar.TLabel").pack(side="bottom", fill="x")
                return bar
            if kind == "split_horizontal":
                sizes = {panel["id"]: width for panel, width in zip(node["children"], node["sizes"])}
                d.workspace_defaults = sizes["project"], sizes["analysis"], sizes["parameters"]
                left, _, right = d.workspace_defaults
                if "sizes" in d.ui["defaults"]:
                    self.sizes.pop("left", None)
                    self.sizes.pop("right", None)
                d.left_size = max(150, min(520, self.sizes.get("left", left)))
                d.right_size = max(240, min(590, self.sizes.get("right", right)))
                body = d.body = ttk.Panedwindow(parent, orient="horizontal")
                body.pack(fill="both", expand=True, padx=7, pady=(0, 5))
                widgets = [child(body) for child in children]
                if d.spec["layout"] == "right" and "sidebar" not in d.ui["defaults"]:
                    widgets.remove(d.nav)
                    widgets.insert(widgets.index(d.center) + 1, d.nav)
                d.nav_index = widgets.index(d.nav)
                for widget in widgets:
                    if widget is not d.nav or not d.hide_left:
                        body.add(widget, weight=int(widget is d.center))
                return body
            if kind == "tree":
                d.navigation = node["navigation"]
                d.nav = _panel(parent, d)
                _navigation(d)
                return d.nav
            if kind == "split_vertical":
                d.center = ttk.Panedwindow(parent, orient="vertical")
                for child in children:
                    widget = child(d.center)
                    if widget is not None:
                        d.center.add(widget, weight=1)
                return d.center
            if kind == "plot":
                d.chart_spec = node["controls"]
                panel = _panel(parent, d)
                d.chart_bar = ttk.Frame(panel)
                d.chart_bar.pack(fill="x", padx=4, pady=(4, 0))
                _strip(d, panel)
                d.chart_options = ttk.Frame(panel)
                d.chart_options.pack(fill="x", padx=4, pady=(0, 5))
                d.canvas = ChartCanvas(panel, width=350, height=210, background="white", highlightthickness=0)
                d.canvas._help_topic = "plot"
                d.canvas.pack(fill="both", expand=True, padx=6, pady=(0, 6))
                d.chart_controls()
                d.swatches = {}
                return panel
            if kind == "table":
                # Created on demand so the unmarked series can open without calculating.
                d.open_table = d.actions["series_results"]
                return None
            if kind == "form":
                from .tk_inspector import Inspector
                d.inspector = Inspector(d, parent, intervals=node["intervals"], tabs=node["tabs"],
                                        processing=node["processing"])
                _interval_buttons(d, node["intervals"])
                return d.inspector
            raise ValueError(f"Unknown layout node {kind}")
        return build


def _interval_buttons(d, spec):
    actions = d.inspector.actions
    actions.columnconfigure(tuple(range(spec["columns"])), weight=1, uniform="intervals")
    d.controls = []
    for item in spec["buttons"]:
        key, title = item["id"], ui_schema.label(item, d.lang)
        btn = ttk.Radiobutton(actions, style="Mask.Toolbutton" if item.get("role")=="danger" else "Toolbutton",
                              text=title, variable=d.tool, value=key, command=d.arm, width=1)
        btn._help_topic = "masks" if key == "mask" else "intervals"
        btn.grid(row=item["row"], column=item["column"], columnspan=item["colspan"], sticky="ew", padx=2, pady=2)
        if key == "mask":
            d.mask_btn = btn
        else:
            d.controls.append(btn)
    title = ui_schema.label(spec["controls"]["auto"], d.lang)
    auto = ttk.Button(actions, text=title + "…", width=1, command=d.open_auto)
    auto._help_topic = "auto_intervals"
    auto.grid(row=2, column=0, columnspan=spec["columns"], sticky="ew", padx=2, pady=2)
    d.controls.append(auto)


def create(d):
    root = d.root
    interpreter = TkInterpreter(d)
    sizes = interpreter.sizes
    w = min(max(820, sizes.get("width", 1470)), root.winfo_screenwidth()-60)
    h = min(max(510, sizes.get("height", 880)), root.winfo_screenheight()-90)
    root.geometry(f"{w}x{h}")
    d.hide_left = bool(sizes.get("hidden", w < 1040))
    d.contract.render(interpreter)(root)
    from .tk_workbench import apply_actions
    d.contract.subscribe(lambda patch: apply_actions(d, patch.actions))
    body, nav = d.body, d.nav
    root.bind("<Escape>", lambda event: d.cancel())
    first = True
    def size(event):
        nonlocal first
        if first and event.width > 400:
            first = False
            root.after_idle(lambda: restore(d, False))
        if event.width < 965 and str(nav) in body.panes():
            body.forget(nav)
        elif event.width >= 1010 and not d.hide_left and str(nav) not in body.panes():
            _insert_navigation(d)
            restore(d, False)
    body.bind("<Configure>", size)
