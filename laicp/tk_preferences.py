"""Tk appearance settings that share the Qt INI profile without importing Qt."""
import configparser
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
import tkinter as tk
from tkinter import font, messagebox, ttk

from . import shell_plugins, units

_SCALES = range(80, 151, 5)
_THEMES = ("system", "light", "dark")


def _file():
    return shell_plugins._profile() / "appearance.ini"


def _ini():
    # Keep case, percent escapes and backslashes used in QSettings keys.
    cfg = configparser.ConfigParser(interpolation=None, delimiters=("=",))
    cfg.optionxform = str
    try:
        with _file().open(encoding="utf-8-sig") as src:
            cfg.read_file(src)
    except FileNotFoundError:
        pass
    except (UnicodeError, configparser.Error) as exc:
        raise ValueError(f"appearance.ini · {exc}") from exc
    return cfg


def _read():
    try:
        cfg = _ini()
    except (ValueError, OSError):
        cfg = configparser.ConfigParser(interpolation=None)

    def scale(key):
        value = cfg.get("appearance", key, fallback="")
        return int(value) if value.isascii() and value.isdigit() and len(value) <= 3 and int(value) in _SCALES else 100

    unit = cfg.get("display", "concentration", fallback="ppm")
    theme = cfg.get("appearance", "tkTheme", fallback="system")
    return dict(text=scale("text"), buttons=scale("buttons"), tables=scale("tables"),
                log=cfg.get("graphs", "log", fallback="auto"),
                unit=unit if unit in units.UNITS else "ppm",
                theme=theme if theme in _THEMES else "system",
                language=cfg.get("appearance", "language", fallback="ru"))


def _save(*, unit, before_commit=None, **preferences):
    if unit not in units.UNITS:
        raise ValueError("Invalid unit")
    cfg = _ini()
    for section, values in (("display", {"concentration": unit}), ("appearance", preferences)):
        if not values:
            continue
        if not cfg.has_section(section):
            cfg.add_section(section)
        for key, value in values.items():
            cfg.set(section, key, str(value))
    path = _file()
    path.parent.mkdir(parents=True, exist_ok=True)
    file = NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False)
    tmp = Path(file.name)
    try:
        with file:
            cfg.write(file, space_around_delimiters=False)
        if before_commit is not None and before_commit() is False:
            return False
        tmp.replace(path)
        return True
    finally:
        tmp.unlink(missing_ok=True)


def _dark(root):
    try:
        if sys.platform == "win32":
            import winreg
            key = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as settings:
                return not bool(winreg.QueryValueEx(settings, "AppsUseLightTheme")[0])
        if sys.platform == "darwin":
            return root.tk.getboolean(root.tk.call("tk::unsupported::MacWindowStyle", "isdark", "."))
        if os.environ.get("GTK_THEME"):
            return "dark" in os.environ["GTK_THEME"].lower()
    except (ImportError, OSError, tk.TclError):
        pass
    return sum(root.winfo_rgb(root.cget("background"))) < 3 * 32768


def _colors(dark, preferred):
    if dark:
        palette = dict(panel="#2c2c2c", base="#202020", text="#f3f3f3", muted="#c5c5c5", edge="#595959",
                       accent="#bc8af4", strong="#241039", hover="#443655", selected="#ac82d8", warning="#efba61",
                       disabled="#a59dab", mask="#ff929d", pressed="#d2a8ff")
    else:
        palette = dict(panel="#f5f3fa", base="#ffffff", text="#242033", muted="#62586f", edge="#d5cfe3",
                       accent="#7435b1", strong="#ffffff", hover="#e7dff5", selected="#e1cef6",
                       disabled="#81798c", mask="#a92a42", pressed="#54217e", warning="#935200")
    # Retain a custom shell's accent when the text on it is legible.
    if re.fullmatch(r"#[a-fA-F0-9]{6}", preferred):
        rgb = [int(preferred[i:i+2], 16) / 255 for i in (1, 3, 5)]
        light = sum(w * (v / 12.92 if v <= .04045 else ((v+.055)/1.055)**2.4)
                    for w, v in zip((.2126, .7152, .0722), rgb))
        if (dark and light > .36) or (not dark and light < .16):
            palette["accent"] = preferred
    return palette


def _restyle_widgets(d, previous, menu, size):
    """Recolor existing native controls. Scientific plots keep their own white surface."""
    colors = d.palette
    pending = d.root.winfo_children()
    while pending:
        widget = pending.pop()
        pending.extend(widget.winfo_children())
        if hasattr(widget, "symbol"):
            from .tk_icons import set_icon
            set_icon(d, widget, *widget.symbol)
        if isinstance(widget, tk.Menu):
            widget.configure(**menu)
        elif isinstance(widget, (tk.Toplevel, tk.Frame, tk.Canvas)):
            if widget is getattr(d, "canvas", None):
                continue
            if widget is getattr(d, "strip", None):
                widget.configure(background=colors["base"])
            elif str(widget.cget("background")) == previous["panel"]:
                widget.configure(background=colors["panel"])
            if isinstance(widget, tk.Frame):
                for key in ("edge", "accent"):
                    if str(widget.cget("highlightbackground")) == previous[key]:
                        widget.configure(highlightbackground=colors[key])
                        break
    if hasattr(d, "strip_font"):
        from .tk_layout import chips, samples
        d.strip_font.configure(size=max(9, size-1))
        chips(d)
        if previous["accent"] != colors["accent"]:
            d.hint.configure(foreground=colors["accent"])
            d.samples.tag_configure("section", foreground=colors["text"])
            for state in ("attention", "partial", "qc_warning", "unchecked"):
                d.samples.tag_configure(state, foreground=colors["warning"])
            for state in ("error", "not_calculated"):
                d.samples.tag_configure(state, foreground=colors["mask"])
            d.samples.tag_configure("excluded", foreground=colors["muted"])
            d.sparks.clear()
            samples(d, force=True)


def _style(d, prefs):
    root = d.root
    style = ttk.Style(root)
    if style.theme_use() != "clam":
        style.theme_use("clam")
    colors = _colors(d._system_dark if prefs["theme"] == "system" else prefs["theme"] == "dark",
                     d.spec.get("accent", ""))
    previous = d.palette.copy()
    d.palette.update(colors)
    base, panel, text = colors["base"], colors["panel"], colors["text"]
    edge, muted, accent = colors["edge"], colors["muted"], colors["accent"]
    selected, strong, hover = colors["selected"], colors["strong"], colors["hover"]
    disabled = colors["disabled"]
    root.configure(background=panel)
    size = round(d._font_size * prefs["text"] / 100)
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        font.nametofont(name, root=root).configure(size=size)
    default = font.nametofont("TkDefaultFont", root=root)
    scale = prefs["buttons"] / 100
    padding = round(9*scale), round(6*scale)
    style.configure(".", font="TkDefaultFont", background=panel, foreground=text, bordercolor=edge,
                    lightcolor=panel, darkcolor=panel, troughcolor=base, arrowcolor=text, focuscolor=accent,
                    selectbackground=selected, selectforeground=text, insertcolor=text)
    style.map(".", foreground=[("disabled", disabled)], background=[("active", hover)])
    for tag in ("TButton", "TMenubutton", "Toolbutton"):
        style.configure(tag, padding=padding, borderwidth=1)
        style.map(tag, background=[("disabled", panel), ("selected", accent), ("active", hover)],
                  foreground=[("disabled", disabled), ("selected", strong)])
    for tag in ("Bar.TButton", "Bar.TMenubutton"):
        style.configure(tag, padding=(round(6*scale), round(5*scale)), borderwidth=0,
                        bordercolor=panel, background=panel, relief="flat")
        style.map(tag, background=[("active", hover)], foreground=[("disabled", disabled)])
    style.configure("Open.TButton", background=accent, foreground=strong, lightcolor=accent,
                    darkcolor=accent, bordercolor=accent)
    style.map("Open.TButton", background=[("disabled", panel), ("active", colors["pressed"])],
              foreground=[("disabled", disabled), ("!disabled", strong)])
    style.configure("Tab.Toolbutton", borderwidth=0)
    style.map("Tab.Toolbutton", foreground=[("selected", accent), ("!selected", text)],
              background=[("selected", base), ("active", hover)])
    style.configure("Mask.Toolbutton", foreground=colors["mask"], bordercolor=colors["mask"])
    style.map("Mask.Toolbutton", background=[("disabled", panel), ("selected", colors["mask"]), ("active", hover)],
              foreground=[("disabled", disabled), ("selected", strong), ("!selected", colors["mask"])])
    style.configure("Head.TLabel", foreground=accent, font=(default.actual("family"), size+1, "bold"))
    style.configure("Muted.TLabel", foreground=muted)
    style.configure("Bar.TLabel", background=base, foreground=muted, padding=(12, 6))
    style.configure("Demo.TLabel", foreground=colors["warning"], padding=(3, 5))
    table_size = round(size * prefs.get("tables", 100)/100)
    table_font = (default.actual("family"), table_size)
    height = font.Font(root=root, font=table_font).metrics("linespace")
    style.configure("Treeview", font=table_font, background=base, fieldbackground=base, foreground=text,
                    rowheight=max(round(27*scale), height+8))
    style.map("Treeview", background=[("selected", selected)], foreground=[("selected", "#21132e")])
    style.configure("Treeview.Heading", font=(*table_font, "bold"), foreground=text, background=panel, padding=(4, 5))
    style.map("Treeview.Heading", background=[("active", hover)])
    style.configure("TNotebook.Tab", padding=padding)
    style.map("TNotebook.Tab", background=[("selected", base), ("active", hover), ("!selected", panel)],
              foreground=[("disabled", disabled), ("selected", accent)])
    for tag in ("TEntry", "TCombobox", "TSpinbox"):
        style.configure(tag, foreground=text, insertcolor=text, fieldbackground=base, background=base, padding=4)
        style.map(tag, foreground=[("disabled", disabled), ("!disabled", text)],
                  fieldbackground=[("disabled", panel), ("readonly", base)],
                  background=[("active", hover), ("!active", base)])
    for tag in ("TCheckbutton", "TRadiobutton"):
        style.configure(tag, indicatorbackground=base, indicatorforeground=text)
        style.map(tag, indicatorbackground=[("selected", selected), ("!selected", base)])
    for kind in ("Text", "Listbox", "Entry", "Spinbox"):
        for key, value in dict(background=base, foreground=text, insertBackground=text, font="TkTextFont",
                               selectBackground=selected, selectForeground=text, highlightBackground=edge).items():
            root.option_add(f"*{kind}.{key}", value)
    root.option_add("*Toplevel.background", panel)
    menu = dict(background=panel, foreground=text, activeBackground=accent, activeForeground=strong,
                disabledForeground=disabled, font="TkMenuFont")
    for key, value in menu.items():
        root.option_add(f"*Menu.{key}", value)
    if previous:
        _restyle_widgets(d, previous, {k.lower(): v for k, v in menu.items()}, size)


def configure(d):
    """Call before constructing menus and controls. Leave the plot canvas untouched."""
    prefs = _read()
    root = d.root
    d._system_dark = _dark(root)
    d._font_size = max(10, font.nametofont("TkDefaultFont", root=root).cget("size"))
    d.palette = {}
    _style(d, prefs)
    d.unit = tk.StringVar(root, prefs["unit"])
    d._saved_unit = prefs["unit"]

    def save_unit(*_):
        value = d.unit.get()
        if value == d._saved_unit:
            return
        try:
            _save(unit=value)
            d._saved_unit = value
        except (ValueError, OSError) as exc:
            d.unit.set(d._saved_unit)
            d.error(exc)

    d.unit.trace_add("write", save_unit)
    return d.palette


def _languages():
    from . import extensions
    result = {"en": "English"}
    try:
        manager = extensions.controller()
        if any(manager.host.details.get(k, {}).get("language") == "ru" and manager.center.allowed(k, "ui.language")
               for k in manager.center.inventory()):
            result["ru"] = "Русский"
    except (OSError, ValueError, ImportError):
        pass
    return result


class _Settings(tk.Toplevel):
    def __init__(self, desktop):
        self.d = d = desktop
        t = d.text
        languages = _languages()
        choices = dict(shell_plugins.choices())
        if "shell-qt" in choices:
            choices["shell-qt"] = "Ablate · Qt"
        self.saved_shell = shell_plugins.preference()
        if self.saved_shell not in choices:
            self.saved_shell = "tk"
        prefs = _read()
        self.saved_language = prefs["language"] if prefs["language"] in languages else "en"
        super().__init__(d.root)
        self.title(t("Настройки Ablate", "Ablate settings"))
        self.transient(d.root)
        self.bind("<Escape>", lambda _: self.destroy())
        self.resizable(True, False)
        body = ttk.Frame(self, padding=18)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        ttk.Label(body, text=t("Интерфейс", "Interface"), style="Head.TLabel").grid(
            row=0, columnspan=2, sticky="w", pady=(0, 10))
        self.inputs = {}

        def add(row, key, label, values, current):
            ttk.Label(body, text=label).grid(column=0, row=row, sticky="w", padx=(0, 18))
            box = ttk.Combobox(body, state="readonly", values=list(values.values()), width=24)
            box.grid(column=1, row=row, sticky="ew", pady=4)
            box.current(list(values).index(current))
            self.inputs[key] = box, list(values)

        add(1, "language", t("Язык", "Language"), languages, self.saved_language)
        add(2, "shell", t("Оболочка", "Shell"), choices, self.saved_shell)
        add(3, "theme", t("Тема Tk", "Tk theme"), dict(system=t("Системная", "System"),
            light=t("Светлая", "Light"), dark=t("Тёмная", "Dark")), prefs["theme"])
        sizes = {k: f"{k} %" for k in _SCALES}
        add(4, "text", t("Размер шрифта", "Font size"), sizes, prefs["text"])
        add(5, "buttons", t("Размер кнопок", "Button size"), sizes, prefs["buttons"])
        labels = {key: t(name, {"wt": "wt. %", "gt": "g/t"}.get(key, name)) for key, name in units.UNITS.items()}
        add(6, "tables", t("Шрифт таблиц", "Table font size"), sizes, prefs["tables"])
        add(7, "unit", t("Концентрации", "Concentrations"), labels, d.unit.get())
        note = t("Язык и оболочка изменятся при следующем запуске. Дополнительные оболочки и русский язык "
                 "включаются в Центре плагинов.",
                 "Language and shell changes take effect on next launch. Enable other shells and Russian "
                 "in the Plugin Center.")
        ttk.Label(body, text=note, style="Muted.TLabel", wraplength=420, justify="left").grid(
            row=8, columnspan=2, sticky="w", pady=(10, 14))
        bottom = ttk.Frame(body)
        bottom.grid(row=9, columnspan=2, sticky="ew")
        ttk.Button(bottom, text=t("Отмена", "Cancel"), command=self.destroy).pack(side="right")
        ttk.Button(bottom, text=t("Сохранить", "Save"), command=self.save, style="Open.TButton").pack(
            side="right", padx=8)
        ttk.Button(bottom, text=t("Вернуть 100 %", "Reset to 100%"), command=self.reset).pack(side="left")
        self.grab_set()

    def reset(self):
        for key in ("text", "buttons", "tables"):
            box, keys = self.inputs[key]
            box.current(keys.index(100))

    def save(self):
        values = {key: keys[box.current()] for key, (box, keys) in self.inputs.items()}
        lang = values.pop("language")
        shell = values.pop("shell")
        prefs = dict(unit=values["unit"], text=values["text"], buttons=values["buttons"], tables=values["tables"], tkTheme=values["theme"])
        if self.saved_language != lang:
            if lang not in _languages():
                messagebox.showerror(self.title(), self.d.text("Проверьте разрешения языка.",
                                                               "Check language permissions."), parent=self)
                return
            prefs["language"] = lang
        d = self.d
        switched = False

        def choose_shell():
            nonlocal switched
            if shell != self.saved_shell:
                switched = d.switch(shell) is not False
                return switched
            return True

        try:
            if not _save(**prefs, before_commit=choose_shell):
                return
        except (ValueError, OSError) as exc:
            msg = str(exc)
            if switched:
                try:
                    shell_plugins.select(self.saved_shell)
                    d.startup = self.saved_shell
                    d.choice.set(self.saved_shell)
                except (ValueError, OSError) as rollback:
                    msg += "\n" + str(rollback)
            messagebox.showerror(self.title(), msg, parent=self)
            return
        d._saved_unit = values["unit"]
        d.unit.set(values["unit"])
        _style(d, values)
        self.destroy()
        d.redraw()


def settings(d):
    try:
        return _Settings(d)
    except (ValueError, OSError, ImportError) as exc:
        return d.error(exc)
