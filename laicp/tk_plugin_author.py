"""Tk controls for the shared plugin authoring form."""
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk
from tkinter.scrolledtext import ScrolledText

from . import plugin_authoring as authoring
from .file_io import write_file


class PluginAuthor(tk.Toplevel):
    def __init__(self, parent, lang, context=None):
        super().__init__(parent)
        self.lang = lang
        self.context = context or authoring.capture
        self.title(self.text(authoring.TITLE))
        self.transient(parent)
        self.geometry(f"{min(940, self.winfo_screenwidth()-60)}x{min(590, self.winfo_screenheight()-90)}")
        self.minsize(630, 400)
        self.bind("<Escape>", lambda _event: self.destroy())
        frame = ttk.Frame(self, padding=14)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(3, weight=1)

        self.name = tk.StringVar(self, self.text(("Мой плагин", "My plugin")))
        self.identifier = tk.StringVar(self, "my-plugin")
        for row, field, variable in ((0, "name", self.name), (1, "id", self.identifier)):
            ttk.Label(frame, text=self.text(authoring.FORM_LABELS[field])).grid(row=row, column=0, sticky="w")
            ttk.Entry(frame, textvariable=variable).grid(row=row, column=1, sticky="ew", pady=(0, 6))

        caption = self.text(authoring.FORM_LABELS["brief"]) + " (" + self.text(authoring.FORM_LABELS["optional"]) + ")"
        ttk.Label(frame, text=caption, wraplength=190).grid(row=2, column=0, sticky="nw", padx=(0, 8))
        style = ttk.Style(self)
        base = style.lookup("TEntry", "fieldbackground") or self.cget("background")
        ink = style.lookup("TLabel", "foreground") or "black"
        fonts = dict(bg=base, fg=ink, insertbackground=ink, font="TkDefaultFont", padx=8, pady=6)
        self.brief = ScrolledText(frame, height=2, width=32, wrap="word", **fonts)
        self.brief.grid(row=2, column=1, sticky="ew", pady=(0, 8))

        body = ttk.Panedwindow(frame, orient="horizontal")
        body.grid(row=3, columnspan=2, sticky="nsew", pady=6)
        choices = ttk.Labelframe(body, text=self.text(authoring.FORM_LABELS["features"]), padding=9)
        help_frame = ttk.Labelframe(body, text=self.text(authoring.FORM_LABELS["tutorial"]), padding=6)
        body.add(choices, weight=0)
        body.add(help_frame, weight=1)
        # Allow the full checklist to be reached when interface text is enlarged.
        background = style.lookup("TFrame", "background") or self.cget("background")
        canvas = tk.Canvas(choices, width=250, borderwidth=0, highlightthickness=0, background=background)
        scroll = ttk.Scrollbar(choices, orient="vertical", command=canvas.yview)
        scroll.pack(side="right", fill="y")
        canvas.pack(fill="both", expand=True)
        canvas.configure(yscrollcommand=scroll.set)
        options = ttk.Frame(canvas)
        pane = canvas.create_window((0, 0), window=options, anchor="nw")
        options.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(pane, width=event.width))
        self.choices = {}
        for feature in authoring.FEATURES:
            mark = self.choices[feature.key] = tk.BooleanVar(self)
            ttk.Checkbutton(options, text=self.text(feature.title), variable=mark,
                            command=self.refresh).pack(anchor="w", fill="x", pady=3, padx=4)
        self.help = ScrolledText(help_frame, height=13, width=39, wrap="word", **fonts)
        self.help.pack(fill="both", expand=True)

        self.message = tk.StringVar(self)
        ttk.Label(frame, textvariable=self.message, wraplength=580).grid(row=4, columnspan=2, sticky="w")
        footer = ttk.Frame(frame)
        footer.grid(row=5, columnspan=2, sticky="ew", pady=(8, 0))
        self.close = ttk.Button(footer, text=self.text(("Закрыть", "Close")), command=self.destroy)
        self.close.pack(side="right")
        self.guide = ttk.Button(footer, text=self.text(authoring.FORM_LABELS["guide"]), command=lambda: self.save(False))
        self.guide.pack(side="left")
        self.sdk = ttk.Button(footer, text=self.text(authoring.FORM_LABELS["sdk"]), style="Open.TButton",
                              command=lambda: self.save(True))
        self.sdk.pack(side="left", padx=8)
        ttk.Label(footer, text=self.text(authoring.SDK_FORMAT_LABEL)).pack(side="left")
        self.sdk_format = ttk.Combobox(footer, state="readonly", width=5, values=list(authoring.SDK_FORMATS.values()))
        self.sdk_format.current(0)
        self.sdk_format.pack(side="left", padx=4)
        self.refresh()

    def text(self, pair):
        return authoring.local(pair, self.lang)

    def selected(self):
        return [key for key, var in self.choices.items() if var.get()]

    def refresh(self):
        chosen = self.selected()
        self.help.configure(state="normal")
        self.help.delete("1.0", "end")
        self.help.insert("1.0", authoring.tutorial(chosen, self.lang))
        self.help.configure(state="disabled")
        for button in (self.guide, self.sdk):
            button.configure(state="normal" if chosen else "disabled")
        self.message.set("")

    def save(self, for_ai):
        try:
            draft = authoring.draft(self.name.get(), self.identifier.get(), self.selected(),
                                    self.brief.get("1.0", "end-1c"), self.lang)
            format = self.sdk_format.get().lower()
            suffix = "." + format if for_ai else ".md"
            filename = draft.identifier + ("-sdk" if for_ai else "-guide") + suffix
            path = filedialog.asksaveasfilename(parent=self, initialfile=filename, defaultextension=suffix,
                                                filetypes=[(format.upper() if for_ai else "Markdown", "*" + suffix)])
            if not path:
                return None
            if Path(path).suffix.casefold() != suffix:
                raise ValueError(self.text(("Выберите файл с расширением ", "Use the extension ")) + suffix)
            context = self.context()
            data = authoring.sdk(draft, context, format=format) if for_ai else authoring.instructions(draft, context).encode("utf-8")
            write_file(path, data)
            self.message.set(self.text(("Сохранено", "Saved")) + " · " + path)
            return Path(path)
        except (OSError, ValueError, KeyError) as exc:
            self.message.set(str(exc))
            return None


def show(parent, lang, context=None):
    window = getattr(parent, "_plugin_author", None)
    if window is None or not window.winfo_exists():
        window = parent._plugin_author = PluginAuthor(parent, lang, context)
    window.lift()
    window.focus_set()
    return window

