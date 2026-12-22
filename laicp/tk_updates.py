"""Tk release notice. Only an explicit click may install a verified component."""
import json
import os
from queue import Empty, SimpleQueue
import sys
from threading import Thread
from time import monotonic, time
import tkinter as tk
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText
import webbrowser

from launcher.fast_start import sci_root
from . import CORE_VERSION, component_updates, components, core_manager, shell_plugins, update_sources


_RELEASES = "https://github.com/ABKuznetsov/Ablate/releases/latest"
_POLL_MS = 120


def show_changes(root, lang, *, automatic=False):
    from . import release_notes

    content = release_notes.current(lang, unseen=automatic)
    if content is None:
        return
    existing = getattr(root, "_release_notes_window", None)
    if existing is not None and existing.winfo_exists():
        existing.lift()
        return existing
    title, notes = content
    window = root._release_notes_window = tk.Toplevel(root)
    window.title(title)
    window.transient(root)
    text = ScrolledText(window, width=64, height=10, wrap="word", padx=12, pady=10)
    text.insert("1.0", "\n\n".join("• " + entry for entry in notes))
    text.configure(state="disabled")
    text.pack(padx=10, pady=(10, 0), fill="both", expand=True)
    ttk.Button(window, text="Закрыть" if lang == "ru" else "Close", command=window.destroy).pack(pady=10)
    window.bind("<Escape>", lambda _: window.destroy())
    try:
        release_notes.remember()
    except OSError:
        pass
    return window


def _settings():
    try:
        data = json.loads((shell_plugins._profile() / "tk-updates.json").read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        pass
    return {"startup": False}


def _save(values):
    from .tk_shell import _write
    folder = shell_plugins._profile()
    folder.mkdir(parents=True, exist_ok=True)
    _write(folder / "tk-updates.json", json.dumps({**_settings(), **values}).encode())


def _stamp(key):
    return update_sources.stamp(key, sys.platform)


def _install(source, release, result):
    try:
        if source == "core":
            core_manager.install(release)
        elif source == "shell" and release.component == source:
            path = component_updates.download(release, sci_root() / "updates" / "ablate" / release.sha256)
            components.change("shell", "install", path, release.sha256)
        else:
            raise ValueError("Invalid component")
    except Exception as exc:
        result.put(str(exc) or type(exc).__name__)
    else:
        result.put(None)


def check_updates(root, lang, automatic=False):
    """Share a pending background check with Help without starting duplicate lookups."""
    previous = getattr(root, "_ablate_updates", None)
    if previous:
        if not automatic:
            previous.show()
        return previous
    sources = update_sources.sources(os.name, sys.platform)
    recent = {}
    if automatic:
        settings = _settings()
        if not components.INSTALLED or settings.get("startup", True) is not True:
            return
        recent = {key: update_sources.recent(settings.get(_stamp(key)), time()) for key in sources}
        sources = {key for key in sources if recent[key] is None}
        if not sources:
            return
    notice = _Notice(root, lang, sources, recent)
    root._ablate_updates = notice
    if not automatic:
        notice.show()
    update_sources.start(sources, notice.results)
    notice.timer = root.after(_POLL_MS, notice.poll)
    return notice


class _Notice:
    def __init__(self, root, lang, sources, recent):
        self.root, self.lang = root, lang
        self.sources, self.recent = sources, recent
        self.results = SimpleQueue()
        self.deadline = monotonic() + 30
        self.answers, self.offers = {}, []
        self.window = self.timer = self.offer = None
        self.installing = False

    def text(self, ru, en):
        return ru if self.lang == "ru" else en

    def show(self):
        if self.window:
            self.window.deiconify()
            self.window.lift()
            return
        # A manual check bypasses the daily cache, including during an automatic retry.
        if self.recent and self.timer:
            extra = update_sources.sources(os.name, sys.platform) - self.sources
            update_sources.start(extra, self.results)
            self.sources = self.sources | extra
            self.recent = {}
            self.deadline = monotonic() + 30
        t = self.text
        self.window = win = tk.Toplevel(self.root)
        win.transient(self.root)
        win.title(t("Обновления Ablate", "Ablate updates"))
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.bind("<Escape>", lambda _: self.close())
        body = ttk.Frame(win, padding=16)
        body.pack(fill="both", expand=True)
        self.title = ttk.Label(body, style="Head.TLabel", text=t("Проверяем обновления…", "Checking for updates…"))
        self.title.pack(anchor="w")
        self.notes = ScrolledText(body, font="TkDefaultFont", width=63, height=10, wrap="word",
                                  padx=8, pady=8, relief="flat", state="disabled")
        self.status = ttk.Label(body, wraplength=480)
        self.status.pack(anchor="w", pady=8)
        self.warning = ttk.Label(body, wraplength=480)
        self.warning.pack(anchor="w")
        self.startup = tk.BooleanVar(win, _settings().get("startup", True) is True)
        ttk.Checkbutton(body, text=t("Проверять при запуске раз в сутки", "Check on startup once a day"),
                        command=self.toggle, variable=self.startup).pack(anchor="w", pady=8)
        row = ttk.Frame(body)
        row.pack(fill="x")
        self.install = ttk.Button(row, style="Open.TButton", command=self.accept)
        self.later = ttk.Button(row, text=t("Закрыть", "Close"), command=self.advance)
        self.later.pack(side="right", padx=6)

    def toggle(self):
        try:
            _save({"startup": self.startup.get()})
        except OSError:
            self.startup.set(not self.startup.get())
            self.warning.configure(text=self.text("Не удалось сохранить настройку.", "Could not save setting."))

    def close(self):
        if self.installing:
            return
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None
        if self.window:
            self.window.destroy()
        self.root._ablate_updates = None

    def poll(self):
        self.timer = None
        while True:
            try:
                key, release, notes, ok = self.results.get_nowait()
            except Empty:
                break
            self.answers[key] = (release, notes) if ok else None
        if len(self.answers) < len(self.sources) and monotonic() < self.deadline:
            self.timer = self.root.after(_POLL_MS, self.poll)
            return
        automatic = self.window is None
        if automatic and _settings().get("startup", True) is not True:
            return self.close()
        stamps = {}
        available = {}
        for key, answer in self.answers.items():
            if answer:
                release, _ = answer
                available[key] = release
                stamps[_stamp(key)] = f"{int(time())}|{getattr(release, 'version', '')}"
        if components.INSTALLED and stamps:
            try:
                _save(stamps)
            except OSError:
                pass  # A read-only profile must not prevent a manual update.
        shell, app = update_sources.preferred(available.get("shell"), available.get("app"), self.recent)
        for key, release in (("shell", shell), ("core", available.get("core")),
                             ("plugins", available.get("plugins")), ("app", app)):
            if release:
                self.offers.append((key, release, self.answers[key][1] if key == "core" else release.summary))
        if automatic:
            if not self.offers:
                return self.close()
            self.show()
        t = self.text
        failed = sorted(self.sources - available.keys())
        if failed and not automatic:
            self.warning.configure(text=t("Не удалось проверить ", "Could not check ") +
                                   ", ".join(self.name(key) for key in failed))
        if self.offers:
            self.advance()
        else:
            self.title.configure(text=t("Обновления Ablate", "Ablate updates") if failed
                                 else t("Новых версий нет.", "You are up to date."))

    def name(self, key):
        return {"app": self.text("Установщик Ablate", "Ablate installer"), "core": "Scientific Core",
                "plugins": self.text("Обновления плагинов", "Plugin updates"),
                "shell": self.text("Оболочка Ablate", "Ablate shell")}[key]

    def advance(self):
        if self.installing:
            return
        if not self.offers:
            return self.close()
        self.offer = key, release, notes = self.offers.pop(0)
        t = self.text
        version = CORE_VERSION if key == "core" else components.RUNNING.get(key) or components.APP["version"]
        self.title.configure(text=self.name(key) if key == "plugins" else f"{self.name(key)}    {version}  →  {release.version}")
        self.notes.pack(fill="both", expand=True, before=self.status, pady=(10, 0))
        self.notes.configure(state="normal")
        self.notes.delete("1.0", "end")
        text = (notes or "").strip() or t("Список изменений не опубликован.", "Release notes unavailable.")
        self.notes.insert("end", text if len(text) <= 32768 else text[:32768] + "…")
        self.notes.configure(state="disabled")
        self.later.configure(text=t("Позже", "Later"))
        self.install.pack_forget()
        if key == "plugins":
            self.install.configure(text=t("Центр плагинов…", "Plugin Center…"))
            self.install.pack(side="right", before=self.later)
            self.status.configure(text=t("Выберите обновления в центре плагинов.", "Choose updates in Plugin Center."))
        elif key == "app" or components.INSTALLED:
            self.install.configure(text=t("Открыть GitHub", "Open GitHub") if key == "app"
                                   else t("Установить", "Install"))
            self.install.pack(side="right", before=self.later)
            self.status.configure(text=t("Сохраните проект и закройте Ablate перед запуском установщика.",
                                         "Save your project and close Ablate before running the installer.")
                                  if key == "app" else t("После установки потребуется перезапуск Ablate.",
                                                        "Restart Ablate after installation."))
        else:
            self.status.configure(text=t("Для обновления нужна установленная копия Ablate.",
                                         "Updates require an installed copy of Ablate."))

    def accept(self):
        if self.installing or not self.offer:
            return
        key, release, _ = self.offer
        if key == "plugins":
            from .tk_tools import show_plugins
            center = show_plugins(self.root, self.lang)
            if not center.busy:
                center.display_offers(release.offers)
            self.advance()
            return
        if key == "app":
            # Never start an executable or close an unsaved project from the updater.
            if webbrowser.open(_RELEASES):
                self.advance()
            else:
                self.status.configure(text=_RELEASES)
            return
        if not components.INSTALLED:
            return
        self.installing = True
        self.install.pack_forget()
        self.later.configure(state="disabled")
        self.status.configure(text=self.text("Загружаем и проверяем пакет…", "Downloading and verifying…"))
        self.result = SimpleQueue()
        Thread(target=_install, args=(key, release, self.result), name="ablate-install", daemon=False).start()
        self.timer = self.root.after(_POLL_MS, self.finish)

    def finish(self):
        try:
            error = self.result.get_nowait()
        except Empty:
            self.timer = self.root.after(_POLL_MS, self.finish)
            return
        self.timer = None
        self.installing = False
        self.offer = None
        t = self.text
        self.later.configure(text=t("Далее", "Next") if self.offers else t("Закрыть", "Close"), state="normal")
        self.status.configure(text=t("Не удалось установить обновление.", "Update failed.") + " " + error
                              if error else t("Установлено. Сохраните проект и перезапустите Ablate.",
                                              "Installed. Save your project and restart Ablate."))
