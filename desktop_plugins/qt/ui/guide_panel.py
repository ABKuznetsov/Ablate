"""Qt view of the enabled data-only workflow guides. No project edits or plugin callbacks."""
from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import QComboBox, QLabel, QScrollArea, QSizePolicy, QWidget

from laicp import workflow_inspector
from .controls import button, frame, label, lay, row
from laicp.language import tr
from laicp.guide_decisions import auto_issue
from .style import colors, icon


def _choice():
    box = QComboBox()
    box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(8)
    box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    box.setProperty("keepText", True)
    return box


def _text(widget):
    widget.setProperty("keepText", True)
    return widget


class _IssueLabel(QLabel):
    """Keep the text and icon clickable even when the step is collapsed."""
    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.link.isVisible() and self.rect().contains(event.position().toPoint()):
            self.link.click()
        else:
            super().mouseReleaseEvent(event)


class GuidePanel(QWidget):
    """Only the currently visible panel reads the project's review snapshot."""
    def __init__(self, owner, packs):
        super().__init__()
        self.owner = owner
        self.setObjectName("rightBody")
        self.sources = [(key, pack["guide"], scenario, pack["title"])
                        for key, pack in packs.items() for scenario in pack["guide"]["scenarios"]]
        self.task, self.mode = _choice(), _choice()
        self.task.setAccessibleName(tr("Задача"))
        self.mode.setAccessibleName(tr("Режим гида"))
        self.cards = {}
        self.status = {}
        self.expanded = None
        self.heading = label("Задача", "heading")
        self.summary = _text(label("", "teal", True))
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        layout = lay(self, 8, 6, True)
        layout.addWidget(row(self.heading, None, self.mode))
        layout.addWidget(self.task)
        layout.addWidget(self.summary)
        layout.addWidget(button("Методика расчёта", lambda: self.owner.help(), "flat"))
        layout.addWidget(self.area, 1)
        self.pending = QTimer(self, singleShot=True)
        self.pending.timeout.connect(self.refresh)
        self.task.currentIndexChanged.connect(self.change_task)
        self.mode.currentIndexChanged.connect(self.change_mode)
        self.retranslate()

    def retranslate(self):
        self.english = self.owner.ui_language != "ru"
        suffix = "_en" if self.english else ""
        with QSignalBlocker(self.task), QSignalBlocker(self.mode):
            saved, mode = self.task.currentIndex(), self.mode.currentIndex()
            self.task.clear()
            self.mode.clear()
            multiple = len({entry[0] for entry in self.sources}) > 1
            for key, _, scenario, title in self.sources:
                text = (title + " · " if multiple else "") + scenario["title" + suffix]
                self.task.addItem(text, key + "/" + scenario["id"])
            self.task.setCurrentIndex(max(0, saved))
            for key, title in (("work", "Рабочий"), ("learn", "Обучение"), ("issues", "Диагностика")):
                self.mode.addItem(tr(title), key)
            self.mode.setCurrentIndex(max(0, mode))
        self.change_task()

    def change_task(self):
        self.task.setToolTip(self.task.currentText())
        self.scenario = self.sources[self.task.currentIndex()][2]
        self.cards.clear()
        self.status.clear()
        self.expanded = None
        self.refresh()

    def _build_cards(self):
        guide = self.sources[self.task.currentIndex()][1]
        page = QWidget()
        layout = lay(page, 0, 5, True)
        suffix = "_en" if self.english else ""
        for n, key in enumerate(self.scenario["steps"], 1):
            step = guide["steps"][key]
            card = frame("guideStep")
            col = lay(card, 7, 3, True)
            title = f"{n}   " + step["title" + suffix]
            toggle = _text(button("", lambda k=key: self.toggle(k), "guideTitle"))
            toggle.setToolTip(title)
            toggle.setAccessibleName(title)
            toggle.setCursor(Qt.PointingHandCursor)
            toggle.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            state = _text(_IssueLabel())
            state.setTextFormat(Qt.PlainText)
            state.setWordWrap(True)
            state.setObjectName("sub")
            state.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            state.link = _text(button("", lambda k=key: self.open_issues(k), "issueLink"))
            state.link.setCursor(Qt.PointingHandCursor)
            state.link.hide()
            col.addWidget(toggle)
            state.mark = _IssueLabel()
            state.mark.link = state.link
            state.mark.setFixedSize(15, 15)
            status_row = row(state.mark, state, state.link, spacing=4)
            status_row.layout().setStretch(1, 1)
            col.addWidget(status_row)
            more = QWidget()
            details = lay(more, 0, 5, True)
            why = _text(label(step["why" + suffix], "", True))
            details.addWidget(why)
            details.addWidget(_text(label(step["how" + suffix], "", True)))
            jump = _choice()
            jump.setAccessibleName(tr("Перейти к измерению"))
            jump.activated.connect(lambda idx, box=jump: self.jump(box.itemData(idx)))
            details.addWidget(jump)
            caption = step["button" + suffix]
            if key == "concentrations":
                caption = "Calculate series" if self.english else "Рассчитать серию"
            action = _text(button(caption, lambda k=key: self.run(k)))
            action.setToolTip(action.text())
            action.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            details.addWidget(action)
            if key == "external":
                hint = ("Automatic assignment works for calculations. Pin the current list to keep it fixed for the series."
                        if self.english else "Для расчёта достаточно автопривязки. «Закрепить» зафиксирует список эталонов для проб серии.")
                self.auto_hint = _text(label(hint, "sub", True))
                details.addWidget(self.auto_hint)
            col.addWidget(more)
            layout.addWidget(card)
            self.cards[key] = (card, toggle, title, state, more, why, jump, action)
        layout.addStretch()
        self.area.setWidget(page)

    def showEvent(self, event):
        super().showEvent(event)
        self.schedule()

    def schedule(self):
        if self.isVisible():
            self.pending.start(0)

    def change_mode(self):
        self.expanded = None
        self.refresh()

    def toggle(self, key):
        self.expanded = "" if self.expanded == key else key
        self.render()

    def refresh(self):
        self.pending.stop()
        if not self.isVisible():
            return
        # Task and language can change before this tab is ever opened.
        if not self.cards:
            self._build_cards()
        w = self.owner
        accepted = w.review.accepted_auto
        self.status = workflow_inspector.inspect(w.a, w.review, self.scenario["kind"],
                                                index=w.index, rows=w.rows, accepted_auto=accepted)
        # Keep a way back to the automatic choices after acknowledging them.
        if accepted and "external" in self.cards:
            self.status["external"]["issues"].extend(
                auto_issue(i) for i in self.candidates(self.scenario["kind"]) if i in accepted)
        if self.expanded is None or (self.mode.currentData() == "issues" and self.expanded
                                     and self.status[self.expanded]["state"] == "ok"):
            self.expanded = next((k for k in self.cards if self.status[k]["state"] != "ok"), "")
        self.render()

    def render(self):
        if not self.status:
            return
        w, mode = self.owner, self.mode.currentData()
        n = sum(self.status[k]["state"] == "ok" for k in self.cards)
        palette = colors()
        light = palette["strong"] == "#ffffff"
        symbols = {"ok": ("check", "#007765" if light else "#66d3bf"),
                   "warn": ("warning", "#915200" if light else "#efba61"),
                   "missing": ("error", "#b3284d" if light else "#ff8e9d"),
                   "todo": ("pending", palette["muted"])}
        marks = {s: icon(*values).pixmap(15, 15) for s, values in symbols.items()}
        arrows = {key: icon(key) for key in ("down", "right")}
        self.summary.setText(tr("Готово") + f"   {n} / {len(self.cards)}")
        for key, (card, toggle, title, line, details, why, jump, action) in self.cards.items():
            status = self.status[key]
            state = status["state"]
            card.setVisible(mode != "issues" or state != "ok")
            active = key == self.expanded
            toggle.setIcon(arrows["down" if active else "right"])
            toggle.setText(title.replace("&", "&&"))
            line.mark.setPixmap(marks[state])
            issues = status["issues"]
            line.link.setVisible(bool(issues))
            line.link.setText(tr("Разобрать") + f"  {len(issues)}" if issues else "")
            line.link.setToolTip(tr("Показать замечания по пробам и каналам"))
            for widget in (line, line.mark):
                widget.setCursor(Qt.PointingHandCursor if issues else Qt.ArrowCursor)
            caption = status["en" if self.english else "text"]
            if issues and w.a.items:
                states = [w.guide_decisions.state(entry) for entry in issues]
                if states.count("open") < len(issues):
                    line.link.setText(tr("Разобрать") + f"  {states.count('open')}/{len(issues)}"
                                      if "open" in states else tr("Решения") + f"  {len(issues)}")
                    summary = [tr(text) + f" {states.count(k)}" for k, text in
                               (("accepted", "Принято"), ("skipped", "Отложено")) if k in states]
                    caption += "\n" + "   ·   ".join(summary)
            line.link.setAccessibleName(title + " · " + line.link.text())
            line.setText(caption)
            line.setAccessibleName(tr({"ok": "Готово", "missing": "Нет данных", "warn": "Проверьте",
                                       "todo": "Следующий шаг"}[state]) + " " + line.text())
            tip = title + "\n" + line.accessibleName()
            if key == "external" and state == "warn":
                tip += "\n" + self.auto_hint.text()
            elif state != "ok":
                tip += "\n" + why.text()
            for widget in (line.mark, line, toggle):
                widget.setToolTip(tip)
            line.mark.setAccessibleName(line.accessibleName())
            details.setVisible(active)
            if not active:
                continue
            why.setVisible(mode == "learn")
            if key == "external":
                self.auto_hint.setVisible(state == "warn")
            ids = status["indices"]
            jump.setVisible(bool(ids))
            with QSignalBlocker(jump):
                jump.clear()
                if ids:
                    jump.addItem(tr("Перейти к измерению") + f"  ({len(ids)})", None)
                    for i in ids:
                        jump.addItem(f"№{i+1}  {w.a.items[i]['name']}", i)
            action.setEnabled(key == "import" or bool(w.a.items) and
                              (key != "profiles" or bool(self.candidates("profile"))))
        self.snapshot = w.a

    def open_issues(self, key):
        from .guide_dialog import show_issues
        if key not in self.cards or self.owner.a is not getattr(self, "snapshot", None):
            self.refresh()
            return
        self.refresh()
        show_issues(self.owner, self.cards[key][2], self.status[key]["issues"])
        self.schedule()

    def jump(self, index):
        if index is not None and self.owner.a is self.snapshot:
            self.owner.select_region(index)
            self.owner.open_raw()
            self.schedule()

    def candidates(self, kind):
        return [i for i, item in enumerate(self.owner.a.items) if item.get("included", True)
                and item.get("role", "sample") == "sample" and i not in self.owner.a.references
                and (kind == "all" or item["kind"] == kind)]

    def run(self, key):
        w = self.owner
        if w.a is not getattr(self, "snapshot", None) or key not in self.cards:
            self.refresh()
            return
        if key == "import":
            w.import_dialog()
            return
        if not w.a.items:
            return
        kind = "profile" if key == "profiles" else self.scenario["kind"]
        if key in ("signals", "profiles", "intervals", "inclusions", "concentrations", "results"):
            ids = self.status[key]["indices"] or self.candidates(kind)
            if ids and w.index not in ids:
                w.select_region(ids[0])
        if key == "roles":
            w.regions_b.setChecked(True)
        elif key == "intervals":
            w.open_raw()
            w.inspector.setCurrentIndex(0)
        elif key in ("external", "internal"):
            w.calibration(tab=int(key == "internal"))
        elif key == "method":
            w.protocol_action.trigger()
        elif key in ("results", "concentrations"):
            if key == "concentrations":
                w.results_panel.set_view("ppm")
            w.show_results()
        elif key == "qa":
            w.qa_action.trigger()
        elif key in ("signals", "inclusions"):
            w.open_raw()
        elif key == "stability":
            w.tabs.setCurrentIndex(2)
        elif key == "profiles":
            w.profile_action.trigger()
        elif key == "export":
            w.export_menu.popup(w.exports.mapToGlobal(w.exports.rect().bottomLeft()))
        self.schedule()
