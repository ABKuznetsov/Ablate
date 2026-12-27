"""Review commands shared by the series strip, inspector, tree and exports."""
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QMenu, QMessageBox, QSizePolicy

from laicp import review, units, ui_review
from . import appearance
from .controls import button, combo, label, menu_action, row
from laicp.language import tr
from .style import colors, icon

_SYMBOLS = dict(unmarked="minus", unchecked="pending", confirmed="check", attention="warning", error="error",
                partial="warning", not_calculated="minus", qc_warning="warning",
                calculated="profile", blank="minus", stale="reset", excluded="close")


class ReviewActions:
    def make_review_bar(self):
        self.progress_label = label("", "teal")
        self.review_hint = label("", "sub")
        self.review_hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.next_action = button("", self.review_next, "bar", "right")
        from laicp.ui_schema import label as caption
        actions = self.ui["actions"]
        self.review_buttons = {
            k: button(caption(actions[k], "ru", short=True), self.commands[k].trigger, "bar", actions[k]["icon"])
            for k in self.ui["review"]}
        self.protocol_button = self.review_buttons["protocol"]
        self.qa_button = self.review_buttons["quality"]
        self.unit_box = combo(units.UNITS, self.unit)
        self.unit_box.setAccessibleName("Единицы концентрации")
        self.unit_box.setToolTip("Единицы концентрации для результатов, профиля и экспорта")
        self.unit_box.activated.connect(lambda: self.change_unit(self.unit_box.currentData()))
        self.inspect_button = self.review_buttons["overview"]
        self.review_bar = row(self.progress_label, self.review_hint, self.next_action,
                              *self.review_buttons.values(), self.unit_box)
        self.sync_unit()
        self.review_bar.layout().setStretch(1, 1)
        return self.review_bar

    def sync_unit(self):
        for box in (self.unit_box, self.results_panel.unit_box):
            box.setCurrentIndex(box.findData(self.unit))
        caption = tr("Концентрации, ppm").replace("ppm", tr(units.title(self.unit)))
        self.mode.setItemText(self.mode.findData("ppm"), caption)
        panel = self.results_panel
        panel.views.setTabText(panel.tab_keys.index("ppm"), caption)

    def change_unit(self, unit):
        if unit == self.unit:
            return
        self.unit = unit
        try:
            appearance.save_unit(unit)
        except OSError as exc:
            self.message(str(exc))
        self.sync_unit()
        panel = self.results_panel
        if panel.view in panel.cache and panel.report is not None:
            panel._show(*panel.cache[panel.view][1:])
        self.refresh()
        self.sync_review()

    def open_measurement(self, i, channel=None):
        self.results_dialog.hide()
        if self._nodes[i].isHidden():
            self.apply_filter()
        self.open_raw()
        if channel and channel in self.a.trace(i)["channels"]:
            self.channel = channel
            self.hidden.discard(channel)
            # select_region only refreshes when the measurement itself changes.
            if self.index == i:
                self.refresh()
        self.focus_measurement(i)
        if hasattr(self, "nav"):
            self.nav.arrived()

    def review_status(self):
        return self.review.states()

    def sync_review(self):
        snapshot = ui_review.summary(self.review)
        states = snapshot.states
        self.progress_label.setText(snapshot.progress)
        self.review_hint.setText(snapshot.hint)
        self.review_hint.setToolTip(snapshot.hint)
        self.next_action.setText(snapshot.caption)
        self.next_action.setVisible(bool(snapshot.count))
        self.accept_next.setText(tr("Принять и далее" if self.item.get("auto") else "Далее"))
        self.accept_next.setEnabled(self.item.get("included", True))
        previous = getattr(self, "_state_palette", None)
        self.state_icons()
        for i, node in self._nodes.items():
            status = states[i]
            if previous != self._state_palette or node.data(0, Qt.ItemDataRole.UserRole + 2) != status:
                node.setData(0, Qt.ItemDataRole.UserRole + 2, status)
                node.setIcon(0, self._state_icons[status])
                font = node.font(0)
                font.setStrikeOut(status == "excluded")
                node.setFont(0, font)
            description, tip = ui_review.describe(self.review, i, self.tags_for(i), self.unit)
            if node.toolTip(0) != tip:
                node.setToolTip(0, tip)
                node.setToolTip(1, tip)
                node.setData(0, Qt.ItemDataRole.AccessibleDescriptionRole, description)
        self.filter(after_review=True)

    def state_icons(self):
        palette = colors()
        if getattr(self, "_state_palette", None) == palette:
            return
        self._state_palette = palette
        dark = palette["strong"] != "#ffffff"
        inks = dict(attention="#efba61" if dark else "#915200", error="#ff8e9d" if dark else "#b3284d",
                    confirmed="#66d3bf" if dark else "#007765", blank=palette["muted"], excluded=palette["muted"])
        inks.update(partial=inks["attention"], not_calculated=inks["error"], qc_warning=inks["attention"])
        self._state_icons = {key: icon(symbol, inks.get(key, palette["accent_text"]))
                             for key, symbol in _SYMBOLS.items()}
        for key, image in self._state_icons.items():
            self.state_filter.setItemIcon(self.state_filter.findData(key), image)

    def results_ready(self, calculated):
        report = self.results_panel.report
        self.review.complete(calculated, report.get("coverage") if report else None)
        if getattr(self, "guide", None):
            self.guide.schedule()
        if self.a.items:
            self.sync_review()

    def review_next(self):
        step = ui_review.summary(self.review)
        if step.action in ("unmarked", "unchecked"):
            self.search.clear()
            self.favorites_button.setChecked(False)
            self.state_filter.setCurrentIndex(self.state_filter.findData(step.action))
            self.focus_measurement(next(i for i in self._nodes if step.states[i] == step.action))
            if step.action == "unmarked":
                self.open_raw()
        elif step.action == "bindings":
            self.confirm_references()
        else:
            self.commands[step.action].trigger()

    def focus_measurement(self, i):
        self.select_region(i)
        self._nodes[i].parent().setExpanded(True)
        self.tree.scrollToItem(self._nodes[i])
        self.tabs.setCurrentIndex(1)
        self.inspector.setCurrentIndex(0)

    def accept_continue(self):
        current = self.index
        visible = [i for i, node in self._nodes.items() if not node.isHidden()]
        if (current in visible and self.item.get("auto") and not self.item.get("unmarked")
                and not self.confirm_intervals([current])):
            return
        remaining = {i for i, node in self._nodes.items() if not node.isHidden()}
        nxt = ui_review.next_measurement(self.a.items, current, visible, remaining)
        if nxt is not None:
            self.focus_measurement(nxt)
        else:
            self.message("Проверка видимых измерений завершена.")
            if not any(not node.isHidden() for node in self._nodes.values()):
                self.state_filter.setCurrentIndex(0)

    def selected_indices(self):
        selected = self.tree.selectedItems()
        if not selected:
            return []
        if len(selected) == 1:
            node = selected[0]
            i = node.data(0, Qt.ItemDataRole.UserRole)
            return [i] if self._nodes.get(i) is node and not node.isHidden() else []
        # Preserve grouped tree order for batch operations.
        return [i for i, node in self._nodes.items() if node.isSelected() and not node.isHidden()]

    def sync_selection(self):
        n = len(self.selected_indices())
        self.batch_button.setVisible(n > 1)
        self.batch_button.setText(tr("Выбрано") + f"  {n}   ·   " + tr("Действия…"))
        if not self.refreshing and self._nodes:
            self.processor.sync_targets()

    def selection_menu(self, pos=None):
        ids = self.selected_indices()
        if not ids:
            return
        menu = QMenu(self)
        eligible = [i for i in ids if self.a.items[i].get("role") != "blank"]
        samples = [i for i in ids if review.sample(self.a, i)]
        menu_action(menu, tr("Подтвердить интервалы"), lambda: self.confirm_intervals(eligible)).setEnabled(
            any(self.a.items[i].get("auto") and self.a.items[i].get("included", True) for i in eligible))
        menu_action(menu, tr("Интегрирование…"), lambda: self.integration(eligible)).setEnabled(bool(eligible))
        menu_action(menu, tr("Авто · выделенные…"), lambda: self.open_auto("selected"))
        menu_action(menu, tr("Методика…"), lambda: self.open_protocol(eligible)).setEnabled(bool(eligible))
        menu_action(menu, tr("Привязка эталонов…"), lambda: self.bind_standards(samples)).setEnabled(bool(samples))
        menu_action(menu, tr("Эталоны по элементам…"), lambda: self.analysis_tool("elements", samples)).setEnabled(bool(samples))
        menu_action(menu, tr("Сравнить измерения…"), lambda: self.analysis_tool("compare", ids))
        menu_action(menu, tr("Уточнить интервалы…"), lambda: self.analysis_tool("refine", eligible)).setEnabled(bool(eligible))
        menu_action(menu, tr("Фильтр по каналам…"), lambda: self.analysis_tool("filter", eligible)).setEnabled(bool(eligible))
        self.group_actions(menu, ids)
        menu.addSeparator()
        for enabled, targets in review.inclusion_actions(self.a, ids):
            title = tr("Вернуть в расчёт" if enabled else "Исключить из расчёта")
            menu_action(menu, f"{title} ({len(targets)})",
                        lambda subset=targets, flag=enabled: self.include_regions(subset, flag))
        menu.exec(pos if pos is not None else self.batch_button.mapToGlobal(self.batch_button.rect().bottomLeft()))
        menu.deleteLater()

    def confirm_intervals(self, indices):
        return bool(indices) and self.edit_project("confirm_intervals", indices=list(indices))

    def confirm_references(self):
        from laicp.guide_decisions import auto_issue
        from .guide_dialog import show_issues
        ids = review.automatic(self.a)
        if not ids:
            self.bind_standards()
            return
        show_issues(self, tr("Привязка эталонов"), [auto_issue(i) for i in ids])

    def open_dashboard(self):
        from .plugin_commands import dispatch
        if self.a.items and dispatch(self, "quality"):
            return
        from .qa_dialog import QualityDashboard
        if self.a.items:
            dlg = QualityDashboard(self)
            dlg.exec()
            dlg.deleteLater()

    def open_protocol(self, indices=None):
        from .protocol_dialog import ProtocolDialog
        dlg = ProtocolDialog(self, indices)
        dlg.exec()
        dlg.deleteLater()

    def review_issues(self):
        states = self.review_status()
        issues = [tr(review.LABELS[status]) + f"  {states.count(status)}" for status in
                  ("unmarked", "unchecked", "error", "attention", "stale", "partial",
                   "not_calculated", "qc_warning") if status in states]
        if set(review.automatic(self.a)) - self.review.accepted_auto:
            issues.append(tr(review.automatic_label(self.a)))
        if review.automatic(self.a, unmatched=True):
            issues.append(tr("Нет эталона того же типа"))
        if self.review.conditional_time:
            issues.append(tr("Расчёт по условному времени"))
        if self.a.references and any(s == "confirmed" and review.sample(self.a, i) for i, s in enumerate(states)):
            issues.append(tr("Откройте расчёт ppm для всей серии."))
        if not any(s not in ("blank", "excluded", "unmarked") for s in states):
            issues.append(tr("Нет включённых измерений."))
        return issues

    def result_label(self):
        if self.review_issues():
            return tr("Предварительные результаты")
        return tr("Интервалы и привязки подтверждены" if self.a.references else "Интервалы подтверждены · только CPS")

    def confirm_export(self):
        issues = self.review_issues()
        if not issues:
            return True
        text = "\n".join(issues) + "\n\n" + tr("Экспортировать как предварительные результаты?")
        return QMessageBox.question(self, tr("Проверка перед экспортом"), text,
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                    QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Yes
