"""Tk views of the Core reports. The original numeric cells are used for export."""
import tkinter as tk
from tkinter import ttk, simpledialog, messagebox

from . import inspection_data, qa_overview, review, series_results, units, result_columns
from . import help_model, result_help_cells, ui_tables
from .export import csv_bytes
from .language import tr
from .notation import isotope, channels, shown
from .result_normalization import describe, pair_columns


def table(d, title, rows, note="", *, export=True, details=None, activate=None):
    """Reusable, searchable snapshot. Row indices always refer to the unfiltered data."""
    t = d.text
    win = tk.Toplevel(d.root)
    win.title(title + "  ·  Ablate")
    win.geometry(f"{min(1050,win.winfo_screenwidth()-60)}x{min(630,win.winfo_screenheight()-100)}")
    win.minsize(540, 325)
    win.bind("<Escape>", lambda e: win.destroy())
    bar = win.tools = ttk.Frame(win, padding=8)
    bar.pack(fill="x")
    ttk.Label(bar, text=t("Поиск", "Find")).pack(side="left")
    find = ttk.Entry(bar, width=18)
    find.pack(side="left", padx=6)
    count = ttk.Label(bar)
    count.pack(side="left", padx=4)
    ttk.Button(bar, text=t(*ui_tables.ACTIONS["close"]), command=win.destroy).pack(side="right")
    pane = ttk.Panedwindow(win, orient="vertical")
    pane.pack(fill="both", expand=True, padx=8, pady=(0, 8))
    box = ttk.Frame(pane)
    box.columnconfigure(0, weight=1)
    box.rowconfigure(0, weight=1)
    pane.add(box, weight=5)
    tree = win.tree = ttk.Treeview(box, show="headings", selectmode="extended")
    tree.grid(row=0, column=0, sticky="nsew")
    xs = ttk.Scrollbar(box, orient="horizontal", command=tree.xview)
    ys = ttk.Scrollbar(box, orient="vertical", command=tree.yview)
    xs.grid(row=1, column=0, sticky="ew")
    ys.grid(row=0, column=1, sticky="ns")
    tree.configure(xscrollcommand=xs.set, yscrollcommand=ys.set)
    info = ttk.Frame(pane)
    pane.add(info, weight=1)
    detail = win.detail = tk.Text(info, height=5, width=32, wrap="word", padx=8, pady=5,
                                 font="TkDefaultFont", borderwidth=0, state="disabled")
    scroll = ttk.Scrollbar(info, orient="vertical", command=detail.yview)
    scroll.pack(side="right", fill="y")
    detail.configure(yscrollcommand=scroll.set)
    detail.pack(fill="both", expand=True)

    def update_note(*_):
        ids = tree.selection()
        text = win.note
        if ids and win.details:
            extra = win.details(int(ids[0]))
            if extra:
                text = extra + "\n" + text
        detail.configure(state="normal")
        detail.delete("1.0", "end")
        detail.insert("1.0", text)
        detail.configure(state="disabled")

    win.row_filter = None
    def refresh(*_):
        tree.delete(*tree.get_children())
        for i in ui_tables.matching_rows(win.display, find.get(), table=win.rows):
            if win.row_filter and not win.row_filter(i):
                continue
            tree.insert("", "end", iid=str(i), values=win.display[i])
        visible = tree.get_children()
        count.configure(text=f"{len(visible)} / {len(win.display)}")
        if visible:
            tree.selection_set(visible[0])
            tree.focus(visible[0])
        update_note()

    def load(data, note="", details=None):
        data = list(data)
        win.rows = data or [[t("Нет данных", "No data")]]
        win.note, win.details = note, details
        header = win.rows[0]
        ids = [f"c{j}" for j in range(len(header))]
        tree.configure(columns=ids)
        win.display = [[shown(v, 7) if isinstance(v, float) else "—" if v is None else str(v)
                        for v in row] for row in win.rows[1:]]
        for j, (key, title) in enumerate(zip(ids, header)):
            caption = channels(tr(str(title)))
            tree.heading(key, text=caption, anchor="w")
            longest = max([len(caption)] + [len(row[j]) for row in win.display[:80] if len(row)>j])
            tree.column(key, width=max(72, min(315, 22 + 8 * longest)), minwidth=40,
                        stretch=(len(ids) < 6), anchor="w")
        find.delete(0, "end")
        refresh()
    win.load = load
    win.refresh = refresh
    find.bind("<KeyRelease>", refresh)
    tree.bind("<<TreeviewSelect>>", update_note)
    win.activate = activate
    if activate:
        def jump(event):
            row = tree.identify_row(event.y) if event.keysym != "Return" else tree.focus()
            if row and win.activate:
                win.activate(int(row))
        tree.bind("<Double-1>", jump)
        tree.bind("<Return>", jump)

    def output(copy=False):
        if getattr(win, "loading", False):
            return
        selected = tree.selection() if copy else ()
        ids = selected or tree.get_children()
        payload = ui_tables.output(win.rows, map(int, ids), copy=copy)
        if copy:
            win.clipboard_clear()
            win.clipboard_append(payload)
        else:
            from .file_io import write_file
            try:
                path = d.target(".csv")
                if path:
                    write_file(path, payload)
                    d.status.set(str(path))
            except (OSError, ValueError) as exc:
                d.error(exc)

    if export:
        # Match the order of the Qt report controls.
        export_button = ttk.Button(bar, text=t(*ui_tables.ACTIONS["export"]), command=output)
        export_button.pack(side="right", padx=5)
        copy_button = ttk.Button(bar, text=t(*ui_tables.ACTIONS["copy"]), command=lambda: output(True))
        copy_button.pack(side="right")
        tree.bind("<Control-c>", lambda e: output(True))
    load(rows, note, details)
    return win


def _chooser(win, options, current, on_change, *, parent=None):
    keys = list(options)
    box = ttk.Combobox(parent or win.tools, values=list(options.values()), state="readonly", width=25)
    box.current(keys.index(current))
    box.pack(side="left", padx=6)
    box.bind("<<ComboboxSelected>>", lambda e: on_change(keys[box.current()]))
    return box


def measurement(a, i, unit, rows):
    if a.items[i].get("role") == "blank":
        from .blanks import inspect
        _, rows = inspect(a, i)
        data = [["Канал", "N", "Среднее, CPS", "SD, CPS", "2SE, CPS", "RSD, %"]]
        data.extend([isotope(c), *values] for c, *values in rows)
        return data, [tr("Холостая проба")] * len(rows), [r[0] for r in rows]
    from .calibration import primary
    ic = primary(a, i)
    ratio_title = tr("Среднее Aᵢ / Iᵢ") + (" · " + isotope(ic) if ic else "")
    header = ["Канал", "Фон, CPS", "Среднее, CPS", "Чистый, CPS", ratio_title, "SD", "RSD, %", "Q",
              units.title(unit), "2SE, CPS", "N", "Проверка"]
    labels, pairs = pair_columns(a, i, rows, unit)
    if labels:
        header[8] = tr("Медиана") + ", " + units.title(unit)
        header.extend(labels)
    data, notes = [header], []
    for c, row in rows.items():
        state = row.get("status", "")
        if review.sample(a, i) and row.get("ppm") is None:
            state = " · ".join(filter(None, (state, review.missing_reason(a, i, c, row))))
        data.append([isotope(c), *(row.get(k) for k in ("bg", "mean", "net", "mean_ratio", "sd", "rsd", "ratio")),
                     units.convert(row.get("ppm"), unit), row.get("two_se"), row.get("n"), tr(state), *pairs.get(c, ())])
        notes.append("\n".join(filter(None, (tr(state), *describe(a, i, c, unit, row)))))
    return data, notes, list(rows)


def series_sheet(data, unit):
    data = series_results.in_units(data, unit)
    rows = series_results.display_rows(data)
    notes = [[] for _ in data["ids"]]
    for group in ("missing", "cell_notes"):
        for cell, reason in data[group].items():
            r, c = map(int, cell.split("-"))
            notes[r].append(channels(rows[0][c]) + "  ·  " + tr(reason))
    return rows, data["ids"], tr(data["note"]), ["\n".join(row) for row in notes]


def _analytics(d, mode, options):
    a, i, t = d.session.analysis, d.index, d.text
    result = a.analytics(i, mode, options)[0]
    sheets = result["sheets"]
    first = next(iter(sheets))
    unit = d.unit.get()

    def load(key):
        return units.headers_and_rows(sheets[key], unit)
    win = table(d, a.items[i]["name"] + " · " + tr(first), load(first), tr(result["note"]))
    _chooser(win, {k: tr(k) for k in sheets}, first, lambda k: win.load(load(k), tr(result["note"])))
    if mode == "stability" and result.get("signal"):
        def commit():
            from .shell import Shell
            if a is not d.session.analysis:
                return d.error(t("Серия изменилась. Повторите оценку.", "Repeat this analysis on the current data."))
            try:
                Shell(d.session).intervals(i, bg=a.items[i]["bg"], signal=result["signal"])
            except ValueError as exc:
                return d.error(exc)
            win.destroy()
            d.rebuild()
        ttk.Button(win.tools, text=t("Применить интервал", "Apply interval"), command=commit).pack(side="left")
    return win


def _quality(d, win=None):
    from .quality import eligible_indices
    from .standard_library import StandardLibrary
    a, t = d.session.analysis, d.text
    result = a.analytics(d.index, "qa_overview", {})[0]
    groups = result["groups"]
    rows = [["Метрика", "Канал", "Роль", "Тип", "Материал", "ВС", "N", "Среднее", "SD", "RSD, %"]]
    for g in groups:
        rows.append([tr(qa_overview.METRICS[g["metric"]]), isotope(g["channel"]),
                     tr(qa_overview.ROLES[g["role"]]), tr(qa_overview.KINDS[g["kind"]]), g["material"],
                     isotope(g["internal"]), g["n"], g["mean"], g["sd"], g["rsd"]])

    def points(j):
        return "\n".join(f"№{p['index']+1}  {p['name']}   {shown(p['value'])}  {p['status']}"
                         for p in groups[j]["points"])
    if win is None:
        win = table(d, "QA/QC", rows, "\n".join(result["warnings"]), details=points)
    else:
        win.load(rows, "\n".join(result["warnings"]), points)
        win.activate = None
    options = win.quality_controls = ttk.Frame(win, padding=(10, 4))
    options.pack(fill="x")
    entries = list(StandardLibrary().entries())
    ids = eligible_indices(a)
    label = t("Независимый контроль", "Independent check")
    ttk.Label(options, text=label).pack(side="left", padx=3)
    records = ttk.Combobox(options, state="readonly", width=29, values=[
        f"{v.record['name']} · {v.kind}" for v in entries])
    records.pack(side="left", padx=4)
    pick = tk.Listbox(options, height=4, selectmode="extended", exportselection=False)
    for i in ids:
        pick.insert("end", f"№{i+1}  {a.items[i]['name']}")
    pick.pack(side="left", fill="x", expand=True)
    def compare():
        if d.session.analysis is not a:
            return d.error(t("Серия изменилась. Откройте QA/QC снова.", "Reopen QA/QC on the current series."))
        if records.current() < 0 or not pick.curselection():
            return d.error(t("Выберите контрольный материал и измерения.", "Select a control material and measurements."))
        try:
            return _analytics(d, "quality", dict(indices=[ids[k] for k in pick.curselection()],
                                                 record=entries[records.current()].record))
        except ValueError as exc:
            return d.error(exc)
    ttk.Button(options, text=t("Сравнить", "Compare"), command=compare).pack(side="right", padx=5)
    return win


def _choose_standards(win, d, title, labels, field, refresh):
    t = d.text
    popup = tk.Toplevel(win)
    popup.title(title)
    popup.transient(win)
    popup.geometry("420x350")
    popup.bind("<Escape>", lambda e: popup.destroy())
    box = ttk.Frame(popup, padding=10)
    box.pack(fill="both", expand=True)
    bar = ttk.Frame(box)
    bar.pack(fill="x")
    listing = tk.Listbox(box, selectmode="multiple", exportselection=False)
    scroll = ttk.Scrollbar(box, command=listing.yview)
    listing.configure(yscrollcommand=scroll.set)
    ttk.Button(bar, text=t("Все", "All"), command=lambda: listing.select_set(0, "end")).pack(side="left")
    ttk.Button(bar, text=t("Снять все", "Clear"), command=lambda: listing.select_clear(0, "end")).pack(side="left")
    keys = list(labels)
    for n, k in enumerate(keys):
        listing.insert("end", channels(tr(labels[k])))
        if k in win.filters.get(field, keys):
            listing.select_set(n)
    def commit():
        chosen = [keys[j] for j in listing.curselection()]
        if not chosen:
            listing.bell()
            return
        if len(chosen) == len(keys):
            win.filters.pop(field, None)
        else:
            win.filters[field] = chosen
        popup.destroy()
        refresh(win.view)
    bottom = ttk.Frame(box)
    bottom.pack(side="bottom", fill="x", pady=6)
    ttk.Button(bottom, text=t("Применить", "Apply"), command=commit).pack(side="right")
    ttk.Button(bottom, text=t("Отмена", "Cancel"), command=popup.destroy).pack(side="right")
    scroll.pack(side="right", fill="y")
    listing.pack(fill="both", expand=True)
    popup.grab_set()


def _result_tabs(d, a, i, unit, go, key):
    t = d.text
    views = {k: tr(v).replace("ppm", tr(units.title(unit))) for k, v in series_results.PRIMARY_VIEWS.items()}
    views["measurement"] = tr("Выбранное измерение")
    extras = {k: tr(v) for k, v in series_results.EXTRA_VIEWS.items()}
    extras["pairs"] = t("Калибровочные пары", "Calibration pairs")
    start = "measurement" if key == "results" else "ppm"
    win = table(d, t("Результаты", "Results"), [["№"]], activate=lambda j: None)
    win.view, win.extras, win.filters = start, {}, {}
    from .tk_processing import TkPreview
    queue = TkPreview(win, "foreground")
    tabs = win.views = ttk.Notebook(win, height=1)
    tabs.pack(fill="x", before=win.tools, padx=8)
    for title in views.values():
        tabs.add(ttk.Frame(tabs), text=title)
    tabs.select(list(views).index(start))
    controls = ttk.Frame(win, padding=(8, 0, 8, 6))
    controls.pack(fill="x", after=win.tools)
    more = ttk.Menubutton(controls, text=t("Ещё", "More"))
    menu = tk.Menu(more, tearoff=False)
    for k, title in extras.items():
        menu.add_command(label=title, command=lambda k=k: show(k))
    more.configure(menu=menu)
    more.pack(side="right")
    jump = ttk.Combobox(controls, width=14, state="readonly")
    positions = {}
    prompt = t("К изотопу…", "Go to isotope…")

    def goto_channel(_):
        name = jump.get()
        if name in positions:
            widths = [win.tree.column(c, "width") for c in win.tree["columns"]]
            win.tree.xview_moveto(sum(widths[:positions[name]])/max(1, sum(widths)))
        jump.set(prompt)

    jump.bind("<<ComboboxSelected>>", goto_channel)

    def choose_columns():
        view = win.view
        dialog = tk.Toplevel(win)
        dialog.transient(win)
        dialog.title(t("Столбцы для каждого изотопа", "Columns for each isotope"))
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        box = ttk.Frame(dialog, padding=14)
        box.pack(fill="both", expand=True)
        ttk.Label(box, text=t("Добавить к значению", "Show alongside the value")).pack(anchor="w", pady=6)
        fields = {}
        for k, (code, ru, en) in result_columns.FIELDS[view].items():
            fields[k] = tk.BooleanVar(dialog, k in win.extras.get(view, []))
            ttk.Checkbutton(box, text=code + "   ·   " + t(ru, en), variable=fields[k]).pack(anchor="w", pady=3)
        ttk.Label(box, text=tr(result_columns.HINT[view]), wraplength=415).pack(anchor="w", pady=8)
        def apply():
            win.extras[view] = [k for k, state in fields.items() if state.get()]
            dialog.destroy()
            show(view)
        def clear():
            for state in fields.values():
                state.set(False)
        ttk.Button(box, text=t("Только значения", "Values only"), command=clear).pack(side="left")
        ttk.Button(box, text=t("Применить", "Apply"), command=apply).pack(side="right")
        ttk.Button(box, text=t("Отмена", "Cancel"), command=dialog.destroy).pack(side="right", padx=5)
        dialog.grab_set()
    metric = win.metric = ttk.Button(controls, command=choose_columns)
    choices = series_results.filter_choices(a)
    selectors = {}
    for field, names, title in (("reference_ids", choices[0], t("Внешние эталоны", "External references")),
                                ("internal_ids", choices[1], t("Внутренние стандарты", "Internal standards"))):
        btn = ttk.Button(controls, command=lambda k=field, v=names, name=title: _choose_standards(win,d,name,v,k,show))
        if not names:
            btn.state(["disabled"])
        selectors[field] = btn, names, title

    def target(row, column):
        if a is not d.session.analysis:
            return dict(topic="results", target=None, note=t("Данные изменились. Откройте результаты повторно.",
                                                            "The project changed. Reopen the results."))
        if win.view == "measurement":
            return result_help_cells.measurement(a, i, win.keys[row], column, unit, compact=True)
        if win.report is not None:
            return result_help_cells.series(a, win.report, row, column, win.report_options, unit)
        return dict(topic="results", target=None)

    def explain(row=None):
        chosen = win.tree.selection()
        if row is None and chosen:
            row = int(chosen[0])
        selected = target(row, win.clicked_column) if row is not None else dict(topic="results", target=None)
        d.context_help.explain(selected, win, anchor=win.tree)

    def select_column(event):
        if win.tree.identify_region(event.x, event.y) == "cell":
            win.clicked_column = int(win.tree.identify_column(event.x)[1:])-1

    win.tree.bind("<Button-1>", select_column)
    win.tree._help_cell = target
    formula = ttk.Button(controls, text=help_model.label(d.ui["help"]["calculation"], d.lang), command=explain)
    name = ttk.Label(controls)
    def show(view, future=None):
        queue.cancel()
        win.loading = False
        if a is not d.session.analysis:
            return d.error(t("Данные изменились. Обновите отчёт.", "Reopen the report on the current data."))
        win.report = None
        win.clicked_column = (2 if a.items[i].get("role") == "blank" else 8) if view == "measurement" else 4
        if hasattr(win, "quality_controls"):
            win.quality_controls.destroy()
            del win.quality_controls
        try:
            if view == "measurement":
                current = d.rows if i == d.index else a.results(i)
                rows, notes, win.keys = measurement(a, i, unit, current)
                win.load(rows, t("Двойной щелчок открывает ход расчёта.", "Double-click for calculation details."), notes.__getitem__)
                win.activate = explain
                if d.channels.selection() and d.channels.selection()[0] in win.keys:
                    idx = str(win.keys.index(d.channels.selection()[0]))
                    win.tree.selection_set(idx)
                    win.tree.see(idx)
            elif view == "quality":
                _quality(d, win)
            else:
                if future is None:
                    win.view, win.loading, win.activate = view, True, None
                    win.report_options = series_results.view_options(view, win.filters, win.extras)
                    win.load([["№"]], t("Расчёт по всей серии…", "Calculating series…"))
                    for widget in (metric, formula, jump, name, *(b for b, _, _ in selectors.values())):
                        widget.pack_forget()
                    queue.request(lambda job: show(view, job), series_results.read_sheet, a, view, win.report_options)
                    return
                report, _ = future.result()
                data, ids, message, info = series_sheet(report, unit)
                win.report = report
                if view == "ppm":
                    from .tk_layout import samples
                    d.review.complete(report["calculated"], report.get("coverage"))
                    samples(d, True)
                win.load(data, message, info.__getitem__)
                win.activate = lambda j: go(ids[j][0]) if ids[j] else None
                if "Внешний эталон" in win.rows[0]:
                    win.clicked_column = 6
                elif view == "normalized":
                    win.clicked_column = 5
        except (ValueError, ArithmeticError, OSError, RuntimeError) as exc:
            win.load([["№"]], str(exc))
            d.error(exc)
            tabs.select(list(views).index(win.view if win.view in views else "details"))
            return
        win.view = view
        jump.pack_forget()
        positions.clear()
        if view in ("net", "normalized", "ppm"):
            start = 6 if "Внешний эталон" in win.rows[0] else 5 if view == "normalized" else 4
            for col in range(start, len(win.rows[0])-1):
                positions.setdefault(isotope(win.rows[0][col].split(",")[0]), col)
            if positions:
                jump.configure(values=list(positions))
                jump.set(prompt)
                jump.pack(side="right", padx=4)
        for widget in (metric, formula, name, *(b for b, _, _ in selectors.values())):
            widget.pack_forget()
        if view in result_columns.FIELDS:
            metric.configure(text=result_columns.caption(view, win.extras.get(view, []), d.lang))
            metric.pack(side="left", padx=4)
        if view == "measurement" or view in extras:
            name.configure(text=extras.get(view, a.items[i]["name"]))
            name.pack(side="left", padx=4)
        if view != "quality":
            formula.pack(side="left", padx=5)
        for field, (btn, names, title) in selectors.items():
            if view == "ppm" or (view == "normalized" and field == "internal_ids"):
                selected = win.filters.get(field)
                label = (t("Все", "All") if names else "—") if not selected else f"{len(selected)} / {len(names)}"
                if selected and len(selected)==1:
                    label = channels(tr(names[selected[0]]))[:25]
                btn.configure(text=title + " · " + label + " ▾")
                btn.pack(side="left", padx=4)

    def switch(event):
        key = list(views)[tabs.index("current")]
        if key != win.view:
            show(key)
    tabs.bind("<<NotebookTabChanged>>", switch)
    tabs.bind("<Button-1>", lambda e: switch(e) if win.view in extras and
              tabs.identify(e.x,e.y) and tabs.index("@%s,%s"%(e.x,e.y))==tabs.index("current") else None)
    show(start)
    return win


def report(d, key):
    t, i, a, h = d.text, d.index, d.session.analysis, d.session.history
    unit = d.unit.get()
    revision = h.selected_settings

    def go(index):
        if a is not d.session.analysis:
            return d.error(t("Данные изменились. Обновите отчёт.", "Reopen the report on the current data."))
        from .tk_processing import select_measurement
        select_measurement(d, index)
        d.root.lift()

    if key in ("results", "series"):
        return _result_tabs(d, a, i, unit, go, key)
    if key == "overview":
        data = inspection_data.run(h, "overview", revision, unit=unit)[0]
        rows = [["№", "Измерение", *map(isotope, data["channels"])]]
        for entry in data["rows"]:
            rows.append([entry["index"] + 1, entry["name"], *(tr(v[1]) for v in entry["cells"])])
        return table(d, t("Проверка расчётов", "Check calculations"), rows,
                     t("Двойной щелчок открывает измерение.", "Double-click to select a measurement."),
                     activate=lambda j: go(data["rows"][j]["index"]))
    if key == "quality":
        return _quality(d)
    options = {}
    if key == "stability":
        left, right = a.items[i]["signal"]
        x = a.trace(i)["time"]
        duration = simpledialog.askfloat("Ablate", t("Длительность, с", "Duration, s"),
                                         parent=d.root, minvalue=0.000001,
                                         initialvalue=round((x[right] - x[left]) / 2, 4))
        if duration is None:
            return
        options = dict(duration=duration, channels=list(d.channels.selection()))
    return _analytics(d, key, options)
