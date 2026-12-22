"""Local layouts and view navigation. These never commit a scientific revision."""
import json

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QInputDialog, QMessageBox

from .dialogs import settings
from laicp.language import tr


def _select(box, value):
    if type(value) in (str, int):
        at = box.findData(value)
        if at >= 0:
            box.setCurrentIndex(at)


def _resize(splitter, values):
    if (type(values) is list and len(values) == splitter.count()
            and all(type(n) is int and 0 < n < 100000 for n in values)):
        splitter.setSizes(values)


def snapshot(w):
    return dict(tab=w.tabs.currentIndex(), inspector=w.inspector.currentIndex(),
                sidebar=not w.left.isHidden(), nav_index=w.nav_index, regions=w.regions_b.isChecked(),
                sizes=w.main_split.sizes() if not w.left.isHidden() else w.main_split.last_sizes,
                rows=w.center.sizes() if w.regions_b.isChecked() else w.center.last_sizes,
                channels=[key for key in w.colors if key not in w.hidden], active=w.channel,
                options={key: getattr(w, key).currentData() for key in
                         ("mode", "axis", "heat_scale", "grouping", "trend_role", "trend_kind", "trend_metric")},
                flags={key: getattr(w, key).isChecked() for key in
                       ("log", "trends_action", "heatmap", "separate", "all_backgrounds")},
                charts=w.plots.state())


def restore(w, state):
    if not isinstance(state, dict) or not w.a.items:
        return
    opts, flags = state.get("options"), state.get("flags")
    if type(opts) is not dict or type(flags) is not dict:
        return
    w.refreshing = True
    try:
        for name in ("tabs", "inspector"):
            box = getattr(w, name)
            pos = state.get("tab" if name == "tabs" else name)
            if type(pos) is int and 0 <= pos < box.count():
                box.setCurrentIndex(pos)
        for key in ("mode", "axis", "heat_scale", "grouping", "trend_role", "trend_kind", "trend_metric"):
            box = getattr(w, key)
            with QSignalBlocker(box):
                _select(box, opts.get(key))
        w._tree_groups = None
        w._tree_analysis = None
        for key in ("log", "trends_action", "heatmap", "separate", "all_backgrounds"):
            if type(flags.get(key)) is bool:
                getattr(w, key).setChecked(flags[key])
        channels = state.get("channels")
        if type(channels) is list:
            visible = {key for key in channels if isinstance(key, str)} & w.colors.keys()
            if visible & w.trace["channels"].keys():
                w.hidden = set(w.colors) - visible
            if type(state.get("active")) is str and state["active"] in w.trace["channels"]:
                w.channel = state["active"]
        w._solo = None
        w.plots.restore(state.get("charts"))
        w.regions_b.setChecked(state.get("regions") is True)
        w.sidebar_action.setChecked(state.get("sidebar") is not False)
        w.toggle_sidebar()
        if not w.left.isHidden():
            sizes = state.get("sizes")
            if isinstance(sizes, list) and state.get("nav_index", 0) != w.nav_index:
                sizes = sizes[::-1]
            _resize(w.main_split, sizes)
        if w.regions_b.isChecked():
            _resize(w.center, state.get("rows"))
        w.sync_sidebar()
    finally:
        w.refreshing = False
    w.refresh()


_STORE = "workspace/layouts/v1"


def layouts():
    try:
        data = json.loads(settings().value(_STORE, "{}"))
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if isinstance(v, dict)}
    except (ValueError, RecursionError, TypeError):
        pass
    return {}


def manage(owner, operation):
    saved = layouts()
    if not saved and operation != "save":
        owner.message("Сначала сохраните рабочее пространство.")
        return
    title = tr("Рабочие пространства")
    name, ok = QInputDialog.getItem(owner, title, tr("Название рабочего пространства"),
                                   sorted(saved), 0, operation == "save")
    name = name.strip()
    if not ok or not name or not owner.a.items:
        return
    if operation == "load":
        restore(owner, saved.get(name))
        return
    if name in saved:
        prompt = "Удалить рабочее пространство?" if operation == "delete" else "Заменить рабочее пространство?"
        if QMessageBox.question(owner, title, tr(prompt)) != QMessageBox.Yes:
            return
    if operation == "delete":
        saved.pop(name, None)
    else:
        saved[name] = snapshot(owner)
    settings().setValue(_STORE, json.dumps(saved, ensure_ascii=False))
    owner.message("Рабочие пространства сохранены")


class Navigation:
    """Visit previous measurements, chart tabs and result cells without using Undo."""
    def __init__(self, owner):
        self.w = owner
        self.back, self.forward = [], []
        self.current = self.raw = None
        self.moving = False

    def position(self, cell=None):
        w = self.w
        return (w.index, w.item["trace"], w.channel, w.tabs.currentIndex(), w.mode.currentData(),
                w.plots.gallery_active, cell)

    def sync(self):
        w = self.w
        if not self.moving:
            if self.raw is not w.a.raw:
                self.back.clear()
                self.forward.clear()
                self.current = None
                self.raw = w.a.raw
            if w.a.items:
                new = self.position()
                if self.current and (self.current[:2] != new[:2] or self.current[3:6] != new[3:6]):
                    self.back.append(self.current)
                    self.back = self.back[-100:]
                    self.forward.clear()
                self.current = new
        w.prev_view.setEnabled(bool(self.back))
        w.next_view.setEnabled(bool(self.forward))

    def record_cell(self, state):
        self.back.append(self.position(state))
        self.back = self.back[-100:]
        self.forward.clear()
        self.current = None
        self.moving = True

    def arrived(self):
        if self.moving:
            self.moving = False
            self.sync()

    def move(self, forward=False):
        w = self.w
        source, target = (self.forward, self.back) if forward else (self.back, self.forward)
        if self.raw is not w.a.raw:
            self.sync()
            return
        while source:
            entry = source.pop()
            i, trace, channel, tab, mode, gallery, cell = entry
            if i >= len(w.a.items) or w.a.items[i]["trace"] != trace:
                continue
            if self.current:
                target.append(self.current)
            self.moving = True
            try:
                w.results_dialog.hide()
                with QSignalBlocker(w.tabs), QSignalBlocker(w.mode):
                    w.tabs.setCurrentIndex(tab)
                    _select(w.mode, mode)
                w.index = i
                if channel in w.trace["channels"]:
                    w.channel = channel
                    w.hidden.discard(channel)
                w.plots.restore({"gallery": gallery})
                w.refresh()
                if cell:
                    w.show_results()
                    w.results_panel.restore_cell(cell)
                self.current = entry
            finally:
                self.moving = False
            break
        w.prev_view.setEnabled(bool(self.back))
        w.next_view.setEnabled(bool(self.forward))
