"""Tk series-check dialog. Its data and available actions are shared with Qt."""
import tkinter as tk
from tkinter import ttk

from . import tk_layout, ui_inspection as spec, ui_review
from .language import tr
from .notation import isotope
from .tk_processing import _Choice, _Dialog, _field, _line, _number, _table, select_measurement


class InspectionDialog(_Dialog):
    def __init__(self, desktop):
        t = desktop.text
        super().__init__(desktop, t(*spec.TITLE))
        self.snapshot = desktop.session.analysis
        self.summary = ttk.Label(self.body)
        self.summary.pack(anchor="w")
        initial = ui_review.inspection_options(self.snapshot)
        row = _line(self.body)
        ttk.Label(row, text=t(*spec.FIELDS["channel"])).pack(side="left")
        channels = {c: isotope(c) for trace in self.snapshot.raw["traces"] for c in trace["channels"]}
        self.channel = _Choice(row, {"": t("Все каналы", "All channels"), **channels}, "")
        self.calibration = tk.BooleanVar(self, initial["calibration"])
        ttk.Checkbutton(row, text=t(*spec.FIELDS["calibration"]), variable=self.calibration,
                        command=self.invalidate).pack(side="left")
        row = _line(self.body)
        self.fields = {}
        for key, default in (("min_count", initial["min_count"]), ("rsd_limit", initial["rsd_limit"]), ("saturation", 0)):
            ttk.Label(row, text=t(*spec.FIELDS[key])).pack(side="left")
            value = self.fields[key] = _field(row, default, width=8)
            value.trace_add("write", self.invalidate)
        self.channel.bind("<<ComboboxSelected>>", self.invalidate)
        self.button(row, t(*spec.ACTIONS["check"]), self.check, primary=True)
        ttk.Label(self.body, text=t(*spec.HINT), wraplength=760).pack(anchor="w", pady=6)
        self.grid = _table(self.body, [(t(*field), width) for field, width in zip(spec.HEADERS, (55, 170, 95, 360))])
        self.grid.bind("<Double-1>", lambda _: self.run(self.jump))
        self.grid.bind("<Return>", lambda _: self.run(self.jump))
        footer = self.build(840)
        self.show_all = self.button(footer, t(*spec.ACTIONS["filter"]), self.filter)
        self.go_to = self.button(footer, t(*spec.ACTIONS["jump"]), self.jump, primary=True)
        self.check()

    def invalidate(self, *_):
        self.rows = []
        self.grid.delete(*self.grid.get_children())
        self.summary.configure(text=self.t(*spec.STALE))
        for button in (self.show_all, self.go_to):
            button.state(["disabled"])

    def check(self):
        if self.snapshot is not self.d.session.analysis:
            raise ValueError(self.t("Откройте проверку для текущей серии.", "Reopen the check for the current series."))
        options = {key: _number(entry.get()) for key, entry in self.fields.items()}
        minimum = options["min_count"]
        if minimum.is_integer():
            options["min_count"] = int(minimum)
        options.update(calibration=self.calibration.get(), channel=self.channel.key())
        states = tuple(self.d.review.states())
        self.rows, total, flagged = spec.result(self.snapshot, states, options)
        self.checked = self.snapshot, states, flagged
        self.options = options
        self.summary.configure(text=f"{tr('Проверено')}   {total}     ·     {tr('С замечаниями')}   {len(flagged)}"
                                    f"     ·     {tr('Без замечаний')}   {total-len(flagged)}")
        self.grid.delete(*self.grid.get_children())
        for i, row in enumerate(self.rows):
            self.grid.insert("", "end", iid=str(i), values=[tr(text) for text in spec.display_row(self.snapshot, row)])
        for button in (self.show_all, self.go_to):
            button.state(["!disabled" if self.rows else "disabled"])
        if self.rows:
            self.grid.selection_set("0")
            self.grid.focus("0")

    def filter(self):
        if self.rows and self.snapshot is self.d.session.analysis:
            d = self.d
            d.inspection_options, d.inspection = self.options.copy(), self.checked
            d.filter.set("")
            d.filter_type.current(list(d.navigation["filters"]).index("warnings"))
            tk_layout.samples(d, True)
            select_measurement(d, self.rows[0][0])
            self.destroy()

    def jump(self):
        selected = self.grid.selection()
        if selected and self.snapshot is self.d.session.analysis:
            index = self.rows[int(selected[0])][0]
            select_measurement(self.d, index)
            self.d.show_mode("signal")
            self.destroy()

