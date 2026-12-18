"""Three-pane desktop, responsive commands and channel strip for Tk."""
import json
from pathlib import Path
import tkinter as tk
from tkinter import font, ttk

from . import shell_plugins, units, ui_schema, standards_workflow
from .review import inclusion_actions
from .shell import Shell, compose
from .ui_chart import caption
from .notation import isotope
from .tk_workbench import invoke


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
    from .tk_shell import _write
    if not d.root.winfo_ismapped():
        return
    sizes = dict(left=d.nav.winfo_width() if str(d.nav) in d.body.panes() else d.left_size,
                 right=d.inspector.winfo_width(), hidden=int(d.hide_left))
    if d.root.state() == "normal":
        sizes.update(width=d.root.winfo_width(), height=d.root.winfo_height())
    try:
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        _write(path, json.dumps(sizes).encode())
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


_ICONS = dict(hide_left="◧", folder="▱", save="▣", upload="↥", download="↧", undo="↶", redo="↷",
              timeline="▥", profile="⌁", cal="☷", table="▦", keyboard="⌨", search="⌕", periodic="▤", plugins="♧", settings="⚙",
              panels="◫", help="?")


def _controls(d, bar):
    t = d.text
    groups = []
    def button(parent, item):
        key = item["id"]
        icon = _ICONS.get(item["icon"], "•")
        caption = ui_schema.label(item, d.lang, short=True)
        full = icon if item["compact"] else icon + "  " + caption
        if item["kind"] == "menu":
            widget = ttk.Menubutton(parent, text=full, menu=d.menus[key], width=0)
        else:
            widget = ttk.Button(parent, width=0, text=full, command=d.actions[key],
                                style="Open.TButton" if item.get("primary") else "TButton")
        widget.pack(side="left", padx=1)
        if not item["compact"]:
            groups.append((widget, icon, full))
        return widget

    d.buttons = ui_schema.render_groups(d.ui, lambda group: _group(bar, d, group["side"]), button)
    d.navigation = [d.buttons[k] for k in ("undo", "redo")]

    def hover(widget, text):
        widget.bind("<Enter>", lambda e: d.hint.configure(text=text))
        widget.bind("<Leave>", lambda e: d.hint.configure(text=d.summary))
    for key, widget in d.buttons.items():
        spec = d.ui["actions"][key]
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
    for cmd in reversed(["series_results", *d.ui["review"]]):
        name = ui_schema.label(d.ui["actions"][cmd], d.lang, short=True)
        ttk.Button(info, text=name, width=0, command=d.actions[cmd]).pack(side="right", padx=2)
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
    d.project_label = ttk.Label(nav, text="Ablate", style="Head.TLabel", padding=(7, 5))
    d.project_label.pack(fill="x")
    d.filter = tk.StringVar(nav)
    find = ttk.Entry(nav, textvariable=d.filter, width=13)
    find.pack(fill="x", padx=6, pady=3)
    d.root.bind("<Control-l>", lambda e: find.focus_set())
    d.filter.trace_add("write", lambda *_: samples(d))
    d.filter_type = ttk.Combobox(nav, state="readonly", width=13, values=[
        t("Все измерения", "All measurements"), t("Без разметки", "Unmarked"),
        t("С разметкой", "Marked"), t("Исключены", "Excluded"), t("С масками", "With masks")])
    d.filter_type.current(0)
    d.filter_type.pack(fill="x", padx=6, pady=(0, 5))
    d.filter_type.bind("<<ComboboxSelected>>", lambda e: samples(d))
    ttk.Button(nav, text=t("Параметры измерения…", "Measurement properties…"), width=1,
               command=lambda: invoke(d, "parameters")).pack(side="bottom", fill="x", padx=4, pady=4)
    d.samples = ttk.Treeview(nav, height=6, show="tree", selectmode="extended")
    d.samples.column("#0", width=126, minwidth=60)
    d.samples.tag_configure("section", foreground=d.palette["accent"])
    scroll = ttk.Scrollbar(nav, command=d.samples.yview)
    d.samples.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    d.samples.pack(fill="both", expand=True)
    d.samples.bind("<<TreeviewSelect>>", d.select)
    d.samples.bind("<Button-3>", lambda e: tree_menu(d, e))
    d.samples.bind("<Double-1>", lambda e: invoke(d, "parameters")
                   if d.samples.identify_row(e.y).isdigit() else None)
    d.sparks = {}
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
    def move(key):
        try:
            standards_workflow.move(d.session, ids, key)
            d.index = ids[0]
            d.refresh()
            if key in ("reference", "comparison"):
                d.status.set(t("Откройте «Стандарты» и назначьте материал.", "Open Standards to assign the material."))
        except ValueError as exc:
            d.error(exc)
    menu = tk.Menu(tree, tearoff=False)
    options = tk.Menu(menu, tearoff=False)
    menu.add_cascade(label=t("Переместить в", "Move to"), menu=options)
    for key, names in standards_workflow.DESTINATIONS.items():
        enabled = any(standards_workflow.group(d.session.analysis, i) != key for i in ids)
        options.add_command(label=t(*names), state="normal" if enabled else "disabled",
                            command=lambda dest=key: move(dest))
    if len(ids) == 1 and d.session.analysis.items[ids[0]].get("role") == "blank":
        from .blank_editor import tk_dialog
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
    try:
        menu.tk_popup(event.x_root, event.y_root)
    finally:
        menu.grab_release()
        menu.destroy()


def samples(d, force=False):
    a, t, tree = d.session.analysis, d.text, d.samples
    query = d.filter.get().strip().casefold()
    code = d.filter_type.current()
    if not force and (a, query, code) == d.last_nav:
        return
    d.last_nav = (a, query, code)
    d.project_label.configure(text=d.path.stem if d.path else t("Измерения", "Measurements"))
    if d.raw is not d.session.plots:
        d.sparks.clear()
        d.raw = d.session.plots
    groups = {"spot": t("Точки", "Spots"), "profile": t("Профили", "Profiles"),
              "reference": t("Стандарты", "Standards"),
              "comparison": t("Образцы сравнения", "Comparison samples"), "blank": t("Холостые", "Blanks")}
    items = {g: [] for g in groups}
    marked = 0
    for i, item in enumerate(a.items):
        name = item["name"]
        known = not item.get("unmarked")
        marked += int(known)
        if query and query not in (str(i+1) + " " + name).casefold():
            continue
        if not (True, not known, known, not item.get("included", True), bool(item.get("masks")))[code]:
            continue
        key = standards_workflow.group(a, i)
        items[key if key in groups else item["kind"]].append(i)
    opened = {k:tree.item(k, "open") for k in tree.get_children()}
    tree.delete(*tree.get_children())
    for key, title in groups.items():
        if not items[key]:
            continue
        tree.insert("", "end", iid=key, text=f"{title}   {len(items[key])}", tags=("section",),
                    open=bool(query) or opened.get(key, True))
        for i in items[key]:
            item = a.items[i]
            trace = item["trace"]
            if trace not in d.sparks:
                d.sparks[trace] = _spark(d, trace)
            flag = "○" if item.get("unmarked") else ("−" if not item.get("included", True) else "✓")
            tree.insert(key, "end", iid=str(i), text=f" {flag}  {item['name']}", image=d.sparks[trace])
    if tree.exists(str(d.index)):
        tree.selection_set(str(d.index))
        tree.focus(str(d.index))
        tree.see(str(d.index))
    d.summary = (t("Интервалы", "Intervals") + f"   {marked} / {len(a.items)}      ·      " +
                 t("Эталоны", "Standards") + f"   {len(a.references)}") if a.items else t("Новый проект", "New project")
    d.hint.configure(text=d.summary)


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
    txt = ttk.Entry(row, width=9, textvariable=d.channel_filter)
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
        ink = "#161321" if (r*.299+g*.587+b*.114)>37000 else "#ffffff"
        label = isotope(key)
        right = left + face.measure(label) + 12
        canvas.create_rectangle(left, 3, right, 25, fill=color, outline=color if key in selected else p["edge"],
                                tags=(key,))
        canvas.create_text((left+right)/2, 14, text=label, fill=ink, font=face, tags=(key,))
        left = right + 5
    canvas.configure(scrollregion=(0, 0, left, 28))
    d.all.configure(text=d.text("Один", "One") if ids and len(selected)==len(ids) else d.text("Все", "All"))


def toggle(d):
    pane, left = d.body, d.nav
    if str(left) in pane.panes():
        d.left_size = max(160, left.winfo_width())
        pane.forget(left)
        d.hide_left = True
    else:
        pane.insert(0 if d.spec["layout"] == "left" else 1, left, weight=0)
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
    right = min(d.right_size, max(240, w - 415))
    n = len(pane.panes())
    pane.sashpos(n-2, w - right)
    if n == 3:
        left = min(d.left_size, max(135, w - right - 435))
        pane.sashpos(0, left if d.spec["layout"] == "left" else w-right-left)
        pane.sashpos(1, w-right)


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
                d.workspace_defaults = node["sizes"]
                left, _, right = node["sizes"]
                d.left_size = max(150, min(520, self.sizes.get("left", left)))
                d.right_size = max(240, min(590, self.sizes.get("right", right)))
                body = d.body = ttk.Panedwindow(parent, orient="horizontal")
                body.pack(fill="both", expand=True, padx=7, pady=(0, 5))
                widgets = [child(body) for child in children]
                if d.spec["layout"] == "right":
                    widgets.remove(d.nav)
                    widgets.insert(widgets.index(d.center) + 1, d.nav)
                for widget in widgets:
                    if widget is not d.nav or not d.hide_left:
                        body.add(widget, weight=int(widget is d.center))
                return body
            if kind == "tree":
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
                panel = _panel(parent, d)
                d.chart_bar = ttk.Frame(panel)
                d.chart_bar.pack(fill="x", padx=4, pady=(4, 0))
                _strip(d, panel)
                d.chart_options = ttk.Frame(panel)
                d.chart_options.pack(fill="x", padx=4, pady=(0, 5))
                d.canvas = tk.Canvas(panel, width=350, height=210, background="white", highlightthickness=0)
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
        btn.grid(row=item["row"], column=item["column"], columnspan=item["colspan"], sticky="ew", padx=2, pady=2)
        if key == "mask":
            d.mask_btn = btn
        else:
            d.controls.append(btn)
    for col, cmd in enumerate(("auto", "batch")):
        title = ui_schema.label(spec["controls"][cmd], d.lang)
        if cmd == "auto":
            btn = ttk.Menubutton(actions, text=title, width=1)
            menu = d.auto_menu = tk.Menu(btn, tearoff=False)
            btn.configure(menu=menu)
            for op, ru, en in (("auto", "Текущее измерение", "Current measurement"),
                               ("selected", "Выделенные в дереве", "Selected measurements"),
                               ("batch", "Без разметки", "Unmarked only"), ("all", "Вся серия", "Entire series")):
                menu.add_command(label=d.text(ru, en), command=lambda key=op: d.edit(key))
            from . import auto_spikes
            menu.add_separator()
            limit = tk.BooleanVar(menu, d.session.limit_spots)
            menu.configure(postcommand=lambda: limit.set(d.session.limit_spots))
            menu.add_checkbutton(label=d.text("Точки · до смены состава", "Spots · stop at composition change"),
                                 variable=limit, command=lambda: setattr(d.session, "limit_spots", limit.get()))
            review = tk.Menu(menu, tearoff=False)
            menu.add_cascade(label=d.text("Проверить выбросы в заданных границах", "Review spikes in existing intervals"),
                             menu=review)
            for op, ru, en in (("current", "Текущее измерение", "Current measurement"),
                               ("selected", "Выделенные в дереве", "Selected measurements"),
                               ("all", "Вся серия", "Entire series")):
                review.add_command(label=d.text(ru, en), command=lambda key=op: d.review_spikes(key))
            levels = tk.Menu(menu, tearoff=False)
            menu.add_cascade(label=d.text("Чувствительность к выбросам", "Spike sensitivity"), menu=levels)
            level = tk.StringVar(menu, auto_spikes.sensitivity())
            levels.configure(postcommand=lambda: level.set(auto_spikes.sensitivity()))
            def set_level():
                try:
                    auto_spikes.set_sensitivity(level.get())
                except OSError as exc:
                    d.error(exc)
            for key, titles in auto_spikes.LEVELS.items():
                levels.add_radiobutton(label=d.text(*titles[:2]), value=key, variable=level, command=set_level)
            policy = tk.Menu(menu, tearoff=False)
            menu.add_cascade(label=d.text("Выбросы сигнала", "Signal spikes"), menu=policy)
            choice = tk.StringVar(menu, auto_spikes.preference())
            policy.configure(postcommand=lambda: choice.set(auto_spikes.preference()))
            def remember():
                try:
                    auto_spikes.remember(choice.get())
                except OSError as exc:
                    d.error(exc)
            for key, titles in auto_spikes.CHOICES.items():
                policy.add_radiobutton(label=d.text(*titles), value=key, variable=choice, command=remember)
        else:
            btn = ttk.Button(actions, text=title, width=1, command=lambda: d.edit("batch"))
        btn.grid(row=2, column=col, sticky="ew", padx=2, pady=2)
        d.controls.append(btn)
    d.controls.extend(d.navigation)


def create(d):
    root = d.root
    interpreter = TkInterpreter(d)
    sizes = interpreter.sizes
    w = min(max(820, sizes.get("width", 1470)), root.winfo_screenwidth()-60)
    h = min(max(510, sizes.get("height", 880)), root.winfo_screenheight()-90)
    root.geometry(f"{w}x{h}")
    d.hide_left = bool(sizes.get("hidden", w < 1040))
    compose(interpreter)(root)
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
            body.insert(0 if d.spec["layout"] == "left" else 1, nav, weight=0)
            restore(d, False)
    body.bind("<Configure>", size)
