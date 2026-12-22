"""Review one series protocol before publishing a single project revision."""
from concurrent.futures import CancelledError
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event

from PySide6.QtCore import QAbstractTableModel, QIODevice, QModelIndex, QSaveFile, QTimer, Qt
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QFormLayout,
                               QLineEdit, QProgressBar, QScrollArea, QTableView, QTabWidget, QWidget)

from .dialogs import Dialog
from laicp import calibration, extensions, folders, protocol, units, method, review, notation
from .method_editor import IntegrationRules, MaterialRules
from .limits_editor import LimitsEditor
from .required_editor import RequiredEditor
from laicp.ui_review import missing_channel
from laicp.reduction import MODES
from .controls import button, combo, frame, label, lay, row, shown
from .core_dialog import _WORKER
from laicp.language import tr
from .columns import columns
from .panels import split
from .style import isotope
from laicp.series import COUNT_POOLS, DEFAULT_COUNT_POOL, DEFAULT_DESPIKE_THRESHOLD, DESPIKE_THRESHOLDS


_MODELS = {"keep": "Без изменений", "local": "Локальный фон", "linear": "Линейный по окну",
           "series": "Между окнами одного типа", "robust": "Устойчивый по серии",
           "poisson": "Редкий счёт"}
_JSON = "JSON (*.json)"


class _Rows(QAbstractTableModel):
    headers = ("Измерение", "Канал", "Фон, CPS", "Чистый, CPS", "ppm", "Замены", "Проверка")

    def __init__(self, result, unit="ppm"):
        super().__init__()
        self.unit = unit
        self.headers = (*self.headers[:4], units.title(unit), *self.headers[5:], "Фон, с", "Сигнал, с", "Внешний эталон")
        self.result = result
        self.chosen = set(result.indices)
        self.coverage = {}
        a = self.proposed = result.original.fork(result.settings)
        if a.references or a.settings.get("required_analytes"):
            grouped = {}
            for i, channel, _, new in result.rows:
                if i in self.chosen and review.sample(a, i):
                    grouped.setdefault(i, {})[channel] = new
            self.coverage = {i: review.coverage(a, i, rows) for i, rows in grouped.items()}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.result.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, section, orientation, role):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return tr(self.headers[section])

    def data(self, index, role):
        if not index.isValid() or role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return
        i, channel, old, new = self.result.rows[index.row()]
        item = self.result.settings["items"][i]
        col = index.column()
        if col == 0:
            return f'{i+1} · {item["name"]}'
        if col == 1:
            return isotope(channel)
        if col in (7, 8):
            zone = "bg" if col == 7 else "signal"
            a = self.result.original
            def span(entry):
                return "–".join(shown(t) for t in method.bounds(a, i, entry)[zone])
            before, after = span(a.items[i]), span(item)
            return before if before == after else before + " → " + after
        if col == 9:
            def refs(a):
                if i in a.references:
                    return a.materials.get(i) or "—"
                if not review.sample(a, i):
                    return "—"
                ids = calibration.assigned(a, i, channel)
                return ", ".join(f"№{j+1} {a.materials[j]}".rstrip() for j in ids) or "—"
            before, after = refs(self.result.original), refs(self.proposed)
            return before if before == after else before + " → " + after
        if col == 6:
            notes = []
            detail = self.coverage.get(i)
            if detail and channel in detail["required"]:
                notes.append(tr("Без расчёта" if channel in detail["missing"] else "Требуется"))
            if i not in self.chosen:
                notes.append(tr("Зависимое"))
            if item["auto"]:
                notes.append(tr("Интервалы не подтверждены"))
            if new.get("status"):
                notes.append(tr(new["status"]))
            return " · ".join(notes) or "—"
        key = ("bg", "net", "ppm", "replaced")[col-2]
        a, b = old.get(key), new.get(key)
        if key == "ppm":
            a, b = units.convert(a, self.unit), units.convert(b, self.unit)
        return shown(a) if a == b else f"{shown(a)} → {shown(b)}"


class ProtocolDialog(Dialog):
    def __init__(self, owner, indices=None):
        super().__init__(owner)
        self.owner = owner
        self.a = owner.session.analysis
        self.indices = None if indices is None else tuple(indices)
        self.future = self.result = self._model = None
        self.plugins = {}
        self.unit = getattr(owner, "unit", "ppm")
        self.pinned = {}
        self.loading = True
        self.setWindowTitle("Методика серии")
        screen = self.screen().availableGeometry()
        self.resize(min(1390, screen.width()-35), min(770, screen.height()-65))
        main = lay(self, 15, 10, True)
        self.settings = QWidget()
        body = lay(self.settings, 0, 10, True)
        main.addWidget(self.settings, 1)
        self.name = QLineEdit()
        self.name.setMaxLength(160)
        self.revision = QLineEdit("1")
        self.revision.setMaxLength(32)
        self.revision.setMaximumWidth(85)
        scopes = {"series": "Все включённые"}
        if indices is not None:
            scopes["selection"] = "Выбранные измерения"
        self.scope = combo(scopes, "selection" if indices is not None else "series")
        body.addWidget(row(label("Методика", "heading"), self.name, label("Редакция"), self.revision, self.scope,
                           button("Загрузить JSON…", self.load_file), button("Сохранить JSON…", self.save_file)))
        card = frame()
        left = lay(card, 13, 9, True)
        left.addWidget(label("1   Обработка каналов", "heading"))
        form = QFormLayout()
        left.addLayout(form)
        self.despike = combo({"keep": "Без изменений", "off": "Без фильтра", "hampel": "Хампель"})
        self.threshold = combo({n: str(n) for n in DESPIKE_THRESHOLDS}, 5)
        self.background = combo({"keep": "Без изменений", "mean": "Среднее", "median": "Медиана",
                                 "off": "Без вычитания"})
        self.model = combo(_MODELS)
        self.pool = combo({n: str(n) if n else "Вся серия" for n in COUNT_POOLS}, DEFAULT_COUNT_POOL)
        form.addRow("Выбросы", self.despike)
        form.addRow("Порог Хампеля", self.threshold)
        form.addRow("Фон в окне", self.background)
        form.addRow("Модель серии", self.model)
        form.addRow("Окон счёта", self.pool)
        self.reduction = combo({"keep": "Без изменений", **MODES})
        form.addRow("Нормализация", self.reduction)
        left.addWidget(label("Среднее и медиана отношений используют общие отсчёты с положительным ВС. "
                             "Один способ для проб и эталонов.", "sub", True))
        self.manager = extensions.controller()
        for name in self.manager.center.inventory():
            if name in self.manager.host.scientific and self.manager.host.scientific[name].url:
                continue
            for stage in protocol.STAGES:
                if all(self.manager.center.allowed(name, f)
                       for f in self.manager.schema["methods"][stage]["requires"]):
                    pin = self.manager.host.pins[name]
                    self.add_plugin(stage, dict(id=name, version=pin.version, sha256=pin.sha256))
        left.addWidget(button("Подставить выбранные плагины", self.choose_defaults, "flat"))
        left.addWidget(label("2   Чувствительность по повторам", "heading"))
        groups = protocol.groups(self.a)
        self.sensitivity = {}
        sensitivity_form = QFormLayout()
        left.addLayout(sensitivity_form)
        for key, title in (("spot", "Точки"), ("profile", "Профили")):
            box = combo({"keep": "Без изменений", "off": "Отключить"})
            for name, count in groups[key].items():
                if count >= 2:
                    box.addItem(f"{name} · {count}", "material:" + name)
            self.sensitivity[key] = box
            sensitivity_form.addRow(title, box)
        self.confirm = QCheckBox("Подтверждаю соответствие материалов")
        left.addWidget(self.confirm)
        left.addWidget(label("Модель серии и поправка чувствительности общие. "
                             "Плагин фона задаёт постоянный уровень вместо модели.", "sub", True))
        left.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(card)
        scroll.setMinimumWidth(192)
        self.tabs = QTabWidget()
        self.tabs.setMinimumWidth(245)
        self.tabs.addTab(scroll, tr("Обработка"))
        self.windows = IntegrationRules(self.a)
        window_scroll = QScrollArea()
        window_scroll.setWidgetResizable(True)
        window_scroll.setWidget(self.windows)
        self.tabs.addTab(window_scroll, tr("Интервалы"))
        self.materials = MaterialRules(self.a)
        self.tabs.addTab(self.materials, tr("Эталоны"))
        page = QWidget()
        limits = lay(page, 8, 8, True)
        self.use_limits = QCheckBox("Заменить пределы для всей серии")
        self.limits = LimitsEditor(self.a, self.unit)
        limits.addWidget(self.use_limits)
        limits.addWidget(self.limits, 1)
        self.tabs.addTab(page, tr("Пределы"))
        self.required = RequiredEditor(self.a)
        self.tabs.addTab(self.required, tr("Аналиты"))
        for editor in (self.windows, self.materials, self.limits, self.required):
            editor.changed.connect(self.invalidate)
        self.use_limits.toggled.connect(self.invalidate)
        right = lay(vertical=True, spacing=8)
        right.addWidget(label("Контроль изменений", "heading"))
        self.summary = label("", "sub", True)
        right.addWidget(self.summary)
        self.table = QTableView()
        self.table.setMinimumWidth(240)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        right.addWidget(self.table, 1)
        right.addWidget(label("До → после. Одно число означает, что значение не меняется. "
                              "При изменении эталона возможен пересчёт других проб.", "sub", True))
        body.addWidget(split("protocol.main", [self.tabs, right], [490, 840], stretch=1), 1)
        links = row(label("Связанные шаги", "heading"))
        for text, method in (("Интервалы…", "integration"), ("Стандарты…", "calibration"),
                             ("Привязка…", "bind_standards"), ("Дрейф…", "drift"), ("QA/QC…", "open_dashboard")):
            links.layout().addWidget(button(text, lambda m=method: self.next_step(m), "flat",
                                            hint="Закрыть протокол без применения и перейти к этому шагу."))
        links.layout().addStretch()
        body.addWidget(links)
        self.progress = QProgressBar()
        self.progress.hide()
        main.addWidget(self.progress)
        self.note = label("", "sub", True)
        main.addWidget(self.note)
        self.run_button = button("Рассчитать предпросмотр", self.start)
        self.apply_button = button("Применить методику", self.commit, "primary")
        main.addWidget(row(self.run_button, None, button("Отмена", self.reject), self.apply_button))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        for box in (self.scope, self.despike, self.threshold, self.background, self.model, self.pool, self.reduction,
                    *self.sensitivity.values()):
            box.currentIndexChanged.connect(self.invalidate)
            box.setMinimumContentsLength(12)
            box.setSizeAdjustPolicy(box.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.name.textChanged.connect(self.invalidate)
        self.revision.textChanged.connect(self.invalidate)
        self.confirm.toggled.connect(self.invalidate)
        for box in self.sensitivity.values():
            box.currentIndexChanged.connect(lambda: self.confirm.setChecked(False))
        saved = self.a.settings.get("protocol")
        doc = saved["template"] if saved else protocol.template()
        if not saved:
            doc["name"] = tr("Методика серии")
        if not saved and indices is None:
            doc["reduction"] = self.a.reduction
            doc["required_analytes"] = self.a.settings.get("required_analytes", [])
            if self.a.settings.get("limits"):
                doc["limits"] = self.a.settings["limits"]
            drift = self.a.settings.get("drift", {})
            doc["sensitivity"] = {k: drift[k] for k in self.sensitivity if drift.get(k)}
            doc["model"] = drift.get("background", "local")
            doc["pool"] = drift.get("pool", DEFAULT_COUNT_POOL)
            items = [self.a.items[i] for i in protocol.targets(self.a)]
            if items and not any(s.get("extensions") for s in items):
                backgrounds = {s.get("background", "mean") for s in items}
                if len(backgrounds) == 1:
                    doc["background"] = {"mode": backgrounds.pop()}
                thresholds = {s.get("despike_threshold", DEFAULT_DESPIKE_THRESHOLD) if s.get("despike")
                              else 0 for s in items}
                if len(thresholds) == 1:
                    n = thresholds.pop()
                    doc["despike"] = dict(mode="hampel", threshold=n) if n else dict(mode="off")
        self.set_document(doc)

    def choose_defaults(self):
        from laicp.pipeline import defaults
        chosen = defaults(self.manager)
        if not chosen:
            self.note.setText(tr("Выберите исполнителей в настройках обработки."))
            return
        for stage, name in chosen.items():
            box = getattr(self, stage)
            key = next((code for code, pin in self.plugins.items()
                        if pin["id"] == name and box.findData(code) >= 0), None)
            if not key:
                self.note.setText(tr("Плагин недоступен для этой методики") + " · " + name)
                return
            self.pinned.pop((stage, key), None)
            box.setCurrentIndex(box.findData(key))
        self.invalidate()

    def add_plugin(self, stage, pin, missing=False):
        code = f'plugin:{pin["id"]}:{pin["version"]}:{pin["sha256"]}'
        box = getattr(self, stage)
        if box.findData(code) < 0:
            text = f'{pin["id"]} · {pin["version"]}'
            box.addItem((tr("Недоступен") + " · " if missing else "") + text, code)
            box.setItemData(box.count()-1, pin["sha256"], Qt.ItemDataRole.ToolTipRole)
            self.plugins[code] = pin
        return code

    def set_document(self, doc):
        self.loading = True
        self.pinned = {}
        self.name.setText(doc["name"])
        self.windows.populate(doc.get("windows", {}))
        self.materials.populate(doc.get("materials", {}))
        self.use_limits.setChecked("limits" in doc)
        self.limits.set_limits(doc.get("limits", self.a.settings.get("limits", {})))
        self.required.set_required(doc.get("required_analytes"))
        self.reduction.setCurrentIndex(self.reduction.findData(doc.get("reduction", "keep")))
        self.revision.setText(doc.get("revision", "1"))
        for stage in protocol.STAGES:
            spec = doc[stage]
            code = self.add_plugin(stage, spec["plugin"], True) if "plugin" in spec else spec["mode"]
            box = getattr(self, stage)
            if "parameters" in spec:
                self.pinned[stage, code] = spec["parameters"]
            box.setCurrentIndex(box.findData(code))
        self.threshold.setCurrentIndex(self.threshold.findData(doc["despike"].get("threshold", 5)))
        self.model.setCurrentIndex(self.model.findData(doc["model"]))
        self.pool.setCurrentIndex(self.pool.findData(doc["pool"]))
        for kind, box in self.sensitivity.items():
            name = doc["sensitivity"].get(kind)
            code = "keep" if name is None else "material:" + name if name else "off"
            if box.findData(code) < 0:
                box.addItem(tr("Нет повторов") + " · " + name, code)
            box.setCurrentIndex(box.findData(code))
        self.confirm.setChecked(False)
        self.loading = False
        self.invalidate()

    def document(self):
        doc = protocol.template()
        doc.update(name=self.name.text().strip(), revision=self.revision.text().strip(),
                   model=self.model.currentData(), pool=self.pool.currentData())
        for stage in protocol.STAGES:
            code = getattr(self, stage).currentData()
            doc[stage] = dict(mode="plugin", plugin=self.plugins[code]) if code in self.plugins else dict(mode=code)
            if code in self.plugins:
                obj = self.manager.host.scientific.get(self.plugins[code]["id"])
                if (stage, code) in self.pinned:
                    doc[stage]["parameters"] = self.pinned[stage, code]
                elif obj is not None:
                    doc[stage]["parameters"] = self.manager.host.store.parameters(obj)
        if self.reduction.currentData() != "keep":
            doc["reduction"] = self.reduction.currentData()
        if self.use_limits.isChecked():
            try:
                doc["limits"] = self.limits.limits()
            except ValueError as exc:
                raise ValueError(notation.channels(str(exc))) from exc
        required = self.required.required()
        if required is not None:
            doc["required_analytes"] = required
        for key, editor in (("windows", self.windows), ("materials", self.materials)):
            if rules := editor.rules():
                doc[key] = rules
        if doc["despike"]["mode"] == "hampel":
            doc["despike"]["threshold"] = self.threshold.currentData()
        for kind, box in self.sensitivity.items():
            code = box.currentData()
            if code != "keep":
                doc["sensitivity"][kind] = "" if code == "off" else code.removeprefix("material:")
        return doc

    def selection(self):
        return self.indices if self.scope.currentData() == "selection" else None

    def invalidate(self):
        if self.loading:
            return
        self.limits.setEnabled(self.use_limits.isChecked())
        self.result = self._model = None
        self.table.setModel(None)
        self.apply_button.setEnabled(False)
        self.threshold.setEnabled(self.despike.currentData() == "hampel")
        plugin = self.background.currentData() in self.plugins
        self.model.setEnabled(not plugin)
        if plugin and self.model.currentData() != "keep":
            self.model.setCurrentIndex(self.model.findData("keep"))
            return
        self.pool.setEnabled(self.model.currentData() == "poisson")
        try:
            doc = self.document()
            protocol.dumps(doc)
            if (self.selection() is not None and "required_analytes" in doc
                    and doc["required_analytes"] != self.a.settings.get("required_analytes", [])):
                raise ValueError("Список аналитов общий для всей серии. Выберите все измерения.")
        except (ValueError, OSError) as exc:
            self.note.setText(tr(str(exc)))
            self.run_button.setEnabled(False)
            return
        self.confirm.setVisible(any(doc["sensitivity"].values()))
        chosen = protocol.targets(self.a, self.selection())
        scope = self.selection()
        pending = sum(bool(self.a.items[i].get("unmarked"))
                      for i in (range(len(self.a.items)) if scope is None else dict.fromkeys(scope)))
        if not chosen:
            self.summary.setText(tr("Без разметки") + f" · {pending}" if pending else "")
            self.note.setText(tr("Сначала задайте фон и сигнал.") if pending else
                              tr("Выберите включённые образцы или стандарты."))
            self.run_button.setEnabled(False)
            return
        count = sum(len(self.a.trace(i)["channels"]) for i in chosen)
        auto = sum(self.a.items[i]["auto"] for i in chosen)
        implicit = len(set(chosen).intersection(review.automatic(self.a)))
        unmatched = len(set(chosen).intersection(review.automatic(self.a, unmatched=True)))
        calls = count * sum("plugin" in doc[k] for k in protocol.STAGES)
        self.summary.setText(tr("Измерений") + f"  {len(chosen)}   ·   " + tr("Каналов по всем записям")
                             + f"  {count}   ·   " + tr("Не подтверждено") + f"  {auto}\n"
                             + tr("Холостые и исключённые записи пропускаются. Вызовов плагинов") + f"  {calls}"
                             + ("   ·   " + tr("Без разметки") + f"  {pending}" if pending else "")
                             + ("\n" + tr(review.automatic_label(self.a)) + f"  {implicit}" if implicit else "")
                             + ("\n" + tr("Нет эталона того же типа") + f"  {unmatched}" if unmatched else ""))
        self.note.setText(tr("Заданные этапы заменят прежние методы на всех каналах. "
                             "При смене границ численные снимки плагинов перестают действовать."))
        self.run_button.setEnabled(bool(chosen))

    def start(self):
        if self.future:
            return
        self.invalidate()
        if not self.run_button.isEnabled():
            return
        self.cancel = Event()
        self.events = SimpleQueue()
        events = self.events
        self.future = _WORKER.submit(protocol.preview, self.a, self.document(), self.selection(), self.manager,
                                     confirmed=self.confirm.isChecked(), cancel=self.cancel,
                                     progress=lambda n, total: events.put((n, total)))
        self.settings.setEnabled(False)
        self.run_button.setEnabled(False)
        self.progress.setRange(0, 0)
        self.progress.show()
        self.note.setText(tr("Подготовка предпросмотра. Проект не меняется."))
        self.timer.start(60)

    def poll(self):
        try:
            while True:
                done, total = self.events.get_nowait()
                self.progress.setRange(0, total + 1)
                self.progress.setValue(done)
        except Empty:
            pass
        if not self.future.done():
            return
        self.timer.stop()
        job, self.future = self.future, None
        self.progress.hide()
        self.settings.setEnabled(True)
        self.run_button.setEnabled(True)
        try:
            self.result = job.result()
            self._model = _Rows(self.result, self.unit)
            self.table.setModel(self._model)
            columns(self.table, "protocol.method", (142, 64, 128, 128, 125, 78, 184, 176, 176, 170), (6,))
            changed = sum(self.a.items[i] != self.result.settings["items"][i] for i in self.result.indices)
            self.summary.setText(tr("Измерений") + f" · {len(self.result.indices)}    " +
                                 tr("Изменены индивидуальные настройки") + f" · {changed}    " +
                                 tr("Строк") + f" · {len(self.result.rows)}")
            incomplete = [r for r in self._model.coverage.values() if r["state"] in ("partial", "not_calculated")]
            if incomplete:
                missing = list(dict.fromkeys(c for r in incomplete for c in r["missing"]))
                summary = tr("Проб без полного расчёта") + f" · {len(incomplete)}"
                if missing:
                    summary += " · " + ", ".join(map(missing_channel, missing[:10])) + ("…" if len(missing) > 10 else "")
                self.summary.setText(self.summary.text() + "\n" + summary)
            self.note.setText(tr("Проверьте значения. Применение создаёт одну правку, отмена через Ctrl+Z."))
            self.apply_button.setEnabled(True)
        except CancelledError:
            self.invalidate()
        except Exception as exc:
            self.note.setText(tr(str(exc)))

    def commit(self):
        if self.result is None:
            return
        try:
            self.owner.contract.apply_protocol(self.result, self.manager)
        except (ValueError, OSError) as exc:
            self.note.setText(tr(str(exc)))
            return
        self.owner.refresh()
        self.accept()

    def reject(self):
        if self.future:
            self.cancel.set()
            self.future.cancel()
            self.timer.stop()
        super().reject()

    def next_step(self, method):
        owner = self.owner
        self.reject()
        getattr(owner, method)()

    def load_file(self):
        name, _ = QFileDialog.getOpenFileName(self, tr("Загрузить протокол"), str(folders.last("import")), _JSON)
        if name:
            self.invalidate()
            try:
                with Path(name).open("rb") as stream:
                    self.set_document(protocol.loads(stream.read(protocol.LIMIT + 1)))
                folders.remember("import", name)
            except (OSError, ValueError) as exc:
                self.note.setText(tr(str(exc)))

    def save_file(self):
        try:
            data = protocol.dumps(self.document())
            name, _ = QFileDialog.getSaveFileName(self, tr("Сохранить протокол"),
                                                   str(folders.last("export") / "protocol.json"), _JSON)
            if name:
                dest = QSaveFile(name)
                if (not dest.open(QIODevice.OpenModeFlag.WriteOnly) or dest.write(data) != len(data)
                        or not dest.commit()):
                    raise OSError(dest.errorString())
                folders.remember("export", name)
                self.note.setText(tr("Протокол сохранён без исходных данных и привязок измерений."))
        except (OSError, ValueError) as exc:
            self.note.setText(tr(str(exc)))
