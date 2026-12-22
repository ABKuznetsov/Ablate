"""Edit, preview and restore processing rules using the same snapshots as other adapters."""
from copy import deepcopy
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import inspection_data, protocol as rules, reduction, units
from .notation import isotope
from .tk_results import table


def history(d):
    t, contract, unit = d.text, d.contract, d.unit.get()
    project = contract.snapshot().changes["project"]
    ids = []
    name = t("История обработки", "Processing history")
    def current():
        if contract.snapshot().changes["project"] != project:
            raise ValueError(t("Проект изменился.", "Project changed."))
        return contract.dispatch("processing_history")

    def compare(row):
        previous = ids[row]
        try:
            selected = current()["selected"]
            data = contract.dispatch("compare_processing_revisions", previous=previous, unit=unit)
            rows = [["№", "Измерение", "Канал", "До, " + units.title(unit),
                     "Сейчас, " + units.title(unit), "Δ", "Δ, %", "Проверка"], *data["rows"]]
            return table(d, f"{name}   {previous} → {selected}", rows)
        except ValueError as exc:
            return d.error(exc)

    def update():
        data = current()
        points, selected = data["points"], data["selected"]
        ids[:] = [row["number"] for row in points]
        win.load([["№", t("Название", "Name"), t("Состояние", "State")],
                  *[[row["number"], row["name"], t("Текущая", "Current") if row["number"] == selected else ""]
                    for row in points]], t("Двойной щелчок сравнит версию с текущей.",
                                                       "Double-click to compare with the current version."))
        win.tree.selection_set(str(ids.index(selected)))

    def change(save=False):
        try:
            selected = current()["selected"]
            if save:
                text = simpledialog.askstring(name, t("Имя версии", "Snapshot name"), parent=win)
                if text is None:
                    return
                current()
                contract.dispatch("name_revision", name=text)
            elif win.tree.selection():
                number = ids[int(win.tree.selection()[0])]
                if number == selected or not messagebox.askyesno(
                        name, t("Вернуть настройки версии ", "Restore settings from revision ") + str(number) + "?",
                        parent=win):
                    return
                current()
                contract.dispatch("restore_revision", number=number)
            d.rebuild()
            update()
        except ValueError as exc:
            d.error(exc)
    win = table(d, name, [], activate=compare)
    ttk.Button(win.tools, text=t("Запомнить…", "Snapshot…"), command=lambda: change(True)).pack(side="left")
    ttk.Button(win.tools, text=t("Восстановить", "Restore"), command=change).pack(side="left")
    update()
    return win


def protocol(d):
    from .extensions import controller
    from .tk_shell import _write
    s, t = d.session, d.text
    original = s.analysis
    win = tk.Toplevel(d.root)
    win.title(t("Методика обработки", "Processing protocol"))
    win.bind("<Escape>", lambda e: win.destroy())
    box = ttk.Frame(win, padding=14)
    box.pack(fill="both", expand=True)
    box.columnconfigure(1, weight=1)
    values = {}
    keep = t("Без изменений", "Keep current")
    choices = {
        "despike": (t("Выбросы", "Spikes"), {"keep": keep, "off": t("Выкл.", "Off"),
                    **{str(k): f"Hampel · {k}" for k in (3, 5, 7)}, "plugin": t("Плагин из файла", "Protocol plugin")}),
        "background": (t("Оценка фона", "Baseline"), {"keep": keep, "off": t("Выкл.", "Off"),
                       "mean": t("Среднее", "Mean"), "median": t("Медиана", "Median"),
                       "plugin": t("Плагин из файла", "Protocol plugin")}),
        "model": (t("Тренд фона", "Background trend"), dict(zip(rules.MODELS, [keep, t("Локальный", "Local"),
                   t("Линейный", "Linear"), t("По серии", "Series"), t("Устойчивый", "Robust"), "Poisson"]))),
        "reduction": (t("Нормализация", "Normalization"), {"keep": keep, **(reduction.MODES if d.lang == "ru"
                     else dict(zip(reduction.MODES, ("Ratio of means", "Mean of ratios", "Median of ratios"))))}),
    }
    for j, (key, label) in enumerate([("name", t("Название", "Name")), ("revision", t("Версия", "Revision")),
                                       *((k, v[0]) for k, v in choices.items())]):
        ttk.Label(box, text=label).grid(row=j, column=0, sticky="w", padx=5)
        values[key] = (ttk.Combobox(box, state="readonly", values=list(choices[key][1].values()), width=34)
                       if key in choices else ttk.Entry(box))
        values[key].grid(row=j, column=1, sticky="ew", pady=4)
    scope = tk.BooleanVar(win, True)
    ttk.Checkbutton(box, text=t("Вся серия", "Entire series"), variable=scope).grid(row=6, columnspan=2, sticky="w")
    ttk.Label(box, text=t("Дополнительные правила · JSON", "Additional rules · JSON")).grid(
        row=7, columnspan=2, sticky="w", pady=4)
    extra = tk.Text(box, width=54, height=7, wrap="word", undo=True)
    extra.grid(row=8, columnspan=2, sticky="nsew")
    box.rowconfigure(8, weight=1)
    bar = ttk.Frame(box)
    bar.grid(row=9, columnspan=2, sticky="ew", pady=(10, 0))

    def load(doc):
        import json
        doc = deepcopy(doc)
        for key, field in values.items():
            entry = doc.get(key, "keep" if key in choices else "1")
            if key not in choices:
                field.delete(0, "end")
                field.insert(0, entry)
                doc.pop(key, None)
                continue
            mode = entry["mode"] if isinstance(entry, dict) else entry
            if mode == "hampel":
                mode = str(entry["threshold"])
            field.current(list(choices[key][1]).index(mode))
            if mode != "plugin":
                doc.pop(key, None)
        extra.delete("1.0", "end")
        extra.insert("end", json.dumps(doc, ensure_ascii=False, indent=2))

    def document():
        import json
        doc = json.loads(extra.get("1.0", "end"))
        if not isinstance(doc, dict):
            raise ValueError(t("Нужен объект JSON.", "Expected a JSON object."))
        for key, field in values.items():
            if key not in choices:
                doc[key] = field.get().strip()
                continue
            mode = list(choices[key][1])[field.current()]
            if mode == "plugin":
                if not isinstance(doc.get(key), dict) or doc[key].get("mode") != "plugin":
                    raise ValueError(t("Загрузите протокол с данными плагина.", "Load a protocol with a plugin."))
            elif key in ("despike", "background"):
                doc[key] = dict(mode="hampel", threshold=int(mode)) if mode.isdigit() else dict(mode=mode)
            elif key == "reduction" and mode == "keep":
                doc.pop(key, None)
            else:
                doc[key] = mode
        return rules.loads(rules.dumps(doc))

    def action(op):
        try:
            if op == "open":
                path = filedialog.askopenfilename(parent=win, filetypes=[("JSON", "*.json")])
                if path:
                    with Path(path).open("rb") as f:
                        load(rules.loads(f.read(rules.LIMIT+1)))
                return
            doc = document()
            if op == "save":
                path = d.target(".json")
                if path:
                    _write(path, rules.dumps(doc))
                return
            if s is not d.session or s.analysis is not original:
                raise ValueError(t("Проект изменился. Откройте методику снова.", "Project changed. Reopen this dialog."))
            if any(doc["sensitivity"].values()) and not messagebox.askyesno(
                    "Ablate", t("Подтверждаете материал для коррекции чувствительности?",
                                "Confirm sensitivity reference material?") + "\n" +
                    "\n".join(doc["sensitivity"].values()), parent=win):
                return
            result = rules.preview(original, doc, None if scope.get() else [d.index], controller(), confirmed=True)
            data = [["№", "Измерение", "Канал", "Фон до", "Фон после", "Чистый до", "Чистый после",
                     "До, ppm", "После, ppm"]]
            for i, c, before, after in result.rows:
                data.append([i+1, original.items[i]["name"], isotope(c),
                             *(v.get(k) for k in ("bg", "net", "ppm") for v in (before, after))])
            view = table(d, doc["name"], units.headers_and_rows(data, d.unit.get()),
                         t("Предпросмотр. Проверьте изменения во всех связанных измерениях.",
                           "Preview. Review changes in all affected measurements."))
            def apply():
                try:
                    if d.session is not s:
                        raise ValueError(t("Проект изменился.", "Project changed."))
                    d.contract.apply_protocol(result, controller())
                    view.destroy()
                    win.destroy()
                    d.rebuild()
                except (ValueError, OSError) as exc:
                    d.error(exc)
            ttk.Button(view.tools, text=t("Применить", "Apply"), command=apply,
                       style="Open.TButton").pack(side="left")
            return view
        except (OSError, ValueError, RecursionError, TypeError, KeyError) as exc:
            return d.error(exc)

    for code, text in [("open", t("Открыть…", "Open…")), ("save", t("Сохранить…", "Save…")),
                       ("preview", t("Проверить изменения", "Preview changes"))]:
        ttk.Button(bar, text=text, command=lambda mode=code: action(mode)).pack(side="left", padx=3)
    load(original.settings.get("protocol", {}).get("template", rules.template()))
    win.preview = lambda: action("preview")
    return win
