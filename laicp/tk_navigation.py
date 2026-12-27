"""Tk controls for the shared series review model."""
import tkinter as tk
from tkinter import ttk, simpledialog

from . import groups, review, ui_review, ui_preferences
from .guide_decisions import Decisions, auto_issue
from .language import tr


def bind(d, a):
    """Reuse review decisions for all views of a recording, including the guide."""
    if d.review_raw is not a.raw:
        d.review_raw = a.raw
        d.review = review.Review()
        d.marks, d.tips = {}, {}
        d.decisions = Decisions()
        if a.items:
            digest = a.layers._raw_id
            d.marks = ui_preferences.marks(digest)
            d.decisions = Decisions(ui_preferences.read("guide/v1/" + digest))
        d.inspection = None
        d.inspection_options = None
    d.contract.bind(d.session, d.index, d.review, d.lang)
    d.rows = d.contract.dispatch("results") if d.contract.enabled("results") else {}
    if a.items:
        ui_review.update(d.review, d.decisions, a, d.index, d.rows)


def reset(d):
    d.filter_type.current(0)
    d.favorites.set(False)
    d.filter.set("")


def save_decisions(d):
    d.review.accepted_auto = d.decisions.accepted_auto
    try:
        ui_preferences.write("guide/v1/" + d.session.analysis.layers._raw_id, d.decisions.data)
    except OSError as exc:
        d.error(exc)
    d.last_nav = None
    d.refresh()


def check_bindings(d):
    from .tk_results import table
    a, t = d.session.analysis, d.text
    ids = review.automatic(a)
    if not ids:
        return d.actions["bind_standards"]()
    rows = [[t("Измерение", "Measurement"), t("Автопривязка", "Auto-assignment"), t("Решение", "Decision")]]
    for i in ids:
        state = t("Принято", "Accepted") if i in d.decisions.accepted_auto else t("Проверить", "Review")
        rows.append([a.items[i]["name"], tr(ui_review.binding_text(a, i, d.unit.get())).replace("\n", "   "), state])
    win = table(d, t("Привязка эталонов", "Standard bindings"), rows,
                t("Выберите измерения. Подтверждение сохраняет автоматическую привязку.",
                  "Select measurements. Confirmation keeps automatic assignment."), export=False)

    def commit(state):
        if a is not d.session.analysis:
            win.destroy()
            return
        selected = [ids[int(k)] for k in win.tree.selection()]
        if not selected:
            return
        d.decisions.mark([auto_issue(i) for i in selected], state)
        save_decisions(d)
        win.destroy()

    for title, state in ((t("Принять", "Accept"), "accepted"), (t("Вернуть", "Reopen"), "open")):
        ttk.Button(win.tools, text=title, command=lambda s=state: commit(s)).pack(side="left", padx=2)
    ttk.Button(win.tools, text=t("Привязка…", "Bindings…"), command=d.actions["bind_standards"]).pack(side="left")
    return win


def review_next(d):
    from .tk_layout import samples
    step = ui_review.summary(d.review)
    if step.action in ("unmarked", "unchecked"):
        reset(d)
        d.filter_type.current(list(d.navigation["filters"]).index(step.action))
        samples(d, True)
        if d.visible_ids:
            focus(d, d.visible_ids[0])
    elif step.action == "bindings":
        return check_bindings(d)
    elif step.action:
        return d.actions[step.action]()


def focus(d, index):
    from .tk_processing import select_measurement
    d.mode.set("signal")
    d.inspector.book.select(d.inspector.page_ids.index("intervals"))
    select_measurement(d, index)


def mark_menu(d, menu, ids):
    from .tk_layout import samples
    t, a = d.text, d.session.analysis
    records = [d.marks.get(str(a.items[i]["trace"]), {}) for i in ids]
    favorite = all(m.get("favorite") for m in records)

    def apply(field, value):
        try:
            ui_preferences.mark(a, d.marks, ids, field, value)
            samples(d, True)
        except OSError as exc:
            d.error(exc)

    def edit(field):
        tags = field == "tags"
        values = [m.get(field, "") for m in records]
        first = values[0] if all(v == values[0] for v in values) else ""
        value = simpledialog.askstring("Ablate", t("Метки через запятую", "Comma-separated tags")
                                       if tags else t("Название образца", "Sample name"), parent=d.root,
                                       initialvalue=", ".join(first) if tags else first)
        if value is not None:
            apply(field, sorted({s.strip() for s in value.split(",") if s.strip()}, key=str.casefold)
                  if tags else value.strip())

    menu.add_separator()
    menu.add_command(label=t("Убрать из избранного", "Remove from favorites") if favorite
                     else t("В избранное", "Add to favorites"), command=lambda: apply("favorite", not favorite))
    menu.add_command(label=t("Метки измерений…", "Measurement tags…"), command=lambda: edit("tags"))
    menu.add_command(label=t("Название образца…", "Sample name…"), command=lambda: edit("sample"))


def draw_tree(d, spark, force=False):
    a, tree = d.session.analysis, d.samples
    query = d.filter.get().strip().casefold()
    code = list(d.navigation["filters"])[max(0, d.filter_type.current())]
    group = list(d.navigation["groups"])[d.grouping.current()]
    step = ui_review.summary(d.review)
    key = a, query, code, group, d.favorites.get(), step.states, d.unit.get()
    if not force and key == d.last_nav:
        return
    d.last_nav = key
    d.project_label.configure(text=a.settings["name"] if a.items else tr("Новый проект"))
    d.project_edit.configure(state="normal" if a.items else "disabled")
    if d.raw is not d.session.plots:
        d.sparks.clear()
        d.raw = d.session.plots
    flagged = set()
    if code == "warnings" and a.items:
        if d.inspection is None or d.inspection[:2] != (a, step.states):
            d.inspection = (a, step.states, ui_review.inspection_indices(a, step.states, d.inspection_options))
        flagged = d.inspection[2]
    rows = groups.group_rows(a, group, d.marks, step.states)
    descriptions = {}
    unit = d.unit.get()

    def describe(i):
        if i not in descriptions:
            marks = d.marks.get(str(a.items[i]["trace"]), {})
            descriptions[i] = ui_review.describe(d.review, i, marks, unit)
        return descriptions[i]

    shown, counts = ui_review.visible_rows(a, rows, d.marks, step.states, flagged, query,
                                           d.favorites.get(), code, lambda i: describe(i)[1])
    if code != "all" and counts["all"] and not counts[code] and getattr(d, "applied_filter", None) == code:
        d.filter_type.current(0)
        return draw_tree(d, spark, True)

    selected = tree.selection()
    previous = getattr(tree, "_rows", {})
    current = tree._rows = {}
    d.visible_ids, d.tips = [], {}

    def put(key, parent, text, tag, image=None):
        current[key] = (text, tag, image)
        if previous.get(key) == current[key]:
            return
        options = dict(text=text, tags=(tag,))
        if image is not None:
            options["image"] = image
        if key in previous:
            tree.item(key, **options)
        else:
            tree.insert(parent, "end", iid=key, open=not parent, **options)

    sections = []
    for (kind, title, _), visible in zip(rows, shown):
        if not visible:
            continue
        group_id = "group/" + kind
        sections.append(group_id)
        put(group_id, "", f"{tr(title)}   {len(visible)}", "section")
        if query or code != "all" or d.favorites.get():
            tree.item(group_id, open=True)
        for i in visible:
            d.visible_ids.append(i)
            d.tips[str(i)] = describe(i)[0].replace("\n", "   ·   ")
            trace = a.items[i]["trace"]
            if trace not in d.sparks:
                d.sparks[trace] = spark(d, trace)
            state = step.states[i]
            name = ui_review.title(a, i, d.marks.get(str(trace), {}))
            badge = d.navigation["badges"][state]
            put(str(i), group_id, f" {badge}  {name}", state, d.sparks[trace])
        children = tuple(map(str, visible))
        if tree.get_children(group_id) != children:
            tree.set_children(group_id, *children)
    if stale := previous.keys() - current.keys():
        tree.delete(*stale)
    if tree.get_children() != tuple(sections):
        tree.set_children("", *sections)
    d.applied_filter = code if counts[code] else None
    labels = [tr(v) + (f"  ({counts[k]})" if k != "warnings" and k != "all" else "")
              for k, v in d.navigation["filters"].items()]
    d.filter_type.configure(values=labels)
    d.filter_type.current(list(d.navigation["filters"]).index(code))
    current = str(d.index)
    if tree.exists(current):
        keep = [k for k in selected if tree.exists(k)] if current in selected else []
        tree.selection_set(keep or [current])
        tree.focus(current)
        tree.see(current)
    d.summary = "    ·    ".join(filter(None, (step.progress, step.hint)))
    d.hint.configure(text=d.summary)
    d.next_action.configure(text="›  " + step.caption, state="normal" if step.count else "disabled")
    total = len(a.items)
    n = len(d.visible_ids)
    fraction = str(n) if n == total else f"{n} / {total}"
    channels = len(a.trace(d.index)["channels"]) if total else 0
    d.count.configure(text=f"{tr('Измерений')}  {fraction}   ·   {tr('каналов')}  {channels}")
    if hasattr(d, "gallery") and d.gallery.get():
        d.redraw()

