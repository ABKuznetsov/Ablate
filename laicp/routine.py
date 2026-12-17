"""Qt bindings for operations on the current measurement or a tree selection."""
from PySide6.QtCore import QEvent, Qt, QSignalBlocker, QObject
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication, QAbstractSpinBox, QLineEdit, QComboBox, QTextEdit, QPlainTextEdit

from .controls import shown
from .inspection import stability
from .style import isotope
from .language import tr


class _Keys(QObject):
    def eventFilter(self, obj, event):
        if event.type() != QEvent.KeyPress:
            return False
        owner = self.parent()
        focus = QApplication.focusWidget()
        if (obj.window() is not owner or not owner.a.items or QApplication.activeModalWidget()
                or isinstance(focus, (QLineEdit, QAbstractSpinBox, QComboBox, QPlainTextEdit, QTextEdit))
                or QApplication.activePopupWidget() or isinstance(obj, (QLineEdit, QAbstractSpinBox,
                QComboBox, QPlainTextEdit, QTextEdit)) or not (obj in (owner, owner.tree, owner.plot,
                owner.trend_plot) or owner.tree.isAncestorOf(obj))):
            return False
        key = QKeySequence(event.keyCombination()).toString(QKeySequence.PortableText)
        action = owner.review_keys.get("Return" if key == "Enter" else key)
        if not action:
            return False
        if not event.isAutoRepeat() or action in ("prev", "next"):
            owner.run_shortcut(action)
        return True


class Routine:
    def routine_setup(self):
        self._keys = _Keys(self)
        for obj in (self, self.tree, self.tree.viewport(), self.plot, self.trend_plot):
            obj.installEventFilter(self._keys)
        self.reload_keys()
        self.interval_copy = None

    def reload_keys(self):
        from .shortcut_dialog import bindings
        self.review_keys = {seq: key for key, seq in bindings().items() if seq}

    def change_shortcuts(self):
        from .shortcut_dialog import ShortcutDialog
        dlg = ShortcutDialog(self)
        if dlg.exec():
            self.reload_keys()
        dlg.deleteLater()

    def run_shortcut(self, action):
        if action in ("prev", "next", "warning"):
            self.step_measurement(action)
            return
        if action in ("bg", "signal", "mask", "accept", "auto", "copy", "paste") and self.blank:
            return
        if action in ("mask", "copy") and self.item.get("unmarked"):
            self.message("Сначала задайте фон и сигнал.")
            return
        if action in ("bg", "signal", "mask"):
            self.pick_window(action)
            return
        fn = dict(accept=self.accept_continue, auto=self.auto, fit=self.plot.reset_zoom, log=self.log.toggle,
                  heat=self.show_heatmap, copy=self.copy_intervals, paste=self.paste_intervals).get(action)
        if fn:
            fn()

    def step_measurement(self, action):
        keys = [i for i, node in self._nodes.items() if not node.isHidden()]
        if action == "prev":
            keys.reverse()
        if self.index in keys:
            pos = keys.index(self.index)
            keys = keys[pos+1:] + keys[:pos]
        if action == "warning":
            states = self.review_status()
            keys = [i for i in keys if states[i] in ("attention", "stale", "error", "unchecked")
                    or i in self.inspection_indices]
        if keys:
            self.focus_measurement(keys[0]) if action == "warning" else self.select_region(keys[0])
        else:
            self.message("Нет других измерений для перехода.")

    def copy_intervals(self):
        if self.blank or self.item.get("unmarked"):
            return
        time = self.trace["time"]
        self.interval_copy = {key: [time[j] for j in self.item[key]] for key in ("bg", "signal")}
        self.message("Интервалы скопированы в секундах.")

    def paste_intervals(self):
        if self.blank or not self.interval_copy:
            self.message("Сначала скопируйте интервалы.")
            return
        try:
            self.shell.integrate({"all": self.interval_copy}, selection=[self.index], commit=True)
        except ValueError as exc:
            self.error(exc)
            return
        self.refresh()

    def analysis_tool(self, name, indices=None):
        if name == "compare":
            from .compare_dialog import CompareDialog
            if self.a.items:
                ids = indices if indices is not None else self.selected_indices() or [self.index]
                if self._comparison:
                    self._comparison.include(ids)
                self.show_tool("_comparison", lambda: CompareDialog(self, ids))
            return
        from .laser_dialog import LaserDialog
        from .refine_dialog import RefineDialog, FilterDialog
        from .inspection_dialog import InspectionDialog
        if name == "laser":
            dlg = LaserDialog(self)
        elif name == "inspect":
            dlg = InspectionDialog(self)
        else:
            ids = indices if indices is not None else self.selected_indices() or [self.index]
            ids = [i for i in ids if self.a.items[i].get("role") != "blank"]
            if not ids:
                self.message("Выберите измерения в списке с помощью Ctrl или Shift.")
                return
            if name == "elements":
                from .element_dialog import ElementDialog
                dlg = ElementDialog(self, ids)
            else:
                dlg = {"filter": FilterDialog, "refine": RefineDialog}[name](self, ids)
        if dlg.exec() and name == "elements":
            self.refresh()
        dlg.deleteLater()

    def edit_masks(self, start=None, end=None):
        from .inspection_dialog import MaskDialog
        dialog = MaskDialog(self, start, end)
        if dialog.exec():
            self.refresh()
        dialog.deleteLater()

    def change_mask(self, position, start=None, end=None):
        """One drag or removal is one undoable edit, including on a detached plot."""
        if not self.a.items or self.blank:
            return
        current = self.item.get("masks", ())
        if not 0 <= position < len(current):
            return
        source = self.sender()
        if hasattr(source, "_masks") and source._masks is not current:
            return
        def change(item, _):
            masks = item["masks"]
            if start is None:
                masks.pop(position)
                if not masks:
                    item.pop("masks")
                return
            left, right = item["signal"]
            if not left <= start <= end <= right:
                raise ValueError(tr("Выделите участок внутри окна сигнала."))
            masks[position].update(start=start, end=end)
        if self.apply(change):
            self.message("Участок возвращён в расчёт. Отмена · Ctrl+Z" if start is None else
                         "Границы исключения изменены. Отмена · Ctrl+Z")

    def update_stability(self, bounds=None):
        if not self.stability_button.isChecked() or self.blank or self.item.get("unmarked"):
            return
        values = list(stability(self.item, self.trace, bounds))
        self.stability_label.setText("\n".join(f"{isotope(c)}    {shown(error, 3)} %     ·    N = {n}"
                                               for c, n, error in values))

    def toggle_heat(self, checked):
        with QSignalBlocker(self.separate):
            if checked:
                self.separate.setChecked(False)
        self.sync_heat_action()
        self.heat_scale.setVisible(checked)
        self.heat_key.setVisible(checked)
        self.draw()

    def toggle_lanes(self, checked):
        if checked:
            with QSignalBlocker(self.heatmap):
                self.heatmap.setChecked(False)
            self.heat_scale.hide()
            self.heat_key.hide()
            self.sync_heat_action()
        self.draw()
