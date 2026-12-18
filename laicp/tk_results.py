"""Tk views of the Core reports. The original numeric cells are used for export."""
import json
import tkinter as tk
from tkinter import ttk, simpledialog, messagebox

from . import inspection_data, qa_overview, review, series_results, units
from .export import csv_bytes
from .language import tr
from .notation import isotope, channels, shown
from .result_normalization import describe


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
    ttk.Button(bar, text=t("Закрыть", "Close"), command=win.destroy).pack(side="right")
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

    def refresh(*_):
        tree.delete(*tree.get_children())
        term = find.get().strip().casefold()
        for i, values in enumerate(win.display):
            if not term or term in "  ".join(values).casefold():
                tree.insert("", "end", iid=str(i), values=values)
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
    find.bind("<KeyRelease>", refresh)
    tree.bind("<<TreeviewSelect>>", update_note)
    if activate:
        def jump(event):
            row = tree.identify_row(event.y) if event.keysym != "Return" else tree.focus()
            if row:
                activate(int(row))
        tree.bind("<Double-1>", jump)
        tree.bind("<Return>", jump)

    def output(copy=False):
        selected = tree.selection() if copy else ()
        ids = selected or tree.get_children()
        raw = [win.rows[0], *(win.rows[int(k)+1] for k in ids)]
        if copy:
            win.clipboard_clear()
            win.clipboard_append("\n".join("\t".join("" if v is None else str(v) for v in row)
                                          for row in raw))
        else:
            from .tk_shell import _write
            try:
                path = d.target(".csv")
                if path:
                    _write(path, csv_bytes(raw))
                    d.status.set(str(path))
            except (OSError, ValueError) as exc:
                d.error(exc)

    if export:
        ttk.Button(bar, text="CSV…", command=output).pack(side="right", padx=5)
        ttk.Button(bar, text=t("Копировать", "Copy"), command=lambda: output(True)).pack(side="right")
        tree.bind("<Control-c>", lambda e: output(True))
    load(rows, note, details)
    return win


def _chooser(win, options, current, on_change):
    keys = list(options)
    box = ttk.Combobox(win.tools, values=list(options.values()), state="readonly", width=25)
    box.current(keys.index(current))
    box.pack(side="left", padx=6)
    box.bind("<<ComboboxSelected>>", lambda e: on_change(keys[box.current()]))
    return box


def measurement(a, i, unit):
    if a.items[i].get("role") == "blank":
        from .blanks import inspect
        _, rows = inspect(a, i)
        data = [["Канал", "N", "Среднее, CPS", "SD, CPS", "2SE, CPS", "RSD, %"]]
        data.extend([isotope(c), *values] for c, *values in rows)
        return data, [tr("Холостая проба")] * len(rows), [r[0] for r in rows]
    rows = a.results(i)
    header = ["Канал", "Фон, CPS", "Среднее, CPS", "Чистый, CPS", "SD", "RSD, %", "К ВС",
              units.title(unit), "2SE, CPS", "N", "Проверка"]
    data, notes = [header], []
    for c, row in rows.items():
        state = row.get("status", "")
        if review.sample(a, i) and row.get("ppm") is None:
            state = " · ".join(filter(None, (state, review.missing_reason(a, i, c, row))))
        data.append([isotope(c), *(row.get(k) for k in ("bg", "mean", "net", "sd", "rsd", "ratio")),
                     units.convert(row.get("ppm"), unit), row.get("two_se"), row.get("n"), tr(state)])
        notes.append("\n".join(filter(None, (tr(state), *describe(a, i, c, unit, row)))))
    return data, notes, list(rows)


def series_sheet(a, key, unit, **options):
    if key == "pairs":
        key, options = "details", dict(pairs=True)
    data = json.loads(a.batch("series_sheet", 0, None, 0, view=key, options=options)[0])
    rows = units.headers_and_rows(series_results.display_rows(data), unit)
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


def _quality(d):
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
    win = table(d, "QA/QC", rows, "\n".join(result["warnings"]), details=points)
    options = ttk.Frame(win, padding=(10, 4))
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

    if key == "results":
        rows, notes, keys = measurement(a, i, unit)
        def calculation(j):
            try:
                data = inspection_data.run(h, "calculation", revision, index=i, channel=keys[j], unit=unit)[0]
                return table(d, isotope(keys[j]), [[t("Параметр", "Parameter"), t("Значение", "Value"),
                                                   t("Единица", "Unit")], *data["rows"]], notes[j])
            except ValueError as exc:
                return d.error(exc)
        win = table(d, a.items[i]["name"], rows, t("Двойной щелчок открывает ход расчёта.",
                                                    "Double-click for calculation details."),
                    details=notes.__getitem__, activate=calculation)
        if d.channels.selection():
            c = d.channels.selection()[0]
            if c in keys:
                win.tree.selection_set(str(keys.index(c)))
                win.tree.see(str(keys.index(c)))
        return win
    if key == "series":
        views = {k: tr(v) for k, v in series_results.VIEWS.items() if k != "quality"}
        views["pairs"] = t("Калибровочные пары", "Calibration pairs")
        rows, ids, note, notes = series_sheet(a, "ppm", unit)
        def show(view):
            nonlocal ids
            try:
                data, ids, message, info = series_sheet(a, view, unit)
                win.load(data, message, info.__getitem__)
            except ValueError as exc:
                d.error(exc)
                chooser.current(list(views).index(win.view))
                return
            win.view = view
        win = table(d, t("Итоговая таблица", "Series results"), rows, note, details=notes.__getitem__,
                    activate=lambda j: go(ids[j][0]) if ids[j] else None)
        win.view = "ppm"
        chooser = _chooser(win, views, "ppm", show)
        return win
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
