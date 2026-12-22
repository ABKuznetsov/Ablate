"""First launch and new bundled plugins, independent of the selected desktop."""
import json
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import sys
from tempfile import NamedTemporaryFile
from threading import Thread

from . import components, extensions, plugin_repositories, plugin_storage, qt_plugin, shell_plugins


_ENGLISH = {"lang-ru": "Russian interface", "workflow-guide": "Workflow guide",
            "periodic-table": "Periodic table with isotopes", "isotope-overlap": "Isotope overlaps"}


def bundled():
    """Only packages shipped with the application, never user-installed recipes."""
    ids = {key[7:] for key in components.plugins()} if components.INSTALLED else set()
    ids.difference_update(plugin_repositories.RETIRED)
    ids.discard(qt_plugin.ID)
    if qt_plugin.bundled_pin():
        ids.add(qt_plugin.ID)
    return {name for name in ids | plugin_storage.scientific_store().bundled_ids()
            if not plugin_storage.removed_bundle(name)}


def _seen():
    """Only an explicit wizard decision counts. Older profiles already have preferences."""
    folder = shell_plugins._profile()
    try:
        ids = json.loads((folder / "desktop-configured").read_bytes())
        if isinstance(ids, list) and all(isinstance(k, str) for k in ids):
            return set(ids)
    except (OSError, ValueError):
        pass
    return None


def _remember(ids):
    folder = shell_plugins._profile()
    folder.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=folder, delete=False) as file:
        tmp = Path(file.name)
        try:
            file.write(json.dumps(sorted(ids)).encode())
            file.close()
            os.replace(tmp, folder / "desktop-configured")
        finally:
            file.close()
            tmp.unlink(missing_ok=True)


def choices(manager, ids):
    inventory = manager.center.inventory()
    return {k: manager.center.policy(k)["active"] for k in sorted(ids)
            if k in inventory and "shell" not in manager.host.details[k] and not manager.center.issues(k)
            and set(inventory[k]["features"]) <= manager.schema["features"].keys()}


def apply(manager, desktop, selected, seen=None):
    ids = bundled()
    start = None
    if desktop not in (None, "tk"):
        if desktop not in ids:
            raise ValueError("Пакет интерфейса отсутствует в поставке.")
        start = shell_plugins.enable(manager, desktop)
    current = choices(manager, ids)
    inventory = manager.center.inventory()
    for name, enabled in selected.items():
        if name not in current or current[name] == enabled:
            continue
        manager.host.verify(name)
        manager.configure(name, enabled, list(inventory[name]["features"]) if enabled else [],
                          manager.center.policy(name)["settings"])
    if desktop is not None:
        shell_plugins.select(desktop)
    _remember(ids if seen is None else seen)
    return start


def choose(manager, previous, offered):
    import tkinter as tk
    from tkinter import messagebox, ttk
    import ctypes
    first = previous is None
    ru = sys.platform == "win32" and (ctypes.windll.kernel32.GetUserDefaultUILanguage() & 1023) == 25

    def tr(a, b):
        return a if ru else b

    root = tk.Tk()
    root.withdraw()
    root.title("Ablate · LA-ICP-MS")
    try:
        root.iconbitmap(str(components.ROOT / "icon.ico"))
    except tk.TclError:
        pass
    panel = ttk.Frame(root, padding=(22, 14))
    panel.pack(fill="both", expand=True)

    def label(t, **kw):
        ttk.Label(panel, text=t, **kw).pack(anchor="w", pady=4)

    title = tr("Настройка Ablate", "Set up Ablate") if first else tr("Новые компоненты", "New components")
    label(title, font=("Segoe UI", 16, "bold"))
    inventory = manager.center.inventory()
    adapters = shell_plugins.candidates(manager, offered)
    controls = []
    new = set() if first else offered - previous
    options = choices(manager, offered)
    current = shell_plugins.selected()
    # Selecting the suggested desktop still goes through enable() on confirmation.
    # Tk stays available for Skip, offline use and failed Qt preparation.
    initial = current
    if (first and current == "tk" and "shell-qt" in adapters
            and not (shell_plugins._profile() / "shell.json").exists()):
        initial = "shell-qt"
    label(tr("Интерфейс", "Interface"), font=("Segoe UI", 10, "bold"))
    desktops = ["tk", *adapters]
    labels = ["Ablate · Tk"]
    for key, recipe in adapters.items():
        badge = tr("  ·  Новый", "  ·  New") if key in new else ""
        title = recipe["title"]
        if sum(r["title"] == title for r in adapters.values()) > 1:
            title += f"  ·  {key}"
        labels.append(title + badge)
    if current not in desktops:
        # Keep an enabled third-party shell without offering it as part of the bundle.
        desktops.append(current)
        labels.append(manager.host.details[current]["title"])
    desktop = ttk.Combobox(panel, values=labels, state="readonly", height=8)
    desktop.pack(fill="x", pady=3)
    desktop.current(desktops.index(initial))
    controls.append(desktop)
    info = ttk.Label(panel, wraplength=500, foreground="#515461")
    info.pack(anchor="w", pady=4)

    def update_hint(*_):
        key = desktops[desktop.current()]
        if key == "tk":
            text = tr("Лёгкий интерфейс без сети. Часть инструментов недоступна.",
                      "Lightweight and offline, with a limited set of tools.")
        elif key == current:
            text = tr("Текущий интерфейс. Настройки сохранятся.",
                      "Current interface. Your settings will be preserved.")
        else:
            recipe = adapters[key]
            adapter = shell_plugins.ADAPTERS[recipe["shell"]["backend"]]
            text = tr(*adapter.hint) if adapter.hint else recipe["description"]
            text += tr(" При выборе плагин получит управление интерфейсом.",
                       " Selecting this plugin allows it to run the interface.")
        info.configure(text=text)

    desktop.bind("<<ComboboxSelected>>", update_hint)
    update_hint()
    if new.intersection(adapters):
        label(tr("Новые интерфейсы", "New interfaces") + " · " +
              ", ".join(adapters[k]["title"] for k in sorted(new.intersection(adapters))), wraplength=500)
    if options:
        label(tr("Плагины", "Plugins"), font=("Segoe UI", 10, "bold"))
    checks, rows = {}, {}
    query = tk.StringVar(root)
    if len(options) > 5:
        search = ttk.Frame(panel)
        search.pack(fill="x", pady=4)
        ttk.Label(search, text=tr("Поиск", "Search")).pack(side="left", padx=(0, 8))
        ttk.Entry(search, textvariable=query).pack(side="left", fill="x", expand=True)
    area = ttk.Frame(panel)
    if options:
        area.pack(fill="both", expand=True)
    canvas = tk.Canvas(area, width=500, height=min(185, 55 * len(options) + 12), highlightthickness=0,
                       background=ttk.Style(root).lookup("TFrame", "background") or "#f0f0f0")
    scroll = ttk.Scrollbar(area, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    canvas.pack(side="left", fill="both", expand=True)
    inside = ttk.Frame(canvas)
    window = canvas.create_window((0, 0), window=inside, anchor="nw")
    canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window, width=e.width))
    inside.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))

    def wheel(event):
        if canvas.yview() != (0., 1.):
            canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    root.bind("<MouseWheel>", wheel)
    for key in sorted(options, key=lambda k: (k not in new, k)):
        active = options[key]
        checks[key] = tk.BooleanVar(root, active)
        frame = ttk.Frame(inside, padding=(0, 3))
        name = manager.host.details[key]["title"]
        features = inventory[key]["features"]
        grants = ", ".join(manager.schema["features"][k]["label"] if ru else k for k in features)
        title = tr(name, _ENGLISH.get(key, name))
        if key in new:
            title += tr("  ·  Новый", "  ·  New")
        control = ttk.Checkbutton(frame, text=title, variable=checks[key])
        control.pack(anchor="w")
        controls.append(control)
        detail = ttk.Label(frame, text=grants, foreground="#515461", wraplength=460)
        detail.pack(anchor="w", padx=(22, 0))
        frame.bind("<Configure>", lambda e, lab=detail: lab.configure(wraplength=max(180, e.width - 30)))
        rows[key] = (frame, f"{key} {name} {title} {grants}".casefold())

    def filter_rows(*_):
        search = query.get().strip().casefold()
        for frame, text in rows.values():
            frame.pack_forget()
            if search in text:
                frame.pack(fill="x")
        canvas.yview_moveto(0)

    query.trace_add("write", filter_rows)
    filter_rows()
    ttk.Separator(panel).pack(fill="x", pady=8)
    label(tr("Сменить интерфейс можно в настройках. Управление плагинами и разрешениями доступно в центре плагинов.",
             "Switch interfaces in Settings. Manage plugins and permissions in Plugin Center."), wraplength=500)
    done = SimpleQueue()
    result = []
    status = tk.StringVar(root)
    bar = ttk.Frame(panel)
    bar.pack(fill="x", pady=(8, 0))
    ttk.Label(bar, textvariable=status).pack(side="left")
    seen = (previous or set()) | offered

    def skip():
        try:
            _remember(seen)
        except OSError as exc:
            messagebox.showerror("Ablate", str(exc), parent=root)
            return
        result.append(None)
        root.destroy()

    def poll():
        try:
            folder, error = done.get_nowait()
        except Empty:
            root.after(100, poll)
            return
        if error is not None:
            status.set("")
            for widget in controls:
                widget.state(["!disabled"])
            root.protocol("WM_DELETE_WINDOW", skip)
            msg = str(error)
            if desktops[desktop.current()] not in (current, "tk"):
                desktop.current(desktops.index(current))
                update_hint()
                msg = tr("Можно продолжить с текущим интерфейсом.",
                         "You can continue with the current interface.") + "\n" + msg
            messagebox.showerror("Ablate", msg, parent=root)
            return
        result.append(folder)
        root.destroy()

    def accept():
        key = desktops[desktop.current()]
        if key == current == shell_plugins.preference():
            key = None
        values = {name: v.get() for name, v in checks.items()}
        for widget in controls:
            widget.state(["disabled"])
        status.set(tr("Подготовка…", "Preparing…"))
        root.protocol("WM_DELETE_WINDOW", lambda: None)

        def work():
            try:
                done.put((apply(manager, key, values, seen), None))
            except Exception as exc:
                done.put((None, exc))

        Thread(target=work, daemon=True).start()
        root.after(100, poll)

    text = tr("Запустить Ablate", "Start Ablate") if first else tr("Применить", "Apply")
    controls.append(ttk.Button(bar, text=text, command=accept))
    controls[-1].pack(side="right")
    controls.append(ttk.Button(bar, text=tr("Пропустить", "Skip"), command=skip))
    controls[-1].pack(side="right", padx=8)
    root.protocol("WM_DELETE_WINDOW", skip)
    root.update_idletasks()
    root.minsize(min(root.winfo_reqwidth(), root.winfo_screenwidth()), min(370, root.winfo_screenheight()))
    root.geometry(f"+{max(0,(root.winfo_screenwidth()-root.winfo_reqwidth())//2)}"
                  f"+{max(0,(root.winfo_screenheight()-root.winfo_reqheight())//2)}")
    root.deiconify()
    root.mainloop()
    return result


def setup(args):
    previous = _seen()
    ids = bundled()
    if previous is not None and ids <= previous:
        return None
    manager = extensions.controller()
    offered = set(choices(manager, ids))
    offered.update(shell_plugins.candidates(manager, ids))
    if previous is not None and offered <= previous:
        return None
    result = choose(manager, previous, offered)
    if not result:
        return 0
    if result[0] and Path(sys.prefix).resolve() != result[0]:
        from launcher import sci
        return sci.launch(result[0], args)
    return None
