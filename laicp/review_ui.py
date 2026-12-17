"""Review commands shared by the series strip, inspector, tree and exports."""
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QMenu, QMessageBox, QSizePolicy

from . import calibration, review, units, appearance, notation
from .controls import combo
from .controls import button, label, row
from .language import tr
from .style import colors, icon

_SYMBOLS = dict(unchecked="pending", confirmed="check", attention="warning", error="error",
                partial="warning", not_calculated="minus", qc_warning="warning",
                calculated="profile", blank="minus", stale="reset", excluded="close")


def missing_channel(key):
    """Include the import key when the user needs to find a missing analyte."""
    formatted = notation.isotope(key)
    return f"{formatted} ({key})" if formatted != key else key


_STATUS_HINTS = {
    "unchecked": "Границы предложены автоматически. Проверьте фон и сигнал на графике.",
    "confirmed": "Всё в порядке с интервалами.",
    "calculated": "Все требуемые аналиты рассчитаны.",
    "excluded": "Измерение отключено и не входит в сводку.",
    "blank": "Это измерение служит для оценки фона.",
    "stale": "После изменений пересчитайте серию в результатах.",
    "error": "Откройте результаты и проверьте настройки калибровки.",
}


def _grouped_notes(notes):
    """Keep repetitive channel warnings readable in a single screen tooltip."""
    groups = {}
    for note in notes:
        channel, sep, reason = note.partition(" · ")
        if sep:
            groups.setdefault(reason, []).append(notation.isotope(channel))
        else:
            groups.setdefault(note, [])
    for reason, keys in list(groups.items())[:5]:
        names = ", ".join(keys[:7])
        if len(keys) > 7:
            names += f" … +{len(keys)-7}"
        yield tr(notation.channels(reason)) + (" · " + names if names else "")
    if len(groups) > 5:
        yield f"… +{len(groups)-5}"


def measurement_status(a, i, status, detail):
    """Explain a review badge from its current snapshot without running a reduction."""
    lines = [tr(review.LABELS[status])]
    if status in _STATUS_HINTS:
        lines.append(tr(_STATUS_HINTS[status]))
    if status == "attention":
        keys = calibration.selected_internals(a, i)
        if not calibration.assigned(a, i):
            lines.append(tr("Нет внешнего эталона"))
        elif "reference_ids" not in a.items[i]:
            lines.append(tr("Эталоны подобраны автоматически. Можно считать без закрепления."))
        if not keys:
            lines.append(tr("Внутренний стандарт не выбран"))
        for key in keys:
            if not calibration.internal_value(a, i, key):
                lines.append(notation.isotope(key) + " · " + tr("Не задано содержание ВС"))
    if detail and review.sample(a, i) and status not in ("stale", "excluded", "error"):
        summary = tr(review.coverage_text({**detail, "missing": list(map(missing_channel, detail["missing"]))}))
        if len(detail["missing"]) > 5:
            names = ", ".join(map(missing_channel, detail["missing"][:5]))
            n = len(detail["required"])
            summary = (tr(review.LABELS[detail["state"]]) + f" · {n-len(detail['missing'])}/{n}\n"
                       + tr("Без расчёта") + f" · {names} … +{len(detail['missing'])-5}")
        if status == detail["state"]:
            lines[0] = summary
        else:
            lines.append(summary)
        lines.extend(_grouped_notes(f"{c} · {r}" for c, r in detail.get("reasons", {}).items()))
        lines.extend(_grouped_notes(detail["warnings"]))
        if notes := detail.get("background_notes"):
            lines.append(tr("Проверьте фон в «Обработке»."))
            lines.extend(_grouped_notes(notes))
    return "\n".join(lines)


class ReviewActions:
    def make_review_bar(self):
        self.progress_label = label("", "teal")
        self.review_hint = label("", "sub")
        self.review_hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.next_action = button("", self.review_next, "bar", "right")
        self.protocol_button = button("Методика…", self.open_protocol, "bar", "cal")
        self.qa_button = button("QA/QC…", self.open_dashboard, "bar", "profile")
        self.unit_box = combo(units.UNITS, self.unit)
        self.unit_box.setAccessibleName("Единицы концентрации")
        self.unit_box.setToolTip("Единицы концентрации для результатов, профиля и экспорта")
        self.unit_box.activated.connect(lambda: self.change_unit(self.unit_box.currentData()))
        self.inspect_button = button("Проверка…", lambda: self.analysis_tool("inspect"), "bar", "search")
        self.review_bar = row(self.progress_label, self.review_hint, self.next_action, self.inspect_button,
                              self.protocol_button, self.qa_button, self.unit_box)
        self.sync_unit()
        self.review_bar.layout().setStretch(1, 1)
        return self.review_bar

    def sync_unit(self):
        for box in (self.unit_box, self.results_panel.unit_box):
            box.setCurrentIndex(box.findData(self.unit))
        for box in (self.mode, self.results_panel.views):
            box.setItemText(box.findData("ppm"), tr("Концентрации, ppm").replace("ppm", tr(units.title(self.unit))))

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
        states = self.review_status()
        count = len(states) - states.count("excluded") - states.count("blank")
        n = states.count("unchecked")
        self.progress_label.setText(tr("Интервалы") + f"   {count - n} / {count}")
        items = [f"{tr(review.LABELS[key])}  {states.count(key)}" for key in
                 ("unchecked", "stale", "attention", "error", "not_calculated", "partial",
                  "qc_warning", "calculated", "excluded") if key in states]
        auto = review.automatic(self.a)
        if auto:
            items.insert(0, tr(review.automatic_label(self.a)) + f"  ({len(auto)})")
        elif not self.a.references:
            items.insert(0, tr("Без калибровки"))
        unmatched = review.automatic(self.a, unmatched=True)
        if unmatched:
            items.insert(0, tr("Нет эталона того же типа") + f"  ({len(unmatched)})")
        if self.review.conditional_time:
            items.insert(0, tr("Расчёт по условному времени"))
        hint = "    ·    ".join(items) or tr("Интервалы подтверждены")
        self.review_hint.setText(hint)
        self.review_hint.setToolTip(hint)
        if n:
            step = "Проверить интервалы"
        elif auto:
            step = "Проверить привязку…"
        elif "stale" in states:
            step = "Пересчитать ppm"
        elif "partial" in states or "qc_warning" in states:
            step = "Проверить результаты"
        elif "attention" in states or "error" in states or "not_calculated" in states:
            step = "Проверить калибровку…"
        elif not self.a.references and count:
            step = "Настроить калибровку…"
        else:
            step = "Открыть результаты"
        self.next_action.setText(tr(step))
        self.next_action.setVisible(bool(count))
        self.accept_next.setText(tr("Принять и далее" if self.item.get("auto") else "Далее"))
        self.accept_next.setEnabled(self.item.get("included", True))
        self.state_icons()
        for i, node in self._nodes.items():
            status = states[i]
            node.setData(0, Qt.ItemDataRole.UserRole + 2, status)
            node.setIcon(0, self._state_icons[status])
            font = node.font(0)
            font.setStrikeOut(status == "excluded")
            node.setFont(0, font)
            title = self.a.items[i]["name"] + "  ·  " + self.a.trace(i)["source"]
            description = measurement_status(self.a, i, status, self.review.details.get(i))
            tip = "\n".join(filter(None, (title, description, self.binding_text(i))))
            marks = self.tags_for(i)
            if marks:
                tip += "\n" + " · ".join(filter(None, (marks.get("sample"), *marks.get("tags", ()))))
            node.setToolTip(0, tip)
            node.setToolTip(1, tip)
            node.setData(0, Qt.ItemDataRole.AccessibleDescriptionRole, description)
        self.filter()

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
        states = self.review_status()
        if "unchecked" in states:
            self.search.clear()
            self.state_filter.setCurrentIndex(self.state_filter.findData("unchecked"))
            self.focus_measurement(next(i for i in self._nodes if states[i] == "unchecked"))
        elif review.automatic(self.a):
            self.confirm_references()
        elif any(s in states for s in ("stale", "partial", "qc_warning")):
            self.results_panel.set_view("ppm")
            self.show_results()
        elif "attention" in states or "error" in states or "not_calculated" in states or not self.a.references:
            self.calibration()
        else:
            self.show_results()

    def focus_measurement(self, i):
        self.select_region(i)
        self._nodes[i].parent().setExpanded(True)
        self.tree.scrollToItem(self._nodes[i])
        self.tabs.setCurrentIndex(1)
        self.inspector.setCurrentIndex(0)

    def accept_continue(self):
        current = self.index
        visible = [i for i, node in self._nodes.items() if not node.isHidden()
                   and self.a.items[i].get("included", True) and self.a.items[i].get("role") != "blank"]
        if current not in visible:
            if visible:
                self.focus_measurement(visible[0])
            return
        pos = visible.index(current)
        if self.item.get("auto") and not self.confirm_intervals([current]):
            return
        after = [i for i in visible[pos+1:] if not self._nodes[i].isHidden()]
        remaining = after + visible[:pos]
        nxt = next((i for i in remaining if self.a.items[i].get("auto") and not self._nodes[i].isHidden()), None)
        if nxt is None and after:
            nxt = after[0]
        if nxt is not None:
            self.focus_measurement(nxt)
        else:
            self.message("Проверка видимых измерений завершена.")
            if not any(not node.isHidden() for node in self._nodes.values()):
                self.state_filter.setCurrentIndex(0)

    def selected_indices(self):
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
        editable = [i for i in ids if i not in self.a.references]
        menu.addAction(tr("Подтвердить интервалы"), lambda: self.confirm_intervals(eligible)).setEnabled(
            any(self.a.items[i].get("auto") and self.a.items[i].get("included", True) for i in eligible))
        menu.addAction(tr("Интегрирование…"), lambda: self.integration(eligible)).setEnabled(bool(eligible))
        menu.addAction(tr("Методика…"), lambda: self.open_protocol(eligible)).setEnabled(bool(eligible))
        menu.addAction(tr("Привязка эталонов…"), lambda: self.bind_standards(samples)).setEnabled(bool(samples))
        menu.addAction(tr("Эталоны по элементам…"), lambda: self.analysis_tool("elements", samples)).setEnabled(bool(samples))
        menu.addAction(tr("Сравнить измерения…"), lambda: self.analysis_tool("compare", ids))
        menu.addAction(tr("Уточнить интервалы…"), lambda: self.analysis_tool("refine", eligible)).setEnabled(bool(eligible))
        menu.addAction(tr("Фильтр по каналам…"), lambda: self.analysis_tool("filter", eligible)).setEnabled(bool(eligible))
        self.group_actions(menu, ids)
        menu.addSeparator()
        menu.addAction(tr("Включить в сводку"), lambda: self.include_regions(ids, True))
        menu.addAction(tr("Исключить из сводки") + f" ({len(editable)})",
                       lambda: self.include_regions(editable, False)).setEnabled(bool(editable))
        menu.exec(pos if pos is not None else self.batch_button.mapToGlobal(self.batch_button.rect().bottomLeft()))
        menu.deleteLater()

    def confirm_intervals(self, indices):
        def confirm(_, settings):
            for i in indices:
                s = settings["items"][i]
                if s.get("included", True) and s.get("role") != "blank":
                    s["auto"] = False
        return self.apply(confirm)

    def confirm_references(self):
        a = self.a
        ids = review.automatic(a)
        if not ids:
            self.bind_standards()
            return
        groups = {}
        for i in ids:
            groups.setdefault(tuple(calibration.assigned(a, i)), []).append(i)
        by_kind = a.cal.get("reference_mode") == "kind"
        lines, details = [], []
        for refs, samples in groups.items():
            kind = a.items[samples[0]]["kind"]
            caption = tr("Точки" if kind == "spot" else "Профили") if by_kind else tr("Проб")
            names = [f"№{j+1} {a.items[j]['name']} · {a.materials[j] or '—'}" for j in refs]
            summary = f"{caption}  {len(samples)}   ·   " + tr("Эталонов") + f"  {len(refs)}"
            lines.extend([summary, *names[:4]])
            if len(names) > 4:
                lines.append("…")
            details.extend([summary, *names, "", tr("Пробы")])
            details.extend(f"№{i+1} {a.items[i]['name']}" for i in samples)
            details.append("")
        unmatched = review.automatic(a, unmatched=True)
        if unmatched:
            line = tr("Пропускаются пробы без эталона того же типа") + f"  {len(unmatched)}"
            lines.append(line)
            details.extend([line, *(f"№{i+1} {a.items[i]['name']}" for i in unmatched)])
        prompt = QMessageBox(self)
        prompt.setTextFormat(Qt.PlainText)
        prompt.setWindowTitle(tr("Привязка эталонов"))
        prompt.setText(tr("Закрепить эталоны по типу измерения?" if by_kind else
                          "Закрепить все внешние эталоны за пробами без явной привязки?"))
        lines.append(tr("Проверьте совместимость материалов. Полный список доступен в подробностях."))
        prompt.setInformativeText("\n".join(lines))
        prompt.setDetailedText("\n".join(details))
        yes = prompt.addButton(tr("Закрепить"), QMessageBox.ButtonRole.AcceptRole)
        choose = prompt.addButton(tr("Выбрать вручную…"), QMessageBox.ButtonRole.ActionRole)
        prompt.setDefaultButton(prompt.addButton(QMessageBox.StandardButton.Cancel))
        prompt.exec()
        if self.a is a and prompt.clickedButton() is yes:
            def assign(_, settings):
                for refs, samples in groups.items():
                    for i in samples:
                        settings["items"][i].setdefault("reference_ids", list(refs))
            self.apply(assign)
        elif self.a is a and prompt.clickedButton() is choose:
            self.bind_standards(ids)
        prompt.deleteLater()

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
                  ("unchecked", "error", "attention", "stale", "partial",
                   "not_calculated", "qc_warning") if status in states]
        if review.automatic(self.a):
            issues.append(tr(review.automatic_label(self.a)))
        if review.automatic(self.a, unmatched=True):
            issues.append(tr("Нет эталона того же типа"))
        if self.review.conditional_time:
            issues.append(tr("Расчёт по условному времени"))
        if self.a.references and any(s == "confirmed" and review.sample(self.a, i) for i, s in enumerate(states)):
            issues.append(tr("Откройте расчёт ppm для всей серии."))
        if not any(s not in ("blank", "excluded") for s in states):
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
