"""Series reports for PlotBook and worksheet selection for Origin."""
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QSizeF, QTimer
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QCheckBox, QFileDialog, QGridLayout, QProgressBar, QWidget

from laicp import folders, origin_export, units
from .controls import button, combo, frame, label, lay, row
from laicp.file_io import export_stem, write_file
from .dialogs import Dialog, settings
from laicp.language import tr


_FORMATS = {"opj": "OPJ · для прежних версий Origin", "opju": "OPJU · Origin 2018 и новее",
            "book": "OPJU · книга через OrgLab", "ascii": "TXT · таблицы для импорта в Origin"}
_HELP = {
    "opj": "Книга с данными через OrgLab. В старом формате возможны ограничения кодировки. "
           "Рисунки можно добавить отдельными файлами.",
    "opju": "Для записи нужен Origin в Windows. Листы с кривыми получат редактируемые графики.",
    "book": "Книга без запуска Origin. Нужна совместимая OrgLab. Рисунки сохраняются отдельно.",
    "ascii": "Для работы без Origin. Таблицы TXT в ZIP с названиями столбцов, единицами и комментариями.",
}
available = origin_export.available


def _render(svg, kind):
    from .publication import _render_to
    renderer = QSvgRenderer(svg)
    view = renderer.viewBoxF()
    if not renderer.isValid() or view.width() <= 0 or view.height() <= 0:
        raise ValueError("Не удалось отобразить рисунок.")
    output = QBuffer()
    output.open(QIODevice.OpenModeFlag.WriteOnly)
    _render_to(output, renderer, QSizeF(180, 180 * view.height() / view.width()), kind, dpi=300)
    return bytes(output.data())


class OriginDialog(Dialog):
    def __init__(self, owner, rows=None, *, snapshot=None, parent=None, plotbook=False):
        layout_key = "plotbook.report" if plotbook else "origin.graph" if snapshot is not None else "origin" if rows is None else "origin.table"
        super().__init__(parent or (owner if rows is None else owner.results_dialog), layout_key=layout_key)
        self.owner, self.rows, self.snapshot = owner, rows, snapshot
        self.plotbook = plotbook
        self.a, self.index, self.unit = owner.a, owner.index, owner.unit
        self.job = None
        en = owner.ui_language == "en"
        self.setWindowTitle(("PlotBook report" if en else "Отчёт PlotBook") if plotbook else "Экспорт в OriginPro")
        self.resize(575, 366 if plotbook else 478 if rows is None and snapshot is None else 248)
        main = lay(self, 15, 10, True)
        self.controls = QWidget()
        col = lay(self.controls, 0, 10, True)
        main.addWidget(self.controls)
        col.addWidget(label(self.a.settings["name"] + "  ·  " + tr(units.title(self.unit)), "heading", True))
        if plotbook:
            from laicp import plotbook_export as pb
        else:
            supported = available()
            format_names = _FORMATS if snapshot is None else {k: _FORMATS[k] for k in ("opju", "ascii")}
            default = settings().value("origin/format") if snapshot is None else "opju"
            if default not in supported or default not in format_names:
                default = next(key for key in format_names if key in supported)
            self.kind = combo(format_names, default)
            for key in format_names.keys() - supported:
                option = self.kind.model().item(self.kind.findData(key))
                option.setEnabled(False)
                option.setText(tr(_FORMATS[key]) + "  ·  " + tr("Нужна OrgLab 9" if key != "opju" else "Нужен Origin"))
            col.addWidget(row(label("Формат"), self.kind))
        self.info = label("", "sub", True)
        col.addWidget(self.info)
        self.modes, self.formats = {}, {}
        if plotbook:
            self.template = combo({k: texts[en] for k,texts in pb.TEMPLATES.items()}, "full")
            self.channels = combo({"all": "Все каналы", "shown": "Видимые каналы"})
            col.addWidget(row(self.template, self.channels))
            self.report_font = combo({k: texts[en] for k,texts in pb.REPORT_FONTS.items()}, pb.FONT)
            col.addWidget(row(label("Font" if en else "Шрифт"), self.report_font))
            self.template.currentIndexChanged.connect(self.update_options)
            col.addWidget(label("Saves a new file for each export. Raw data stays in Ablate." if en else
                                "Каждый экспорт создаёт новую версию отчёта. Исходные сигналы остаются в Ablate.", "sub", True))
        elif snapshot is not None:
            col.addWidget(label("Текущий график и его числовые ряды" if owner.ui_language != "en"
                                else "Current graph and its numerical series", "heading"))
        elif rows is None:
            self.scope = combo({"current": "Текущее измерение", "all": "Все измерения"})
            self.channels = combo({"shown": "Видимые каналы", "all": "Все каналы"})
            col.addWidget(row(self.scope, self.channels, None, button("Выбрать всё", self.select_all)))
            card = frame()
            grid = QGridLayout(card)
            initial = {0: "series", 1: owner.mode.currentData(), 2: "results"}.get(owner.tabs.currentIndex())
            if initial not in origin_export.enabled_modes(self.a, self.index, False) or owner.blank:
                initial = "raw"
            for j, (key, titles) in enumerate(origin_export.MODES.items()):
                box = self.modes[key] = QCheckBox(titles[0])
                grid.addWidget(box, j//2, j%2)
                box.setChecked(key == initial)
                box.toggled.connect(self.update_options)
            col.addWidget(card)
            col.addWidget(label("Сигналы сохраняются со всеми отсчётами. Ряд и результаты относятся ко всей серии. "
                                "Для профиля нужна скорость сканирования.", "sub", True))
            drawings = row(label("Построить рисунки", "heading"))
            for key, title in (("svg", "SVG"), ("pdf", "PDF"), ("png", "PNG · 300 dpi")):
                box = self.formats[key] = QCheckBox(title)
                drawings.layout().addWidget(box)
                box.toggled.connect(self.update_options)
            drawings.layout().addStretch()
            col.addWidget(drawings)
            col.addWidget(label("Сводка с пропущенными листами и причинами появится на листе Skipped.", "sub", True))
            self.scope.currentIndexChanged.connect(self.update_options)
        else:
            col.addWidget(label("Текущий лист результатов", "heading"))
        if plotbook:
            self.open_after = QCheckBox(pb.OPEN[owner.ui_language == "en"])
            col.addWidget(self.open_after)
        else:
            self.kind.currentIndexChanged.connect(self.update_options)
        main.addStretch()
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        main.addWidget(self.progress)
        self.note = label("", "sub", True)
        main.addWidget(self.note)
        self.save = button("Экспорт…", self.choose, "primary", "download")
        main.addWidget(row(None, button("Отмена", self.reject), self.save))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.finish)
        self.update_options()

    def select_all(self):
        self.scope.setCurrentIndex(1)
        self.channels.setCurrentIndex(1)
        for box in self.modes.values():
            if box.isEnabled():
                box.setChecked(True)

    def checked(self, boxes):
        return [k for k, box in boxes.items() if box.isChecked() and box.isEnabled()]

    def update_options(self):
        kind = "pbf" if self.plotbook else self.kind.currentData()
        if self.plotbook:
            from laicp import plotbook_export as pb
            self.info.setText(pb.HELP[self.template.currentData()][self.owner.ui_language == "en"])
            self.note.setText("PlotBook · .pbf")
            return
        elif self.snapshot is not None and kind == "ascii":
            self.info.setText("ZIP с рисунком SVG и данными TXT" if self.owner.ui_language != "en"
                              else "ZIP with SVG figure and TXT data")
        else:
            self.info.setText(tr(_HELP[kind]))
        if self.rows is None and self.snapshot is None:
            enabled = origin_export.enabled_modes(self.a, self.index, self.scope.currentData() == "all")
            for key, box in self.modes.items():
                box.setEnabled(key in enabled)
        formats = self.checked(self.formats)
        self.save.setEnabled(self.rows is not None or self.snapshot is not None or bool(self.checked(self.modes)))
        self.note.setText(tr("Проект и рисунки сохранятся вместе в ZIP.") if formats and kind != "ascii"
                          else tr("Файл") + " · " + origin_export.suffix(kind, formats))

    def choose(self):
        from laicp.origin_export import suffix
        if self.job or not self.owner.confirm_export():
            return
        kind = "pbf" if self.plotbook else self.kind.currentData()
        formats = self.checked(self.formats)
        ext = ".pbf" if self.plotbook else suffix(kind, formats)
        clean = export_stem(self.a.settings["name"], self.a.raw.get("demo"))
        folder = folders.last("export")
        if self.plotbook:
            from laicp import plotbook_export as pb
            proposed = pb.suggestion(folder, clean)
            path, _ = QFileDialog.getSaveFileName(self, "PlotBook", str(proposed), "PlotBook (*.pbf)",
                                                  options=QFileDialog.Option.DontConfirmOverwrite)
        else:
            path, _ = QFileDialog.getSaveFileName(self, tr("Экспорт в OriginPro"),
                                                  str(folder / (clean + "-Origin" + ext)), f"Origin (*{ext})")
        if not path:
            return
        self.dest = Path(path)
        if self.dest.suffix.lower() != ext:
            self.dest = Path(path + ext)
            if self.dest.exists() and not self.plotbook:
                self.note.setText(tr("Файл уже существует. Выберите полное имя с расширением."))
                return
        if self.a is not self.owner.a:
            self.note.setText(tr("Проект изменился. Повторите экспорт."))
            return
        self.status = self.owner.result_label()
        options = dict(label=self.status, unit=self.unit)
        if self.rows is None and self.snapshot is None:
            if self.channels.currentData() == "all":
                channels = None if self.plotbook else list(self.owner.colors)
            else:
                channels = [c for c in self.owner.chart_keys if c not in self.owner.hidden]
            if self.plotbook:
                options.update(template=self.template.currentData(), channels=channels,
                               font=self.report_font.currentData())
            else:
                options.update(modes=self.checked(self.modes), channels=channels,
                               all_measurements=self.scope.currentData() == "all")
        if self.plotbook:
            try:
                self.dest = pb.destination(self.dest)
                build = pb.task(self.a, self.owner.session.history, self.dest, self.index, options)
            except (ValueError, OSError) as exc:
                self.note.setText(str(exc))
                return
        self.controls.setEnabled(False)
        self.save.setEnabled(False)
        self.note.setText(self.dest.name if self.plotbook else tr("Подготовка данных для Origin…"))
        self.progress.show()
        if self.plotbook:
            self.job = origin_export.exports.submit(build)
        elif self.snapshot is None:
            analysis = self.a.fork(self.a.settings) if self.rows is None else None
            self.job = origin_export.exports.submit(origin_export.prepare, analysis, self.index,
                                                    options, kind, formats, self.rows, _render)
        else:
            self.job = origin_export.exports.submit(origin_export.graph, self.snapshot, kind)
        self.timer.start(100)

    def finish(self):
        if not self.job.done():
            return
        self.timer.stop()
        self.progress.hide()
        task, self.job = self.job, None
        try:
            data = task.result()
            if self.a is not self.owner.a or self.owner.result_label() != self.status:
                if self.plotbook:
                    data.close()
                raise ValueError("Проект изменился. Повторите экспорт.")
            if self.plotbook:
                from laicp.plotbook_export import save
                save(self.dest, data)
            else:
                write_file(self.dest, data)
        except Exception as exc:
            self.controls.setEnabled(True)
            self.save.setEnabled(True)
            hint = "" if self.plotbook or self.kind.currentData() == "ascii" else tr("Можно выбрать TXT для импорта без Origin.") + "\n"
            self.note.setText(hint + tr(str(exc))[:500])
            return
        if not self.plotbook:
            settings().setValue("origin/format", self.kind.currentData())
        folders.remember("export", self.dest)
        message = tr("Сохранено")
        if self.plotbook and self.open_after.isChecked():
            from laicp import plotbook_export as pb
            if not pb.open_saved(self.dest):
                message = pb.SAVED_ONLY[self.owner.ui_language == "en"]
        self.owner.message(message + " · " + str(self.dest))
        self.accept()

    def reject(self):
        self.timer.stop()
        if self.job:
            if self.plotbook:
                from laicp.plotbook_export import discard_job
                self.job.add_done_callback(discard_job)
            self.job.cancel()
        super().reject()


def open_export(owner, rows=None, *, plotbook=False):
    dialog = OriginDialog(owner, rows, plotbook=plotbook)
    dialog.exec()
    dialog.deleteLater()


def open_graph(owner, snapshot, parent=None):
    dialog = OriginDialog(owner, snapshot=snapshot, parent=parent)
    dialog.exec()
    dialog.deleteLater()
