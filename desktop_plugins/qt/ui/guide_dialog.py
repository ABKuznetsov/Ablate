"""Review a guide warning with an explicit, reversible choice of action."""
from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtWidgets import QAbstractItemView, QLineEdit, QPlainTextEdit, QTableWidgetItem

from laicp import calibration, review
from .controls import button, combo, label, lay, row, select_rows, shown, table
from .dialogs import Dialog
from laicp.ui_preferences import write as _write
from laicp.guide_decisions import Decisions
from laicp.language import tr
from laicp.notation import isotope
from .panels import split
from .style import icon


_STATES = {"open": "К разбору", "skipped": "Отложено", "accepted": "Принято"}
_ACTIONS = {"external": "Внешние стандарты…", "internal": "Внутренние стандарты…",
            "method": "Методика…", "signal": "К сигналу", "signals": "К сигналу",
            "background": "Проверить фон", "intervals": "Проверить интервалы",
            "concentrations": "Рассчитать серию", "stability": "Тренд",
            "profiles": "Параметры измерения…", "inclusions": "К сигналу",
            "roles": "Области", "import": "Импорт", "qa": "QA/QC…",
            "results": "Результаты", "export": "Экспорт"}
_AUTO_HELP = ("«Оставить авто» сохраняет автоматический подбор. При изменении списка эталонов гид попросит проверить его снова. "
              "«Закрепить» записывает текущий список в проект для выбранных проб.")
_REVIEW_HELP = ("«Принять к сведению» отмечает замечание как просмотренное. Пропущенные значения останутся пустыми. "
                "«Пропустить» откладывает проверку.")


def _records(a, i, channel):
    if i is None or not review.sample(a, i):
        return []
    refs = calibration.assigned(a, i, channel)
    lines = []
    for j in refs:
        sample = a.items[j]
        kind = tr("Профиль" if sample["kind"] == "profile" else "Точка")
        lines.append(f"№{j+1}  {sample['name']}  ·  {a.materials.get(j) or '—'}  ·  {kind}")
    return lines


class IssueDialog(Dialog):
    def __init__(self, owner, title, issues):
        super().__init__(owner)
        self.owner, self.snapshot = owner, owner.a
        self.book = owner.guide_decisions if owner.a.items else Decisions()
        self.issues = list(issues)
        self.field = "en" if owner.ui_language == "en" else "text"
        self.intent = None
        self.modified = False
        self.setWindowTitle(tr("Разбор замечаний"))
        self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        self.resize(960, 645)
        box = lay(self, 13, 8, True)
        self.heading = label(title, "heading", True)
        self.heading.setProperty("keepText", True)
        self.total = label("", "sub")
        box.addWidget(row(self.heading, None, self.total))
        self.search = QLineEdit(placeholderText=tr("Найти пробу, канал или причину"))
        self.search.setClearButtonEnabled(True)
        reasons = {}
        for issue in self.issues:
            reasons.setdefault(issue["code"], []).append(issue)
        self.reason = combo({"all": tr("Все причины")})
        self.reason.setAccessibleName(tr("Причина"))
        self.reason.setProperty("keepText", True)
        self.reason.setSizeAdjustPolicy(self.reason.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.reason.setMinimumContentsLength(19)
        for key, group in reasons.items():
            caption = group[0][self.field]
            if key == "auto":
                caption = tr("Автопривязка")
            elif key == "background":
                caption = tr("Фон")
            self.reason.addItem(f"{caption}  ·  {len(group)}", key)
        self.reason.setVisible(len(reasons) > 1)
        self.filter = combo({"all": "Все замечания", **_STATES})
        self.filter.setAccessibleName(tr("Состояние проверки"))
        self.all = button("Выделить все", self.select_all, "bar")
        filters = row(self.search, self.reason, self.filter, self.all)
        filters.layout().setStretch(0, 2)
        filters.layout().setStretch(1, 1)
        box.addWidget(filters)
        self.grid = table([tr(x) for x in ("№", "Измерение", "Канал", "Причина", "Решение")],
                          "guide.issues", (52, 148, 88, 338, 125), (3,))
        self.grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.grid.setColumnHidden(2, not any(t.get("channel") for t in self.issues))
        self.grid.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.grid.setProperty("keepText", True)
        self.grid.setAccessibleName(tr("Замечания по измерениям"))
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setProperty("keepText", True)
        self.detail.setAccessibleName(tr("Подробности проверки"))
        box.addWidget(split("guide.issues", [self.grid, self.detail], [295, 154], vertical=True), 1)
        self.explain = label("", "sub", True)
        self.explain.setProperty("keepText", True)
        self.count = label("", "teal")
        box.addWidget(self.explain)
        self.go = button("", self.navigate, "bar", "right")
        self.go.setProperty("keepText", True)
        self.pin = button("Закрепить", lambda: self.finish("pin"))
        self.pin.setToolTip(tr("Закрепить текущие эталоны только за выделенными пробами"))
        self.plot = button("К сигналу", lambda: self.finish("signal"))
        self.background = button("Проверить фон", lambda: self.finish("background"))
        self.exclude = button("Исключить пробу из расчёта", lambda: self.finish("exclude"))
        self.exclude.setToolTip(tr("Вся проба будет исключена из расчёта серии. Отмена Ctrl+Z."))
        self.restore = button("Вернуть к разбору", lambda: self.mark("open"), "bar", "reset")
        box.addWidget(row(self.count, self.restore, None, self.plot, self.background, self.exclude, self.go, self.pin))
        self.ack = button("", lambda: self.mark("accepted"), "primary", "check")
        self.ack.setProperty("keepText", True)
        self.skip = button("Пропустить", lambda: self.mark("skipped"))
        self.close_button = button("Закрыть", self.reject)
        self.local = label(tr("Решения гида сохраняются на этом компьютере."), "sub", True)
        footer = row(self.local, self.skip, self.ack, self.close_button)
        footer.layout().setStretch(0, 1)
        box.addWidget(footer)
        if not owner.a.items:
            for widget in (self.skip, self.ack, self.local, self.explain):
                widget.hide()
        self.grid.itemSelectionChanged.connect(self.selection)
        self.grid.currentCellChanged.connect(self.selection)
        self.grid.cellDoubleClicked.connect(lambda *_: self.navigate())
        self.filter.currentIndexChanged.connect(self.populate)
        self.reason.currentIndexChanged.connect(self.populate)
        self.search.textChanged.connect(self.populate)
        self.populate()

    def sample(self, issue):
        i = issue["index"]
        return self.snapshot.items[i]["name"] if i is not None else "—"

    def populate(self, *_):
        query, mode = self.search.text().casefold().strip(), self.filter.currentData()
        reason = self.reason.currentData()
        self.reason.setToolTip(self.reason.currentText())
        self.visible = []
        counts = dict.fromkeys(_STATES, 0)
        for issue in self.issues:
            if reason != "all" and reason != issue["code"]:
                continue
            status = self.book.state(issue)
            i, c = issue["index"], issue.get("channel")
            fields = (str(i+1) if i is not None else "—", self.sample(issue), isotope(c) or "—",
                      issue[self.field], tr(_STATES[status]))
            if query and query not in (" ".join(fields) + " " + (c or "")).casefold():
                continue
            counts[status] += 1
            if mode == "all" or status == mode:
                self.visible.append((issue, fields, status))
        order = {k: i for i, k in enumerate(_STATES)}
        self.visible.sort(key=lambda t: order[t[2]])
        self.total.setText("   ·   ".join(f"{tr(_STATES[k])}  {n}" for k, n in counts.items()))
        with QSignalBlocker(self.grid):
            self.grid.clearSelection()
            self.grid.setRowCount(len(self.visible))
            symbols = {key: icon(key) for key in ("pending", "check", "warning", "error")}
            for j, (issue, fields, status) in enumerate(self.visible):
                for k, text in enumerate(fields):
                    item = QTableWidgetItem(text)
                    item.setToolTip(text)
                    if k == 4:
                        symbol = {"skipped": "pending", "accepted": "check"}.get(status)
                        item.setIcon(symbols[symbol or ("error" if issue["state"] == "missing" else "warning")])
                    self.grid.setItem(j, k, item)
            if self.visible:
                select_rows(self.grid, [0])
                self.grid.scrollToTop()
        self.selection()

    def select_all(self):
        if self.visible:
            self.grid.selectAll()

    def selected(self):
        rows = sorted(p.row() for p in self.grid.selectionModel().selectedRows())
        return [self.visible[r][0] for r in rows]

    def selection(self, *_):
        chosen = self.selected()
        self.count.setText(tr("Выбрано") + f"  {len(chosen)} / {len(self.visible)}")
        self.all.setEnabled(bool(self.visible))
        auto = bool(chosen) and all(t["code"] == "auto" for t in chosen)
        mixed = not auto and any(t["code"] == "auto" for t in chosen)
        self.ack.setText(tr("Оставить авто" if auto else "Принять к сведению"))
        self.ack.setEnabled(not mixed and any(self.book.state(t) != "accepted" for t in chosen))
        self.skip.setEnabled(any(self.book.state(t) != "skipped" for t in chosen))
        self.restore.setVisible(any(self.book.state(t) != "open" for t in chosen))
        self.pin.setVisible(auto)
        self.plot.setVisible(False)
        self.background.setVisible(len(chosen) == 1 and chosen[0]["code"] == "below_background")
        self.exclude.setVisible(len(chosen) == 1 and chosen[0]["code"] in ("no_analyte_signal", "is_signal")
                                and chosen[0]["index"] is not None
                                and review.sample(self.snapshot, chosen[0]["index"]))
        self.go.setVisible(bool(chosen))
        self.explain.setText(tr(_AUTO_HELP if auto else "Выберите автопривязку отдельно от других замечаний." if mixed else _REVIEW_HELP))
        if not chosen:
            self.detail.setPlainText(tr("Нет замечаний по выбранному фильтру."))
            return
        issue = chosen[0]
        target = issue["target"]
        self.go.setText(tr("Выбрать вручную…" if auto else _ACTIONS[target]))
        self.go.setEnabled(auto or len(chosen) == 1)
        i, c = issue["index"], issue.get("channel")
        self.plot.setVisible(len(chosen) == 1 and i is not None and target not in ("signal", "signals", "inclusions"))
        if len(chosen) > 1:
            lines = [tr("Действие применяется ко всем выделенным строкам.")]
            if auto:
                groups = {}
                for t in chosen:
                    j = t["index"]
                    groups.setdefault(tuple(calibration.assigned(self.snapshot, j)), []).append(j)
                for ids in groups.values():
                    lines.extend(["", tr("Пробы") + "  " + ", ".join(f"№{j+1}" for j in ids)])
                    lines.extend(_records(self.snapshot, ids[0], None))
            else:
                lines += [f"{self.sample(t)}  {isotope(t.get('channel')) or ''}  ·  {t[self.field]}" for t in chosen]
        else:
            lines = [issue[self.field]]
            if i is not None:
                title = f"№{i+1}  {self.sample(issue)}"
                lines.insert(0, title + ("  ·  " + isotope(c) if c else ""))
                batch = getattr(self.snapshot, "_rows", None)
                cached = self.owner.rows if self.owner.index == i else batch[i] if batch is not None else {}
                if c and c in cached:
                    values = cached[c]
                    lines.append("    ·    ".join(tr(text) + "  " + shown(values.get(k), 6)
                                                 for text, k in (("Фон, CPS", "bg"), ("Чистый, CPS", "net"))))
                refs = _records(self.snapshot, i, c)
                if refs:
                    lines.extend([tr("Внешние эталоны") + f"  ·  {len(refs)}", *refs])
        self.detail.setPlainText("\n".join(lines))

    def mark(self, state):
        chosen = self.selected()
        if not chosen or self.snapshot is not self.owner.a or not self.owner.a.items:
            return
        self.book.mark(chosen, state)
        _write("guide/v1/" + self.owner._digest, self.book.data)
        self.modified = True
        self.populate()

    def navigate(self):
        if not self.go.isEnabled():
            return
        chosen = self.selected()
        if chosen:
            self.finish("manual" if chosen[0]["code"] == "auto" else chosen[0]["target"])

    def finish(self, action):
        chosen = self.selected()
        if not chosen or self.snapshot is not self.owner.a:
            return
        self.intent = action, chosen
        self.accept()


def _open(w, action, issues):
    i = issues[0]["index"]
    channel = issues[0].get("channel")
    indices = list(dict.fromkeys(t["index"] for t in issues if t["index"] is not None))
    if action == "exclude":
        if len(indices) == 1 and review.sample(w.a, i):
            w.include_regions(indices, False)
        return
    if action == "pin":
        # Explicit project operation. Keep manual and element-specific links.
        available = set(review.automatic(w.a))
        assignments = {j: calibration.assigned(w.a, j) for j in indices if j in available}
        if assignments:
            def assign(_, settings):
                for j, refs in assignments.items():
                    settings["items"][j].setdefault("reference_ids", list(refs))
            w.apply(assign)
        return
    if action == "manual":
        w.bind_standards(indices)
        return
    if action == "import":
        w.import_dialog()
        return
    if i is not None:
        if action in ("signal", "signals", "inclusions", "background", "intervals"):
            w.plots.leave_gallery()
            w.open_measurement(i, channel)
            w.heatmap.setChecked(False)
            if action == "intervals":
                w.inspector.setCurrentIndex(0)
        else:
            w.select_region(i)
    if action == "background":
        from .local_background_dialog import open_background
        open_background(w, channel=channel)
    elif action == "roles":
        w.regions_b.setChecked(True)
    elif action in ("external", "internal"):
        w.calibration(tab=int(action == "internal"))
    elif action == "method":
        w.open_protocol(indices or None)
    elif action == "stability":
        w.tabs.setCurrentIndex(2)
        if channel and w.trend_channel.findData(channel) >= 0:
            w.trend_channel.setCurrentIndex(w.trend_channel.findData(channel))
    elif action == "profiles":
        w.parameters()
    elif action in ("results", "concentrations"):
        w.results_panel.set_view("ppm")
        w.show_results()
    elif action == "qa":
        w.qa_action.trigger()
    elif action == "export":
        w.export_menu.popup(w.exports.mapToGlobal(w.exports.rect().bottomLeft()))


def show_issues(owner, title, issues):
    if not issues:
        return
    dialog = IssueDialog(owner, title, issues)
    try:
        dialog.exec()
        if owner.a is not dialog.snapshot:
            return
        if dialog.modified:
            owner.sync_review()
            if owner.guide:
                owner.guide.schedule()
        if dialog.intent:
            _open(owner, *dialog.intent)
    finally:
        dialog.deleteLater()
