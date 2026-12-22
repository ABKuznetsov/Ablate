"""Native plugin inventory for the base desktop. No PySide imports or pip on startup."""
from hashlib import sha256
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from launcher import sci
from launcher.fast_start import sci_root
from . import components, extensions, plugin_catalogue, plugin_install, plugin_repositories as repos
from . import plugin_storage, plugin_ui, qt_plugin, sci_package, shell_plugins
from .tk_updates import check_updates

_QT = qt_plugin.ID


def show_plugins(root, lang, author_context=None):
    existing = getattr(root, "_plugin_center", None)
    if existing is not None and existing.winfo_exists():
        existing.lift()
        existing.focus_set()
        return existing
    root._plugin_center = PluginCenter(root, lang, author_context)
    return root._plugin_center


def _setup_qt():
    # A launcher installed before the optional Qt pack only supports a prebuilt Sci.
    if not hasattr(sci, "install_qt"):
        raise ValueError("Для установки Qt обновите Ablate через установщик Windows.")
    return sci.install_qt()


class PluginCenter(tk.Toplevel):
    def __init__(self, parent, lang, author_context=None):
        super().__init__(parent)
        self.lang = lang
        self.author_context = author_context
        self.manager = extensions.controller()
        self.offers = {}
        self.rows = {}
        self.busy = False
        self.review = None
        self.transient(parent)
        t = self.text
        self.title(t("Центр плагинов", "Plugin Center"))
        self.geometry(f"{min(980, self.winfo_screenwidth()-60)}x{min(495, self.winfo_screenheight()-90)}")
        self.minsize(630, 315)
        self.protocol("WM_DELETE_WINDOW", self.close)
        top = ttk.Frame(self, padding=(14, 14, 14, 10))
        top.pack(fill="x")
        ttk.Label(top, text=self.title(), style="Head.TLabel").pack(side="left")
        self.check_button = ttk.Button(top, text=t("Проверить обновления", "Check for updates"), command=self.check)
        self.check_button.pack(side="right")
        self.add = ttk.Button(top, text=t("Установить из файла…", "Install from file…"), command=self.local)
        self.add.pack(side="right", padx=8)
        self.repositories = ttk.Button(top, text=t("Репозитории…", "Repositories…"), command=self.edit_repositories)
        self.repositories.pack(side="right")
        self.restore = ttk.Menubutton(top, text=t("Вернуть из комплекта…", "Restore from included packages…"))
        self.restore_menu = tk.Menu(self.restore, tearoff=False)
        self.restore.configure(menu=self.restore_menu)
        self.generation = 0
        bottom = ttk.Frame(self, padding=(14, 10))
        bottom.pack(side="bottom", fill="x")
        self.status = tk.StringVar(self)
        self.progress = ttk.Progressbar(bottom, mode="indeterminate", length=90)
        self.dismiss = ttk.Button(bottom, text=t("Закрыть", "Close"), command=self.close)
        self.dismiss.pack(side="right")
        from .plugin_authoring import TITLE
        self.author = ttk.Button(bottom, text=t(*TITLE) + "…", command=self.open_author)
        self.author.pack(side="left", padx=(0, 8))
        ttk.Label(bottom, textvariable=self.status, wraplength=480).pack(side="left", fill="x", expand=True)
        ttk.Label(self, text=t("Выбор оболочки — в настройках. Изменения вступят в силу при следующем запуске.",
                              "Choose a shell in Settings. Changes take effect on the next launch."),
                  padding=(14, 2), wraplength=600).pack(side="bottom", fill="x")
        outer = ttk.Frame(self, padding=(14, 4))
        outer.pack(fill="both", expand=True)
        self.canvas = canvas = tk.Canvas(outer, background="white", bd=0, highlightthickness=0)
        xbar = ttk.Scrollbar(outer, orient="horizontal", command=canvas.xview)
        ybar = ttk.Scrollbar(outer, command=canvas.yview)
        xbar.pack(side="bottom", fill="x")
        ybar.pack(side="right", fill="y")
        canvas.pack(fill="both", expand=True)
        canvas.configure(xscrollcommand=xbar.set, yscrollcommand=ybar.set)
        self.table = tk.Frame(canvas, background="white")
        self.table.columnconfigure(0, weight=1)
        item = canvas.create_window((0, 0), anchor="nw", window=self.table)
        def size(_=None):
            canvas.itemconfigure(item, width=max(self.table.winfo_reqwidth(), canvas.winfo_width()))
            canvas.configure(scrollregion=canvas.bbox("all"))
        self.table.bind("<Configure>", size)
        canvas.bind("<Configure>", size)
        self.bind("<MouseWheel>", lambda e: canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        self.refresh()
        self.after(350, self.check)

    def text(self, ru, en):
        return ru if self.lang == "ru" else en

    def open_author(self):
        from .tk_plugin_author import show
        return show(self.master, self.lang, self.author_context)

    def close(self):
        if not self.busy:
            self.destroy()

    def refresh(self):
        self.manager.reload()
        t = self.text
        self.restore_menu.delete(0, "end")
        removed = plugin_storage.removed_bundles()
        if removed:
            for key in removed:
                self.restore_menu.add_command(label=key, command=lambda name=key: self.restore_bundle(name))
            self.restore.pack(side="right", padx=8)
        else:
            self.restore.pack_forget()
        for widget in self.table.winfo_children():
            widget.destroy()
        self.rows.clear()
        info = self.manager.center.inventory()
        headings = (t("Плагин", "Plugin"), t("Вкл.", "On"), t("Разрешения", "Permissions"),
                    t("Текущая", "Current"), t("Доступная", "Available"), "")
        for i, caption in enumerate(headings):
            tk.Label(self.table, text=caption, fg="#573682", bg="#efeaf7", anchor="w" if i == 0 else "center",
                     padx=12, pady=9).grid(row=0, column=i, sticky="nsew")
        keys = sorted(set(self.manager.packages()) | set(self.offers), key=lambda k: (k != _QT, k))
        for row, key in enumerate(keys, 1):
            offer = self.offers.get(key)
            current = info.get(key)
            bg = "#faf8fd" if row % 2 == 0 else "white"
            title = self.manager.host.details.get(key, {}).get("title") or (offer.title if offer else key)
            if key == _QT:
                title = "Ablate · Qt"
            body = tk.Frame(self.table, bg=bg)
            body.grid(row=row, column=0, sticky="nsew")
            tk.Label(body, text=title, fg="#221632", bg=bg, padx=12, pady=7, anchor="w", wraplength=300,
                     justify="left").pack(fill="x")
            source = offer.repository if offer else repos.external_repository(key)
            if source:
                tk.Label(body, text=source, fg="#665581", bg=bg, padx=12, anchor="w").pack(fill="x")
            if key == _QT:
                tk.Label(body, text=t("Калибровка и полный анализ", "Calibration and full analysis"),
                         fg="#665581", bg=bg, padx=12, pady=1, anchor="w").pack(fill="x")
            def cell(column):
                frame = tk.Frame(self.table, background=bg, padx=9, pady=7)
                frame.grid(row=row, column=column, sticky="nsew")
                return frame
            toggle = rights = action = None
            if current:
                policy = self.manager.center.policy(key)
                active = tk.BooleanVar(self, policy["active"])
                toggle = tk.Checkbutton(cell(1), variable=active, bg=bg, activebackground=bg, selectcolor="white",
                                        fg="#633594", command=lambda k=key, v=active: self.toggle(k, v))
                toggle.pack(expand=True)
                rights = ttk.Button(cell(2), text=f'{len(policy["grants"])} / {len(current["features"])} …',
                                    command=lambda k=key: self.permissions(k))
                rights.pack(expand=True)
            version = current["version"] if current else "—"
            available = offer.asset.version if offer else "—"
            for col, value in ((3, version), (4, available)):
                tk.Label(cell(col), text=value, bg=bg, fg="#3f3451").pack(expand=True)
            last = cell(5)
            if key in self.manager.errors:
                action = ttk.Button(last, text=t("Ошибка", "Error"),
                                    command=lambda k=key: messagebox.showerror(k, self.manager.errors[k], parent=self))
            elif offer and (not current or version == offer.current):
                caption = t("Обновить", "Update") if current else t("Установить", "Install")
                action = ttk.Button(last, text=caption, command=lambda o=offer: self.download(o))
            elif key == _QT and current and not self.manager.center.allowed(key, "ui.shell"):
                action = ttk.Button(last, text=t("Включить", "Enable"),
                                    command=lambda: self.permissions(_QT, activating=True))
            if action is not None:
                action.pack(expand=True)
            self.package_menu(last, key)
            self.rows[key] = toggle, rights, action

    def package_menu(self, parent, key):
        state = plugin_ui.package_actions(self.manager, key)
        if not state:
            return
        control = ttk.Menubutton(parent, text=self.text("Пакет…", "Package…"))
        menu = tk.Menu(control, tearoff=False)
        for code, label in plugin_ui.ACTIONS.items():
            if code == "reset" and not state.get(code):
                continue
            menu.add_command(label=self.text(*label), state="normal" if state.get(code) else "disabled",
                             command=lambda op=code: self.package_action(op, key))
        control.configure(menu=menu)
        control.pack(pady=(3, 0))

    def package_action(self, action, key):
        if self.busy:
            return
        t = self.text
        try:
            if action == "diagnostics":
                message = plugin_ui.diagnostics(self.manager, key)
                messagebox.showinfo(key, message or t("Зарегистрированных ошибок нет.", "No errors recorded."), parent=self)
                return
            if action == "export":
                from .file_io import write_file
                name, data = plugin_ui.export_package(self.manager, key)
                path = filedialog.asksaveasfilename(parent=self, initialfile=name, defaultextension=Path(name).suffix)
                if path:
                    write_file(path, data)
                    self.status.set(t("Сохранено", "Saved") + " · " + path)
                return
            prompts = {
                "remove": t(*plugin_ui.removal_prompt(key)),
                "reset": t("Вернуть исходную версию интерфейса Qt?", "Restore the original Qt desktop?"),
                "rollback": t("Вернуться к предыдущей версии?", "Roll back to the previous version?"),
            }
            if action in prompts and messagebox.askyesno(key, prompts[action], parent=self):
                def finish(_):
                    if action == "remove" and shell_plugins.preference() == key:
                        shell_plugins.select("tk")
                    self.refresh()
                    details = self.manager.host.details.get(key, {})
                    restart = key == _QT or "shell" in details or "layout" in details or action == "remove"
                    self.status.set(t("Изменения применены. Перезапустите Ablate.", "Changes saved. Restart Ablate.")
                                    if restart else t("Версия плагина восстановлена.", "Plugin version restored."))
                self.worker(lambda: extensions.controller().change(key, action), finish,
                            t("Изменение пакета…", "Changing package…"))
        except (ValueError, KeyError, OSError) as exc:
            self.status.set(str(exc))

    def restore_bundle(self, key):
        if not self.busy:
            def finish(_):
                self.refresh()
                self.status.set(self.text("Комплектный плагин восстановлен.", "Included plugin restored."))
            self.worker(lambda: extensions.controller().change(key, "restore_bundled"), finish,
                        self.text("Восстановление…", "Restoring…"))

    def edit_repositories(self):
        if self.busy or self.review is not None:
            return
        t = self.text
        dialog = tk.Toplevel(self)
        dialog.title(t("Репозитории плагинов", "Plugin repositories"))
        dialog.transient(self)
        ttk.Label(dialog, text=t("Официальный каталог подключён всегда.", "The official catalog is always connected.")
                  + "  ABKuznetsov/Ablate\n" +
                  t("До восьми ссылок, по одной на строку. Чтобы отключить источник, удалите строку.",
                    "Enter up to eight URLs, one per line. Delete a line to disconnect a repository.") +
                  "\nhttps://github.com/owner/repo", padding=12, wraplength=510).pack(anchor="w")
        editor = tk.Text(dialog, width=65, height=9, wrap="none")
        editor.pack(fill="both", expand=True, padx=12)
        try:
            editor.insert("1.0", repos.source_text())
        except (OSError, ValueError) as exc:
            self.status.set(str(exc))
        def save():
            try:
                repos.save_sources(editor.get("1.0", "end-1c"))
            except (OSError, ValueError) as exc:
                messagebox.showerror(dialog.title(), str(exc), parent=dialog)
                return
            dialog.destroy()
            self.generation += 1
            self.offers.clear()
            self.refresh()
            self.check_button.configure(state="normal")
            self.check()
        ttk.Button(dialog, text=t("Сохранить", "Save"), command=save).pack(side="right", padx=12, pady=12)
        ttk.Button(dialog, text=t("Отмена", "Cancel"), command=dialog.destroy).pack(side="right")
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        dialog.grab_set()
        editor.focus_set()

    def worker(self, fn, finished, text, *, checking=False):
        if self.busy:
            return
        generation = self.generation
        self.busy = not checking
        self.status.set(text)
        self.check_button.configure(state="disabled")
        if not checking:
            self.add.configure(state="disabled")
            self.repositories.configure(state="disabled")
            self.dismiss.configure(state="disabled")
            self.progress.pack(side="right", padx=8)
            self.progress.start(12)
        queue = SimpleQueue()
        def job():
            try:
                queue.put((True, fn()))
            except Exception as exc:
                queue.put((False, str(exc)))
        def poll():
            if checking and self.generation != generation:
                return
            try:
                ok, value = queue.get_nowait()
            except Empty:
                self.after(80, poll)
                return
            if checking and (self.busy or self.review is not None):
                queue.put((ok, value))
                self.after(200, poll)
                return
            self.busy = False
            self.progress.stop()
            self.progress.pack_forget()
            for control in (self.add, self.repositories, self.dismiss, self.check_button):
                control.configure(state="normal")
            if not ok:
                self.status.set(value)
                if not checking:
                    self.refresh()
                return
            try:
                finished(value)
            except (OSError, ValueError, KeyError) as exc:
                self.status.set(str(exc))
        Thread(target=job, daemon=checking, name="AblatePluginOperation").start()
        self.after(60, poll)

    def display_offers(self, offers):
        self.offers = {o.asset.id: o for o in plugin_catalogue.pending(offers)}
        self.refresh()

    def check(self):
        if self.busy or self.check_button.instate(["disabled"]):
            return
        def display(found):
            self.display_offers(found.offers)
            if found.errors:
                self.status.set(" · ".join(found.errors))
            else:
                self.status.set(self.text("Доступно пакетов", "Packages available") + f" · {len(self.offers)}"
                                if self.offers else self.text("Новых версий нет.", "No updates available."))
        self.worker(plugin_catalogue.scan, display, self.text("Проверка…", "Checking…"), checking=True)

    def toggle(self, key, variable):
        requested = variable.get()
        variable.set(not requested)
        if self.busy:
            return
        policy = self.manager.center.policy(key)
        if requested and not policy["grants"]:
            return self.permissions(key, activating=True)
        self.apply(key, requested, policy["grants"])

    def apply(self, key, active, grants):
        t = self.text
        def save(_=None):
            try:
                self.manager.host.verify(key)
                settings = self.manager.center.policy(key)["settings"]
                self.manager.configure(key, active, grants, settings)
                if not active and shell_plugins.preference() == key:
                    shell_plugins.select("tk")
                self.status.set(t("Изменения применены.", "Changes saved."))
                if "layout" in self.manager.host.details.get(key, {}):
                    self.status.set(t("Перезапустите Ablate для смены макета.", "Restart Ablate to apply the layout."))
                if active and "ui.shell" in grants:
                    self.status.set(t("Выберите оболочку в настройках и перезапустите Ablate.",
                                      "Choose the shell in Settings and restart Ablate."))
            except (ValueError, KeyError, OSError) as exc:
                self.status.set(str(exc))
            self.refresh()

        if key == _QT and active and "ui.shell" in grants:
            def activate(ready):
                if ready:
                    save()
                elif messagebox.askyesno("Ablate · Qt", t(
                        "Для этой оболочки нужны библиотеки Qt. Скачать их с PyPI и установить в Sci?",
                        "Qt libraries are required. Download them from PyPI and install in Sci?"),
                        default="no", parent=self):
                    self.worker(_setup_qt, save, t("Установка Qt в Sci…", "Installing Qt in Sci…"))
                else:
                    self.status.set(t("Установка отменена.", "Installation cancelled."))
                    self.refresh()
            self.worker(lambda: hasattr(sci, "qt_ready") and sci.qt_ready(), activate,
                        t("Проверка Qt в Sci…", "Checking Qt in Sci…"))
        else:
            save()

    def permissions(self, key, activating=False, first=False):
        if self.busy:
            return
        if self.review is not None:
            self.review.lift()
            return
        t = self.text
        policy = self.manager.center.policy(key)
        features = self.manager.center.inventory()[key]["features"]
        dialog = self.review = tk.Toplevel(self)
        dialog.transient(self)
        dialog.title(t("Разрешения", "Permissions"))
        dialog.resizable(True, False)
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        title = self.manager.host.details[key]["title"]
        ttk.Label(body, text=title, style="Head.TLabel", wraplength=470).pack(anchor="w")
        if first:
            ttk.Label(body, text=t("Плагин установлен. Выберите разрешения или оставьте его выключенным.",
                                   "Plugin installed. Choose permissions or leave it disabled."), wraplength=480).pack(pady=6)
        marks, sections = {}, {}
        from .language import _strings
        strings = _strings() if self.lang != "ru" else {}
        for feature in features:
            desc = self.manager.schema["features"][feature]
            group = desc["group"]
            if group not in sections:
                box = sections[group] = ttk.LabelFrame(body, text=strings.get(group, group), padding=9)
                box.pack(fill="x", pady=6)
            var = marks[feature] = tk.BooleanVar(dialog, feature in policy["grants"])
            caption = desc["label"]
            ttk.Checkbutton(sections[group], text=strings.get(caption, caption), variable=var).pack(anchor="w", pady=3)
        dialog.grants = marks
        def cancel():
            dialog.destroy()
            self.review = None
        def accept():
            rights = [f for f, var in marks.items() if var.get()]
            cancel()
            self.apply(key, bool(rights) and (activating or first or policy["active"]), rights)
        footer = ttk.Frame(body)
        footer.pack(fill="x", pady=(8, 0))
        caption = t("Разрешить и включить", "Allow and enable") if first or activating else t("Сохранить", "Save")
        dialog.save = ttk.Button(footer, text=caption, command=accept)
        dialog.save.pack(side="right")
        dialog.cancel = ttk.Button(footer, text=t("Не разрешать", "Don't allow") if first or activating
                                   else t("Отмена", "Cancel"), command=cancel)
        dialog.cancel.pack(side="right", padx=8)
        if first or activating:
            def update(*_):
                dialog.save.configure(state="normal" if any(v.get() for v in marks.values()) else "disabled")
            for var in marks.values():
                var.trace_add("write", update)
            update()
        dialog.protocol("WM_DELETE_WINDOW", cancel)
        dialog.bind("<Escape>", lambda _: cancel())
        dialog.grab_set()

    def installed(self, key, previous):
        self.offers.pop(key, None)
        self.refresh()
        if previous is None:
            self.status.set(self.text("Плагин установлен.", "Plugin installed."))
            self.permissions(key, first=True)
        elif "layout" in self.manager.host.details.get(key, {}):
            self.status.set(self.text("Перезапустите Ablate для смены макета.", "Restart Ablate to apply the layout."))
        elif key == _QT:
            self.status.set(self.text("Перезапустите Ablate для смены версии интерфейса Qt.",
                                      "Restart Ablate to switch to the selected Qt desktop."))
        else:
            added = set(self.manager.center.inventory()[key]["features"]) - set(previous["features"])
            self.status.set(self.text("Новые права выключены. Проверьте разрешения.", "New permissions are off. Review them.")
                            if added else self.text("Плагин обновлён.", "Plugin updated."))

    def trust(self, obj):
        return messagebox.askyesno(obj.manifest["title"],
            self.text("Сверьте отпечаток ключа с автором. Доверять этой подписи?",
                      "Verify the fingerprint with the author. Trust this signature?") +
            f"\n\n{obj.fingerprint}\n\n{obj.manifest['passport']['purpose'][:550]}\n{obj.url or ''}",
            parent=self, default="no")

    def local(self):
        if self.busy:
            return
        name = filedialog.askopenfilename(parent=self, filetypes=[("Ablate", "*.whl *.sciplugin")])
        if not name:
            return
        path = Path(name)
        try:
            if path.suffix.lower() == ".sciplugin":
                blob = sci_package.read(path)
                obj = sci_package.parse(blob)
                key = obj.manifest["id"]
                if not extensions.is_trusted_update(self.manager, obj) and not self.trust(obj):
                    return
                def install():
                    extensions.install_scientific(extensions.controller(), blob, obj.fingerprint)
            else:
                key = components.plugin_key(path)[7:]
                if path.stat().st_size > components.MAX_BYTES:
                    raise ValueError("Размер пакета превышает 8 МиБ.")
                digest = sha256(path.read_bytes()).hexdigest()
                components.inspect("plugin:" + key, path, digest)
                def install():
                    extensions.controller().change(key, "install", path, digest)
            previous = self.manager.center.inventory().get(key)
            self.worker(install, lambda _: self.installed(key, previous), self.text("Установка…", "Installing…"))
        except (OSError, ValueError, KeyError) as exc:
            self.status.set(str(exc))

    def download(self, offer):
        if self.busy:
            return
        key = offer.asset.id
        previous = self.manager.center.inventory().get(key)
        def done(pair):
            state, data = pair
            if state == "installed":
                self.installed(key, previous)
            elif state == "trust":
                obj, blob = data
                if self.trust(obj):
                    self.worker(lambda: plugin_install._install(offer, blob=blob, signer=obj.fingerprint),
                                done, self.text("Установка…", "Installing…"))
                else:
                    self.status.set(self.text("Пропущено", "Skipped"))
            else:
                self.status.set(str(data))
        cache = sci_root() / "updates" / "ablate"
        self.worker(lambda: plugin_install._fetch(offer, cache),
                    done, self.text("Загрузка…", "Downloading…"))
