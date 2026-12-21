"""Default Ablate desktop and Tk interpreter for declarative shell packages."""
from itertools import chain
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import tkinter as tk
from tkinter import filedialog, font, messagebox, ttk

from scientific_web_adapter.svg import SvgRenderer, _ticks
from .export import csv_bytes
from .notation import isotope
from .presentation import PALETTE
from .tk_chart import ChartTools, crop, LEFT as _LEFT, TOP as _TOP
from .session import Session
from .shell import Shell




def _write(path, data):
    # A failed write must never truncate the user's previous checkpoint.
    file = NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(file.name)
    try:
        with file:
            if callable(data):
                data(file)
            else:
                file.write(data)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


class Desktop(ChartTools):
    def __init__(self, root, spec, reset, lang):
        self.root, self.spec, self.reset, self.lang = root, spec, reset, lang
        self.brand = spec["title"] if spec["title"].startswith("Ablate") else "Ablate · " + spec["title"]
        t = self.text
        self.session = Session()
        self.path = self.chart = self.plan = self.pending = self.drag = None
        self.saved = self.session.history.revision
        self.index = 0
        self.mode = tk.StringVar(root, spec["start"])
        self.log = tk.BooleanVar(root, spec["log_y"])
        self.status = tk.StringVar(root)
        self.tool = tk.StringVar(root, "")
        self.startup = spec["id"]
        self.choice = tk.StringVar(root, self.startup)
        self.tool_names = {"plugins": t("Центр плагинов", "Plugin Center"),
                           "updates": t("Проверить обновления", "Check for updates")}
        root.minsize(790, 480)
        root.protocol("WM_DELETE_WINDOW", self.close)
        from . import tk_preferences
        self.palette = tk_preferences.configure(self)
        from . import tk_layout
        tk_layout.create(self)
        self.canvas.bind("<Configure>", self.redraw)
        self.canvas.bind("<Button-1>", self.press)
        self.canvas.bind("<Button-3>", self.mask_menu)
        self.canvas.bind("<B1-Motion>", self.move)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.canvas.bind(event, self.zoom)
        self.canvas.bind("<Double-Button-1>", self.reset_zoom)
        self.refresh()
        self.unit.trace_add("write", self.unit_changed)

    def unit_changed(self, *_):
        self.update_stages()
        self.inspector.update_units()
        self.redraw()

    def text(self, ru, en):
        return en if self.lang == "en" else ru

    @staticmethod
    def tree(parent, title, mode):
        ttk.Label(parent, text=title, style="Head.TLabel", padding=(4, 6)).pack(anchor="w")
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, show="tree", selectmode=mode, height=5)
        tree.column("#0", width=204)
        scroll = ttk.Scrollbar(frame, command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(fill="both", expand=True)
        return tree

    def error(self, exc):
        messagebox.showerror("Ablate", str(exc), parent=self.root)
        return False

    def settings_menu(self):
        from . import shell_plugins
        menu = self.settings
        menu.delete(0, "end")
        t = self.text
        menu.add_command(label=t("При следующем запуске", "On next launch"), state="disabled")
        try:
            choices = dict(shell_plugins.choices())
            preferred = shell_plugins.preference()
            self.startup = preferred if preferred in choices else "tk"
            self.choice.set(self.startup)
        except (ValueError, OSError, ImportError) as exc:
            choices = {"tk": "Ablate · Tk"}
            self.status.set(str(exc))
        for key, title in choices.items():
            if key == "shell-qt":
                title = "Ablate · Qt"
            menu.add_radiobutton(label=title, value=key, variable=self.choice,
                                 command=lambda k=key: self.switch(k))
        menu.add_separator()
        if "shell-qt" not in choices:
            menu.add_command(label=t("Установить/включить Qt…", "Install/enable Qt…"),
                             command=lambda: self.open_tool("plugins"))
        menu.add_command(label=self.tool_names["plugins"] + "…", command=lambda: self.open_tool("plugins"))

    def open_tool(self, key):
        try:
            from .tk_tools import show_plugins, check_updates
            if key == "plugins":
                show_plugins(self.root, self.lang)
            else:
                check_updates(self.root, self.lang)
        except (ValueError, OSError, RuntimeError, ImportError, tk.TclError) as exc:
            return self.error(exc)

    def about(self):
        from platform import python_version
        from . import components, CORE_VERSION
        t = self.text
        win = tk.Toplevel(self.root)
        win.transient(self.root)
        win.title(t("О программе", "About"))
        win.bind("<Escape>", lambda event: win.destroy())
        box = ttk.Frame(win, padding=18)
        box.pack(fill="both", expand=True)
        version = components.APP["version"]
        ttk.Label(box, text=f"Ablate   {version}", style="Head.TLabel").grid(columnspan=2, sticky="w")
        ttk.Label(box, text=t("Обработка точек и профилей LA-ICP-MS", "LA-ICP-MS spot and profile analysis")
                  ).grid(columnspan=2, sticky="w", pady=(5, 14))
        for i, (name, value) in enumerate((
                ("Shell", components.RUNNING.get("shell", version)), ("Scientific Core", CORE_VERSION or "—"),
                ("CPython", python_version()), ("Tk", self.root.tk.call("package", "provide", "Tk"))), 2):
            ttk.Label(box, text=name).grid(row=i, column=0, sticky="w", pady=3)
            ttk.Label(box, text=value).grid(row=i, column=1, sticky="e")
        title = t("Библиотеки и форматы файлов", "Libraries and file formats")
        ttk.Button(box, text=title + "…", command=lambda: self.libraries(win, title)).grid(
            row=6, column=0, sticky="w", pady=(16, 0), padx=(0, 10))
        ttk.Button(box, text=t("Закрыть", "Close"), command=win.destroy).grid(row=6, column=1, pady=(16, 0))

    def libraries(self, owner, title):
        from .dependencies import libraries
        t = self.text
        win = tk.Toplevel(owner)
        win.transient(owner)
        win.title(title)
        win.bind("<Escape>", lambda event: win.destroy())
        frame = ttk.Frame(win, padding=12)
        frame.pack(fill="both", expand=True)
        grid = ttk.Treeview(frame, columns=("name", "version", "license"), show="headings", height=7)
        for key, label, width in (("name", t("Компонент", "Component"), 185),
                                  ("version", t("Версия", "Version"), 140),
                                  ("license", t("Лицензия", "License"), 245)):
            grid.heading(key, text=label, anchor="w")
            grid.column(key, width=width)
        grid.pack(fill="both", expand=True)
        grid.insert("", "end", values=("Tcl / Tk", self.root.tk.call("package", "provide", "Tk"), "—"))
        for row in libraries():
            missing = (t("Не загружен", "Not loaded") if row["name"] == "Qt Runtime"
                       else t("Не обнаружен", "Not found"))
            grid.insert("", "end", values=(row["name"], row["version"] or missing, row["license"] or "—"))
        ttk.Label(frame, text=t(
            "Встроено · ACF, CSV, TSV, TXT, PXP, ZIP, XLSX, SVG\nДля RAR нужен совместимый распаковщик. "
            "Библиотеки Qt нужны только для оболочки Qt.",
            "Built in · ACF, CSV, TSV, TXT, PXP, ZIP, XLSX, SVG\nRAR requires a compatible unpacker. "
            "Only the Qt shell needs the Qt libraries."), wraplength=560).pack(anchor="w", pady=12)
        ttk.Button(frame, text=t("Закрыть", "Close"), command=win.destroy).pack(anchor="e")

    def switch(self, key):
        try:
            if key == "tk":
                self.reset()
            else:
                from . import shell_plugins
                shell_plugins.select(key)
        except (ValueError, OSError) as exc:
            self.choice.set(self.startup)
            return self.error(exc)
        self.startup = key
        self.choice.set(key)
        messagebox.showinfo("Ablate", self.text(
            "Выбранная оболочка откроется при следующем запуске Ablate. Перед перезапуском сохраните проект.",
            "The selected shell will open next time you start Ablate. Save your project before restarting."),
            parent=self.root)

    def can_leave(self):
        if self.saved == self.session.history.revision:
            return True
        answer = messagebox.askyesnocancel("Ablate", self.text("Сохранить изменения в проекте?",
                                                              "Save project changes?"), parent=self.root)
        return answer is False or (answer is True and self.save())

    def close(self):
        if self.can_leave():
            from .tk_layout import remember
            remember(self)
            self.root.destroy()

    def open_dialog(self):
        paths = filedialog.askopenfilenames(parent=self.root, filetypes=[
            ("Ablate · Iolite · CSV", "*.acf *.pxp *.zip *.rar *.csv *.tsv *.txt"),
            ("Ablate", "*.acf"), ("Iolite", "*.pxp *.rar *.zip"), ("CSV", "*.csv *.tsv *.txt")])
        if paths:
            self.open_paths([Path(p) for p in paths], prompt=True)

    def open_paths(self, paths, *, prompt=False):
        if not self.can_leave():
            return False
        incoming, project = Session(), None
        try:
            if len(paths) == 1 and paths[0].is_dir():
                paths = list(paths[0].glob("*.csv"))
                if not paths:
                    raise ValueError(self.text("Нет файлов CSV.", "No CSV files."))
            gases = None
            if prompt and paths and not any(p.suffix.lower() == ".acf" for p in paths):
                from .tk_processing import import_gases
                gases = import_gases(self)
                if gases is None:
                    return False
            if len(paths) == 1 and paths[0].suffix.lower() == ".acf":
                project = paths[0]
                incoming.load_path(project)
            elif len(paths) == 1 and paths[0].suffix.lower() in (".pxp", ".rar", ".zip"):
                incoming.import_iolite(paths[0], auto_mark=False, gases=gases)
            elif paths:
                if len(paths) > 500 or any(p.suffix.lower() not in (".csv", ".tsv", ".txt") for p in paths):
                    raise ValueError(self.text("Выберите один проект, архив или до 500 таблиц.",
                                               "Select one project, one archive or up to 500 tables."))
                ordered = sorted(paths, key=lambda p: [int(x) if x.isdigit() else x
                                                       for x in re.split(r"(\d+)", p.name.casefold())])
                incoming.import_files([(p.name, p.read_bytes()) for p in ordered], "auto", auto_mark=False, gases=gases)
        except (ValueError, OSError) as exc:
            return self.error(exc)
        self.session, self.path = incoming, project
        self.saved = incoming.history.revision if project or not paths else None
        self.index = 0
        self.rebuild()
        return True

    def rebuild(self):
        items = self.session.analysis.items
        self.index = max(0, min(self.index, len(items)-1))
        if self.raw is not self.session.plots:
            self.filter_type.current(0)
            self.filter.set("")
            self.channel_filter.set("")
        self.last_nav = None
        self.refresh()

    def target(self, suffix):
        name = filedialog.asksaveasfilename(parent=self.root, defaultextension=suffix,
                                             filetypes=[(suffix[1:].upper(), "*" + suffix)])
        if not name:
            return None
        path = Path(name)
        if path.suffix.lower() != suffix:
            raise ValueError(self.text("Нужно расширение ", "Required extension ") + suffix)
        return path

    def save(self, copy=False):
        try:
            path = self.target(".acf") if copy or not self.path else self.path
            if not path:
                return False
            self.session.save_project(path, _write)
        except (ValueError, OSError) as exc:
            return self.error(exc)
        self.path, self.saved = path, self.session.history.revision
        self.title()
        self.status.set(str(path))
        return True

    def optimize_project(self):
        title = self.text("Оптимизация проекта", "Optimize project")
        prompt = self.text("Сохранить изменения и удалить устаревший кэш графиков и результатов? "
                           "Все измерения и история правок сохранятся.",
                           "Save changes and remove obsolete plot and result caches? All measurements and edit history will remain.")
        if not messagebox.askokcancel(title, prompt, parent=self.root) or not self.save():
            return
        try:
            before, after = self.session.optimize_project()
        except (ValueError, OSError) as exc:
            return self.error(exc)
        unit = self.text("МиБ", "MiB")
        messagebox.showinfo(title, f"{before/1048576:.2f} → {after/1048576:.2f} {unit}", parent=self.root)

    def export(self, op):
        try:
            chart = self.visible() if op in ("raw", "svg") else None
            path = self.target({"svg": ".svg", "xlsx": ".xlsx"}.get(op, ".csv"))
            if not path:
                return False
            if op == "svg":
                data = SvgRenderer().render(chart.plan(1160, 520, full=True), chart, lang=self.lang).encode()
            elif op == "raw":
                rows = zip(chart.x, *chart.series.values())
                if self.mode.get() == "trend":
                    rows = list(rows)[:len(self.data["rows"])]
                suffix = f" ({self.unit_name()})" if self.concentrations else ""
                data = csv_bytes(chain(([chart.xlabel, *(k + suffix for k in chart.series)],), rows))
            else:
                if not any(item.get("included")
                           for item in self.session.analysis.items):
                    raise ValueError(self.text("Сначала задайте фон и сигнал.", "Mark background and signal first."))
                data = self.session.export(op, self.index, next(iter(self.channels.selection()), ""),
                                           unit=self.concentration_unit())
            _write(path, data)
        except (ValueError, OSError) as exc:
            return self.error(exc)
        self.status.set(str(path))
        return True

    def title(self):
        name = self.path.name if self.path else self.text("Новый проект", "New project")
        mark = " *" if self.session.history.revision != self.saved else ""
        self.root.title(f"{name}{mark}    ·    {self.brand}")

    def select(self, event):
        current = self.samples.selection()
        if current and current[0].isdigit() and int(current[0]) != self.index:
            self.index = int(current[0])
            self.refresh()

    def refresh(self):
        from .tk_layout import samples, chips
        self.title()
        self.cancel()
        samples(self)
        a = self.session.analysis
        item = a.items[self.index] if a.items else {}
        editable = bool(item) and item.get("role") != "blank"
        self.setup_chart(item)
        manual = self.manual
        new = any(x.get("unmarked") and not x["bg"] and not x["signal"] for x in a.items)
        from .tk_workbench import sync
        sync(self)
        locked = bool(item) and self.session.intervals_locked(self.index)
        available = any(x.get("role") == "blank" or not self.session.intervals_locked(i)
                        for i, x in enumerate(a.items))
        blank = item.get("role") == "blank"
        self.auto_menu.entryconfigure(0, state="normal" if blank or (editable and not locked) else "disabled",
                                      label=self.text("Проверить выбросы фона", "Review background spikes") if blank
                                      else self.text("Текущее измерение", "Current measurement"))
        self.auto_menu.entryconfigure(2, state="normal" if new else "disabled")
        states = (manual and not locked, manual and not locked, available, new,
                  self.session.history.can_undo, self.session.history.can_redo)
        for widget, enabled in zip(self.controls, states):
            widget.configure(state="normal" if enabled else "disabled")
        previous = self.channels.selection()
        focus = self.channels.focus()
        self.channels.delete(*self.channels.get_children())
        self.chart = None
        if item:
            self.colors = {k: PALETTE[i % len(PALETTE)] for i,k in enumerate(a.trace(self.index)["channels"])}
            for key, color in self.colors.items():
                if color not in self.swatches:
                    dot = tk.PhotoImage(master=self.root, width=11, height=11)
                    dot.put(color, to=(0, 0, 11, 11))
                    self.swatches[color] = dot
                self.channels.insert("", "end", iid=key, text="  " + isotope(key),
                                     image=self.swatches[color])
            kept = [k for k in previous if k in self.colors]
            self.channels.selection_set(kept or list(self.colors)[:8])
            if focus in self.colors:
                self.channels.focus(focus)
        self.inspector.refresh()
        chips(self)
        self.redraw()


    def ask_spikes(self, rows, parent=None):
        from .auto_spikes import CHOICES
        from .tk_calibration import _Dialog, _button, _table
        t = self.text
        dlg = _Dialog(self, t("Выбросы сигнала", "Signal spikes"), parent, 750, 555)
        ttk.Label(dlg.wrapper, text=t("Подозрительные участки", "Suspect ranges") + f" · {len(rows)}").pack(anchor="w")
        ttk.Label(dlg.wrapper, wraplength=604, text=t(
            "Снимите отметки с реальных пиков. Красным показан участок исключения для первого канала строки.",
            "Uncheck real peaks. Red marks the exclusion for the first channel in the row.")
        ).pack(anchor="w", pady=6)
        grid = _table(dlg.wrapper, [("✓", 40), (t("Измерение", "Measurement"), 200), (t("Время, с", "Time, s"), 160),
                                    (t("Пик, CPS", "Peak, CPS"), 188)])
        for j, values in enumerate(rows):
            grid.insert("", "end", iid=str(j), values=("☑", *values))
        preview = tk.Canvas(dlg.wrapper, height=95, width=100, background="white", highlightthickness=0)
        preview.pack(fill="x", pady=5)

        def plot_peak(event=None):
            if not grid.selection():
                return
            preview.delete("all")
            points, a, b = rows.preview(int(grid.selection()[0]), max(24, preview.winfo_width()), 95)
            preview.create_rectangle(points[a][0]-6, 0, points[b][0]+6, 95, fill="#ffe5e9", outline="")
            preview.create_line(*points, fill="#713db0", width=1.6)
            for j, (x, y) in enumerate(points):
                preview.create_oval(x-3, y-3, x+3, y+3, fill="#c62546" if a <= j <= b else "#713db0", outline="")

        def toggle(event):
            if event.keysym == "space":
                key = grid.focus()
            else:
                key = grid.identify_row(event.y) if grid.identify_column(event.x) == "#1" else ""
            if key:
                grid.set(key, "0", "☐" if grid.set(key, "0") == "☑" else "☑")

        def check_all(mark):
            for key in grid.get_children():
                grid.set(key, "0", mark)

        preview.bind("<Configure>", plot_peak)
        grid.bind("<<TreeviewSelect>>", plot_peak)
        grid.bind("<Button-1>", toggle)
        grid.bind("<space>", toggle)
        grid.focus("0")
        grid.selection_set("0")
        plot_peak()
        marks = ttk.Frame(dlg.wrapper)
        marks.pack(fill="x")
        _button(marks, t("Выбрать все", "Select all"), lambda: check_all("☑"))
        _button(marks, t("Снять все", "Clear all"), lambda: check_all("☐"))
        choices = [key for key in CHOICES if key != "ask"]
        box = ttk.Combobox(dlg.footer, state="readonly", width=28, values=[t(*CHOICES[k]) for k in choices])
        box.current(0)
        box.pack(side="left")
        persist = tk.BooleanVar(dlg, False)
        ttk.Checkbutton(dlg.footer, variable=persist, text=t("Запомнить выбор", "Remember choice")).pack(side="left", padx=8)
        result = (None, False)
        def accept():
            nonlocal result
            rows.unchecked = {int(key) for key in grid.get_children() if grid.set(key, "0") != "☑"}
            result = choices[box.current()], persist.get()
            dlg.destroy()
        _button(dlg.footer, t("Применить", "Apply"), accept, "right")
        _button(dlg.footer, t("Отмена", "Cancel"), dlg.destroy, "right")
        dlg.wait_window()
        return result

    def review_spikes(self, scope):
        ids = ([self.index] if scope == "current" else
               [int(x) for x in self.samples.selection() if x.isdigit()] if scope == "selected"
               else range(len(self.session.analysis.items)))
        try:
            count = self.session.review_spikes(ids, ask_spikes=self.ask_spikes)
        except (ValueError, OSError) as exc:
            return self.error(exc)
        added = self.session.last_auto_exclusions
        if added:
            self.refresh()
        self.status.set(self.text("Подозрительные участки", "Suspect ranges") + f" · {count}   " +
                        self.text("Исключено участков", "Ranges excluded") + f" · {added}" +
                        ("   ·   Ctrl+Z" if added else ""))

    def edit(self, op, pair=None):
        if op == "auto" and self.session.analysis.items[self.index].get("role") == "blank":
            return self.review_spikes("current")
        try:
            if op in ("batch", "selected", "all"):
                ids = ([int(x) for x in self.samples.selection() if x.isdigit()] if op == "selected" else
                       [i for i, x in enumerate(self.session.analysis.items)
                        if op == "all" or x.get("unmarked") and not x["bg"] and not x["signal"]])
                done, skipped = self.session.auto_many(ids, ask_spikes=self.ask_spikes)
            elif op == "auto":
                self.session.auto(self.index, ask_spikes=self.ask_spikes)
            elif op in ("undo", "redo"):
                getattr(self.session, op)()
            else:
                item = self.session.analysis.items[self.index]
                bounds = {k: item[k] for k in ("bg", "signal")}
                bounds[op] = pair
                Shell(self.session).intervals(self.index, **bounds)
        except (ValueError, OSError) as exc:
            return self.error(exc)
        bounds = self.bounds if op in ("bg", "signal") else None
        self.refresh()
        self.bounds = bounds
        if op in ("batch", "selected", "all"):
            self.status.set(self.text("Размечено", "Marked") + f"  {len(done)}   ·   " +
                            self.text("Пропущено", "Skipped") + f"  {len(skipped)}")

        if op in ("batch", "selected", "all", "auto") and self.session.last_auto_exclusions:
            self.status.set(self.status.get() + "  ·  " + self.text("Исключено участков", "Ranges excluded")
                            + f" · {self.session.last_auto_exclusions}  ·  Ctrl+Z")

    def arm(self):
        self.canvas.configure(cursor="crosshair")
        self.status.set(self.text("Протяните мышью по графику. Esc отменяет выбор.",
                                  "Drag across the plot. Press Esc to cancel."))

    def cancel(self):
        self.drag = None
        self.tool.set("")
        self.canvas.configure(cursor="")
        self.canvas.delete("drag")
        items = self.session.analysis.items
        if not items:
            self.status.set(self.brand)
            return
        t = self.text
        parts = [f"{self.index+1} / {len(items)}", items[self.index]["name"]]
        if items[self.index].get("unmarked"):
            parts.append(t("Разметка не завершена", "Intervals incomplete"))
        if self.mode.get() in ("signal", "series") and items[self.index].get("role") != "blank":
            parts.append(t("↔ Перенос за подпись · края меняют размер · Shift для сдвига графика",
                           "↔ Drag label to move · edges resize · Shift to pan"))
        if items[self.index].get("masks") and self.mode.get() == "signal":
            parts.append(t("Красная зона · тяните для переноса, ПКМ для удаления",
                           "Drag a red range to move it, right-click to remove"))
        for key, bounds in Shell(self.session).window_info(self.index).items():
            name = t("Фон", "Background") if key == "bg" else t("Сигнал", "Signal")
            parts.append(f"{name}  {bounds['start']:.4g}–{bounds['end']:.4g} " + t("с", "s"))
        self.status.set("    ·    ".join(parts))


    def redraw(self, *_):
        if self.pending is not None:
            self.root.after_cancel(self.pending)
        self.pending = self.root.after_idle(self.paint)

    def paint(self):
        self.pending = self.plan = None
        self.handles = []
        c = self.canvas
        c.delete("decor", "cursor_values")
        self._previous_paths = getattr(self, "_paths", {})
        self._paths = {}
        try:
            self._paint_chart()
        finally:
            for node, *_ in self._previous_paths.values():
                c.delete(node)
            self._previous_paths.clear()
            c.addtag_all("decor")
            c.dtag("curves", "decor")
            c.tag_raise("curves")
            c.tag_raise("drag")

    def _path(self, key, path, color):
        c = self.canvas
        point = len(path) == 2
        if point:
            x, y = path
            path = [x-1, y-1, x+1, y+1]
        previous = self._previous_paths.pop(key, None)
        if previous and previous[1] == point:
            node = previous[0]
            c.coords(node, *path)
            if color != previous[2]:
                c.itemconfigure(node, fill=color)
        else:
            if previous:
                c.delete(previous[0])
            if point:
                node = c.create_oval(*path, fill=color, outline="", tags="curves")
            else:
                node = c.create_line(path, fill=color, width=1.3, tags="curves")
        self._paths[key] = (node, point, color)

    def _paint_chart(self):
        c, t = self.canvas, self.text
        w, h = c.winfo_width(), c.winfo_height()
        if w < 200 or h < 150:
            return
        try:
            chart = crop(self.visible(), self.bounds)
            plan = self.plan = chart.plan(w-_LEFT-24, h-_TOP-59)
        except ValueError as exc:
            msg = str(exc) if self.session.analysis.items else t("Откройте проект или импортируйте данные",
                                               "Open a project or import data")
            if self.lang == "ru" and msg == "No visible values on this scale.":
                msg = "Нет видимых значений. Попробуйте отключить Лог Y."
            c.create_text(w/2, h/2-24, text=msg, width=w-36, justify="center",
                          fill=self.spec["accent"], font=("TkDefaultFont", 13, "bold"))
            if not self.session.analysis.items:
                c.create_text(w/2, h/2+21, text=t(
                    "Ctrl+O   ·   ACF, CSV, TSV, TXT, PXP, ZIP, RAR",
                    "Ctrl+O   ·   ACF, CSV, TSV, TXT, PXP, ZIP, RAR"),
                    width=w-36, justify="center", fill="#534862")
            return
        x0, y0 = _LEFT, _TOP
        x1, y1 = x0+plan.width, y0+plan.height
        ink = "#49405e"
        c.create_text(x0, 20, anchor="w", text=chart.title, fill=self.spec["accent"], font=("TkDefaultFont", 12, "bold"))
        self.regions(plan)
        for v, label in _ticks(plan.xlim, plan.width//85):
            x = x0 + plan.x(v)
            c.create_line(x, y0, x, y1, fill="#e2deec", dash=(2, 4))
            c.create_text(x, y1+14, text=label, fill=ink)
        if self.heat.get():
            self.heatmap(plan, chart)
            c.create_text((x0+x1)/2, h-15, text=chart.xlabel+"   ·   "+chart.ylabel)
            return
        for v, label in _ticks(plan.ylim, plan.height//52, chart.log):
            y = y0 + plan.y(v)
            c.create_line(x0, y, x1, y, fill="#e2deec", dash=(2, 4))
            c.create_text(x0-8, y, text=label, anchor="e", fill=ink)
        c.create_line(x0, y0, x0, y1, x1, y1, fill="#9e94b4")
        c.create_text((x0+x1)/2, h-15, text=chart.xlabel, fill=ink)
        c.create_text(15, (y0+y1)/2, angle=90, text=chart.ylabel, fill=ink)
        for key, points in plan.curves.items():
            color = plan.colors[key]
            path = []
            run = 0
            for pt in chain(points, (None,)):
                if pt is not None:
                    path.extend((x0+plan.x(pt[0]), y0+plan.y(pt[1])))
                elif path:
                    self._path((key, run), path, color)
                    run += 1
                    path.clear()


def run(spec, paths, *, reset, lang):
    from . import components, language
    language.activate(lang)
    root = tk.Tk()
    root.withdraw()
    try:
        ui = Desktop(root, spec, reset, lang)
        if paths:
            ui.open_paths(paths, prompt=True)
        if spec.get("fallback"):
            ui.status.set(ui.text("Не удалось запустить выбранную оболочку. Открыта Tk. Проверьте плагин в центре плагинов.",
                                  "The selected shell failed to start. Tk opened instead. Check the plugin in Plugin Center."))
        root.deiconify()
        if components.INSTALLED:
            from .tk_tools import check_updates
            root.after(3500, lambda: check_updates(root, lang, automatic=True))
        root.mainloop()
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass  # The normal close action already destroyed Tk.
    return 0
