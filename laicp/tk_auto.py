"""Automatic interval and spike options for the Tk workbench."""
import tkinter as tk
from tkinter import ttk

from . import auto_spikes, ui_auto
from .tk_calibration import _Dialog, _button


class AutoDialog(_Dialog):
    def __init__(self, desktop, scope="current", operation=None):
        super().__init__(desktop, desktop.text(*ui_auto.TITLE), width=620, height=550)
        selected = (int(key) for key in desktop.samples.selection()
                    if key.isdigit() and int(key) in desktop.visible_ids)
        self.plan = ui_auto.AutoIntervals(desktop.contract, desktop.index, selected)
        self.scope_keys = tuple(ui_auto.SCOPES)
        form = ttk.Frame(self.wrapper)
        form.pack(fill="x")
        self.operation = self.choice(form, "operation", ui_auto.OPERATIONS,
                                     operation or self.plan.initial_operation(scope), 0)
        self.scope = self.choice(form, "scope", ui_auto.SCOPES, scope, 1)
        self.status = ttk.Label(form)
        self.status.grid(row=2, column=0, columnspan=2, sticky="w", pady=5)

        boundaries = ttk.LabelFrame(self.wrapper, text=self.field("windows"), padding=8)
        boundaries.pack(fill="x", pady=5)
        policy = desktop.contract.snapshot().changes["interval_policy"]
        self.protect = tk.BooleanVar(self, policy["protect"])
        self.limit = tk.BooleanVar(self, policy["limit_spots"])
        self.protect_box = ttk.Checkbutton(boundaries, text=self.field("protect"),
                                           variable=self.protect, command=self.update_count)
        self.limit_box = ttk.Checkbutton(boundaries, text=self.field("limit"), variable=self.limit)
        self.protect_box.pack(anchor="w")
        self.limit_box.pack(anchor="w")
        options = auto_spikes.settings()
        grid = ttk.Frame(boundaries)
        grid.pack(anchor="w", pady=(6, 0))
        ttk.Label(grid, text=self.field("margins")).grid(row=0, column=0, sticky="w", padx=(0, 12))
        for column, name in enumerate(("leading", "trailing"), 1):
            ttk.Label(grid, text=self.field(name)).grid(row=0, column=column, sticky="w")
        self.margins = []
        for i, name in enumerate(("background", "signal"), 1):
            ttk.Label(grid, text=self.field(name)).grid(row=i, column=0, sticky="w")
            editors = []
            for column, value in enumerate(options.margins[i-1], 1):
                edit = ttk.Entry(grid, width=10)
                edit.insert(0, str(value).removesuffix(".0"))
                edit.grid(row=i, column=column, padx=(0, 8), pady=2)
                editors.append(edit)
            self.margins.append(editors)

        spikes = ttk.LabelFrame(self.wrapper, text=self.field("spikes"), padding=8)
        spikes.pack(fill="x", pady=5)
        self.search_spikes = tk.BooleanVar(self, options.search_spikes)
        self.search_box = ttk.Checkbutton(spikes, text=self.field("search_spikes"), variable=self.search_spikes,
                                          command=self.update_count)
        self.search_box.grid(row=0, column=0, columnspan=2, sticky="w")
        self.level = self.choice(spikes, "level", auto_spikes.LEVELS, options.level, 1)
        self.policy = self.choice(spikes, "policy", auto_spikes.CHOICES, options.policy, 2)
        self.note = ttk.Label(self.wrapper, wraplength=550)
        self.note.pack(fill="x", pady=5)

        _button(self.footer, self.field("save"), lambda: self.submit(False))
        self.run = _button(self.footer, self.field("run"), lambda: self.submit(True), "right")
        _button(self.footer, self.field("cancel"), self.destroy, "right")
        self.operation.bind("<<ComboboxSelected>>", self.update_scope)
        self.scope.bind("<<ComboboxSelected>>", self.update_count)
        self.update_scope()

    def field(self, name):
        return self.t(*ui_auto.LABELS[name])

    def choice(self, frame, name, choices, current, index):
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text=self.field(name)).grid(row=index, column=0, sticky="w", padx=(0, 12), pady=4)
        box = ttk.Combobox(frame, state="readonly", width=36, values=[self.t(*text[:2]) for text in choices.values()])
        box.current(tuple(choices).index(current))
        box.grid(row=index, column=1, sticky="ew", pady=4)
        return box

    def operation_key(self):
        return tuple(ui_auto.OPERATIONS)[self.operation.current()]

    def update_scope(self, _event=None):
        operation = self.operation_key()
        scope = self.scope_keys[self.scope.current()]
        self.scope_keys = ui_auto.scope_keys(operation)
        self.scope.configure(values=[self.t(*ui_auto.SCOPES[key]) for key in self.scope_keys])
        self.scope.current(self.scope_keys.index(scope) if scope in self.scope_keys else 0)
        enabled = operation == "mark"
        self.protect_box.state(["!disabled" if enabled else "disabled"])
        self.limit_box.state(["!disabled" if enabled else "disabled"])
        self.search_box.state(["!disabled" if enabled else "disabled"])
        for editor in (edit for pair in self.margins for edit in pair):
            editor.state(["!disabled" if enabled else "disabled"])
        self.update_count()

    def update_count(self, _event=None):
        operation, scope = self.operation_key(), self.scope_keys[self.scope.current()]
        state = self.plan.state(operation, scope, self.protect.get(), self.search_spikes.get())
        self.level.configure(state="readonly" if state.level else "disabled")
        self.policy.configure(state="readonly" if state.policy else "disabled")
        self.note.configure(text=self.t(*state.note) if state.note else "")
        self.status.configure(text=self.t(*state.status))
        self.run.state(["!disabled" if state.enabled else "disabled"])

    def submit(self, execute):
        try:
            result = self.plan.submit(
                self.operation_key(), self.scope_keys[self.scope.current()], execute,
                self.protect.get(), self.search_spikes.get(), tuple(auto_spikes.LEVELS)[self.level.current()],
                tuple(auto_spikes.CHOICES)[self.policy.current()], self.limit.get(),
                [[edit.get() for edit in pair] for pair in self.margins])
            if result is None:
                return
            lock_changed, request = result
        except (OSError, ValueError) as exc:
            self.error(exc)
            return
        desktop = self.d
        self.destroy()
        ui_auto.apply_request(desktop, lock_changed, request, lambda: desktop.edit("auto"))
