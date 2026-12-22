"""Native Qt preview and export of a single immutable analysis revision."""

import json
import re
from pathlib import Path

from PySide6.QtCore import QByteArray, QIODevice, QMarginsF, QRectF, QSaveFile, QSignalBlocker, QSize, QSizeF, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QImage, QPageLayout, QPageSize, QPainter, QPdfWriter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QInputDialog, QLineEdit, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from .dialogs import Dialog, settings
from laicp import folders
from laicp.analysis import Analysis
from .controls import button
from .display_options import export_settings
from laicp.export import SEPARABLE, drawing
from laicp.language import tr
from laicp.notation import channels as channel_labels
from .style import PALETTE, isotope
from laicp.trend_figure import trend_rows
from laicp.trend_metrics import TITLES, choices


_PANELS = {
    "raw": "Исходный сигнал", "net": "Чистый сигнал", "ratio": "Отношение к ВС",
    "ppm": "Профиль, ppm", "spots": "Точки, CPS ± SD", "spots_ppm": "Точки, ppm",
    "fft": "Спектр Фурье", "timeline": "Вся серия во времени", "trend": "Тренд · две панели",
}
_DPI = 600
_STYLE_KEY = "publication/styles/v1"
_STYLE_HELP = ("Стиль сохраняет размер, разрешение, язык подписей, панели и оси. "
               "Заголовок, каналы, данные и параметры расчёта остаются у текущего рисунка.")


def _read_styles():
    """Only UI choices are portable between figures. Never deserialize a drawing spec."""
    data = json.loads(settings().value(_STYLE_KEY, "{}"))
    if not isinstance(data, dict):
        raise ValueError
    for name, spec in data.items():
        if (not name.strip() or len(name) > 80 or not name.isprintable()
                or not isinstance(spec, dict)
                or set(spec) != {"width", "dpi", "language", "panels", "log", "distance", "separate"}
                or spec["width"] not in (85, 120, 180) or spec["dpi"] not in (300, 450, 600)
                or spec["language"] not in ("en", "ru")
                or not all(isinstance(spec[k], bool) for k in ("log", "distance", "separate"))
                or not isinstance(spec["panels"], list) or len(spec["panels"]) != 3
                or any(not isinstance(p, str) or not (p in _PANELS or i and p == "")
                       for i, p in enumerate(spec["panels"]))):
            raise ValueError
    return data


def _paint(painter, renderer, rect):
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    painter.fillRect(rect, Qt.GlobalColor.white)
    renderer.render(painter, rect)


def _pixels(mm, dpi=_DPI):
    return QSize(round(mm.width() * dpi / 25.4), round(mm.height() * dpi / 25.4))


def _render_to(device, renderer, mm, kind, dpi=_DPI):
    if kind == "png":
        size = _pixels(mm, dpi)
        if size.height() > 16000 or size.width() * size.height() > 55_000_000:
            raise ValueError("Для такого длинного рисунка выберите SVG или сократите подписи.")
        target = QImage(size, QImage.Format.Format_RGB32)
        if target.isNull():
            raise ValueError("Недостаточно памяти для PNG. Выберите SVG.")
        target.setDotsPerMeterX(round(dpi / 0.0254))
        target.setDotsPerMeterY(round(dpi / 0.0254))
    elif kind == "pdf":
        target = QPdfWriter(device)
        target.setResolution(_DPI)
        page = QPageSize(mm, QPageSize.Unit.Millimeter, "LA-ICP-MS", QPageSize.SizeMatchPolicy.ExactMatch)
        if not (target.setPageSize(page) and target.setPageMargins(QMarginsF(), QPageLayout.Unit.Millimeter)):
            raise ValueError("Не удалось задать размер страницы PDF.")
    else:
        raise ValueError("Неизвестный формат рисунка.")
    painter = QPainter(target)
    if not painter.isActive():
        raise OSError("Не удалось подготовить рисунок.")
    try:
        _paint(painter, renderer, QRectF(0, 0, target.width(), target.height()))
    finally:
        painter.end()
    if kind == "png" and not target.save(device, "PNG"):
        raise OSError("Не удалось записать PNG.")


class _Preview(QWidget):
    renderer = None
    error = ""
    fit_width = False

    def fit(self, enabled):
        self.fit_width = enabled
        height = 0
        if enabled and self.renderer:
            view = self.renderer.viewBoxF()
            height = round((self.width() - 28) * view.height() / view.width()) + 28
        self.setMinimumHeight(max(0, height))

    def resizeEvent(self, event):
        if event.size().width() != event.oldSize().width():
            self.fit(self.fit_width)
        super().resizeEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.fillRect(self.rect(), Qt.GlobalColor.white)
            area = QRectF(self.rect()).adjusted(14, 14, -14, -14)
            if self.renderer is None:
                painter.setPen(QColor("#973b2e"))
                flags = Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap
                painter.drawText(area, flags, self.error)
                return
            size = self.renderer.viewBoxF().size().scaled(area.size(), Qt.AspectRatioMode.KeepAspectRatio)
            paper = QRectF(0, 0, size.width(), size.height())
            paper.moveCenter(area.center())
            painter.fillRect(paper.adjusted(-1, -1, 1, 1), QColor("#ced6de"))
            _paint(painter, self.renderer, paper)


def _combo(entries, current):
    box = QComboBox()
    for key, label in entries.items():
        box.addItem(label, key)
    box.setCurrentIndex(max(0, box.findData(current)))
    return box


class _TrendPreview:
    """Share one report between the group selector and redraws of this revision."""

    def __init__(self, analysis):
        self.analysis = analysis
        self.report = None

    def __getattr__(self, name):
        return getattr(self.analysis, name)

    def trend_summary(self):
        if self.report is None:
            self.report = self.analysis.trend_summary()
        return self.report


class PublicationDialog(Dialog):
    """Keep the original SVG as the source for preview, PNG and vector PDF."""

    def __init__(self, analysis: Analysis, index: int, channel: str, periods: int,
                 colors: dict[str, str], selected: list[str], mode: str, parent=None):
        super().__init__(parent)
        self.analysis, self.index, self.periods = analysis, index, periods
        self._trend_preview = _TrendPreview(analysis)
        self._trend_context = self._requested_group = None
        self._previous_role = None
        item = analysis.items[index]
        self.setWindowTitle(f'Рисунок для статьи — {item["name"]}')
        self.setMinimumSize(720, 440)
        available = self.screen().availableGeometry()
        self.resize(min(1020, available.width() - 40), min(710, available.height() - 70))
        self.setSizeGripEnabled(True)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self.refresh)

        root = QVBoxLayout(self)
        from .panels import split
        self.preview = _Preview()
        paper = QScrollArea()
        paper.setWidgetResizable(True)
        paper.setFrameShape(QFrame.Shape.NoFrame)
        paper.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        paper.setWidget(self.preview)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setMinimumWidth(225)
        content = QWidget()
        scroll.setWidget(content)
        root.addWidget(split("publication", [paper, scroll], [690, 308]), 1)
        tools = QVBoxLayout(content)
        tools.setContentsMargins(5, 2, 6, 4)
        tools.setSpacing(7)
        style_row = QHBoxLayout()
        self.style_box = QComboBox()
        self.style_box.setProperty("keepText", True)
        self.style_box.setAccessibleName(tr("Стиль рисунка"))
        self.style_box.setToolTip(tr(_STYLE_HELP))
        self.style_box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.style_box.setMinimumContentsLength(7)
        self.apply_style = button("Применить", self.load_style, hint="Применить стиль")
        self.store_style = button("", self.save_style, "tiny", "save", "Сохранить стиль…")
        self.remove_style = button("", self.delete_style, "tiny", "trash", "Удалить стиль")
        style_row.addWidget(self.style_box, 1)
        for control in (self.apply_style, self.store_style, self.remove_style):
            style_row.addWidget(control)
        tools.addWidget(QLabel("Стиль рисунка"))
        tools.addLayout(style_row)
        self._list_styles()
        form = QGridLayout()
        tools.addLayout(form)
        defaults = export_settings()
        self.width_box = _combo({w: f"{w} мм" for w in (85, 120, 180)}, defaults["width"])
        self.language = _combo({"en": "English", "ru": "Русский"}, defaults["language"])
        for i, (name, box) in enumerate([("Ширина", self.width_box), ("Подписи", self.language)]):
            form.addWidget(QLabel(name), 0, i)
            form.addWidget(box, 1, i)
            box.setAccessibleName(name)
        self.dpi_box = _combo({v: f"{v} dpi" for v in (300, 450, 600)}, defaults["dpi"])
        self.dpi_box.setAccessibleName("Разрешение PNG")
        form.addWidget(QLabel("Разрешение PNG"), 2, 0)
        form.addWidget(self.dpi_box, 2, 1)
        self.title_edit = QLineEdit()
        self.title_edit.setMaxLength(160)
        self.title_edit.setPlaceholderText("Без заголовка")
        self.title_edit.setAccessibleName("Заголовок")
        tools.addWidget(QLabel("Заголовок"))
        tools.addWidget(self.title_edit)
        tools.addSpacing(3)
        tools.addWidget(QLabel("<b>Панели</b>"))
        self.panels = []
        from laicp.units import title
        self.unit = getattr(parent, "unit", "ppm")
        panels = {k: v.replace("ppm", title(self.unit)) for k, v in _PANELS.items()}
        for i in range(3):
            box = _combo({"": "+ Добавить панель", **panels} if i else panels, "" if i else mode)
            box.setAccessibleName(f"Панель {i + 1}")
            self.panels.append(box)
            tools.addWidget(box)

        self.separate = QCheckBox("По каналам")
        self.separate.setToolTip("Выберите одну панель сигнала, профиля или всей серии. "
                                 "Можно показать до трёх каналов с общей осью X.")
        tools.addWidget(self.separate)
        self.trace_keys = list(analysis.trace(index)["channels"])
        keys = list(dict.fromkeys([*self.trace_keys, *(key for j in range(len(analysis.items))
                                                    for key in analysis.trace(j)["channels"])]))
        self.colors = {k: colors.get(k, PALETTE[i % len(PALETTE)]) for i, k in enumerate(keys)}
        self.channel_group = QWidget()
        grid = QGridLayout(self.channel_group)
        grid.setContentsMargins(0, 4, 0, 3)
        self.channel_title = QLabel()
        grid.addWidget(self.channel_title, 0, 0, 1, 3)
        self.checks = {}
        visible = [key for key in selected if key in keys][:12] or [channel if channel in keys else keys[0]]
        for i, key in enumerate(keys):
            box = QCheckBox(isotope(key))
            box.setChecked(key in visible)
            swatch = QPixmap(9, 9)
            swatch.fill(QColor(self.colors[key]))
            box.setIcon(QIcon(swatch))
            box.setIconSize(swatch.size())
            self.checks[key] = box
            grid.addWidget(box, 1 + i // 3, i % 3)
        tools.addWidget(self.channel_group)
        self.trend_group = QWidget()
        trends = QVBoxLayout(self.trend_group)
        trends.setContentsMargins(0, 0, 0, 0)
        self.trend_channel = _combo({key: isotope(key) for key in keys},
                                    visible[0] if mode == "trend" else channel)
        self.trend_role_box = _combo({"sample": "Образцы", "reference": "Стандарты",
                                      "all": "Все измерения"}, "sample")
        self.trend_kind_box = _combo({"": "Точки и профили", "spot": "Точки",
                                      "profile": "Профили"}, "")
        self.trend_metric_box = _combo(TITLES, "net")
        self.trend_group_box = _combo({}, "")
        self.trend_group_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.trend_group_box.setMinimumContentsLength(12)
        trends.addWidget(QLabel("<b>Канал и группа для тренда</b>"))
        for box, text in [(self.trend_channel, "Канал тренда"), (self.trend_metric_box, "Нижняя панель"),
                          (self.trend_role_box, "Группа"), (self.trend_kind_box, "Тип измерения"),
                          (self.trend_group_box, "Внутренний стандарт или материал")]:
            box.setAccessibleName(text)
            box.setToolTip(text)
            trends.addWidget(box)
            box.currentIndexChanged.connect(self._changed)
        tools.addWidget(self.trend_group)
        self.fft_label = QLabel("Канал БПФ")
        self.fft_channel = _combo({key: isotope(key) for key in self.trace_keys}, channel)
        self.fft_channel.setAccessibleName("Канал БПФ")
        tools.addWidget(self.fft_label)
        tools.addWidget(self.fft_channel)
        self.log_check = QCheckBox("Логарифмическая ось Y")
        self.distance_check = QCheckBox("Расстояние по оси X, мкм")
        self.has_path = item["kind"] == "profile" and bool(item["speed"])
        self.distance_check.setChecked(self.has_path)
        self.distance_check.setToolTip("Снимите флажок, чтобы показать время в секундах.")
        tools.addWidget(self.log_check)
        tools.addWidget(self.distance_check)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setObjectName("sub")
        tools.addWidget(self.info)
        tools.addStretch()

        footer = QHBoxLayout()
        self.footer = footer
        self.zoom = QCheckBox("По ширине")
        self.zoom.setToolTip("Растянуть предпросмотр по ширине окна. Размер файла не изменится.")
        self.zoom.toggled.connect(self.preview.fit)
        footer.addWidget(self.zoom)
        footer.addSpacing(8)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        footer.addWidget(self.status, 1)
        close = QPushButton("Закрыть")
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        footer.addWidget(close)
        self.buttons = {}
        preferred = defaults["format"]
        captions = {"svg": "Сохранить SVG", "pdf": "Сохранить PDF", "png": "Сохранить PNG"}
        for kind in sorted(captions, key=lambda fmt: fmt == preferred):
            primary = kind == preferred
            text = captions[kind] if primary else kind.upper()
            control = button(text, lambda fmt=kind: self._save(fmt),
                             "primary" if primary else "", "download" if primary else None)
            control.setDefault(primary)
            self.buttons[kind] = control
            footer.addWidget(control)
        root.addLayout(footer)
        for box in [*self.panels, self.width_box, self.language, self.dpi_box, self.fft_channel]:
            box.currentIndexChanged.connect(self._changed)
        for box in [*self.checks.values(), self.log_check, self.distance_check, self.separate]:
            box.toggled.connect(self._changed)
        self.title_edit.textChanged.connect(self._changed)
        self.refresh()

    def _list_styles(self, selected=None):
        self.style_box.clear()
        try:
            self._styles = _read_styles()
        except (ValueError, TypeError, RecursionError):
            self._styles = {}
            self.style_box.setPlaceholderText(tr("Ошибка чтения стилей"))
            self.store_style.setEnabled(False)
        else:
            self.style_box.setPlaceholderText(tr("Нет стилей"))
            for name in sorted(self._styles, key=str.casefold):
                self.style_box.addItem(name, name)
            if self._styles:
                self.style_box.setCurrentIndex(max(0, self.style_box.findData(selected)))
        self.apply_style.setEnabled(bool(self._styles))
        self.remove_style.setEnabled(bool(self._styles))

    def _write_styles(self, styles, selected=None):
        store = settings()
        store.setValue(_STYLE_KEY, json.dumps(styles, ensure_ascii=False))
        store.sync()
        if store.status() != store.Status.NoError:
            QMessageBox.warning(self, tr("Стиль рисунка"), tr("Не удалось записать стили рисунков."))
            return
        self._list_styles(selected)

    def save_style(self):
        name, ok = QInputDialog.getText(self, tr("Сохранить стиль…"), tr(_STYLE_HELP) + "\n\n" + tr("Название стиля"))
        if not ok:
            return
        name = name.strip()
        if not name or len(name) > 80 or not name.isprintable():
            QMessageBox.warning(self, tr("Стиль рисунка"), tr("Введите название до 80 символов."))
            return
        if (name in self._styles
                and QMessageBox.question(self, tr("Стиль рисунка"), tr("Заменить выбранный стиль?") + "\n" + name)
                != QMessageBox.Yes):
            return
        self.refresh()
        spec = dict(width=self.width_box.currentData(), dpi=self.dpi_box.currentData(),
                    language=self.language.currentData(), panels=[p.currentData() for p in self.panels],
                    separate=self.separate.isChecked(), log=self.log_check.isChecked(),
                    distance=self.distance_check.isChecked())
        self._write_styles({**self._styles, name: spec}, name)

    def load_style(self):
        spec = self._styles.get(self.style_box.currentData())
        if not spec:
            return
        for box, value in zip([self.width_box, self.dpi_box, self.language, *self.panels],
                              [spec["width"], spec["dpi"], spec["language"], *spec["panels"]]):
            with QSignalBlocker(box):
                box.setCurrentIndex(box.findData(value))
        for box, checked in [(self.separate, spec["separate"]), (self.log_check, spec["log"]),
                             (self.distance_check, self.has_path and spec["distance"])]:
            with QSignalBlocker(box):
                box.setChecked(checked)
        self.refresh()

    def delete_style(self):
        name = self.style_box.currentData()
        if (name and QMessageBox.question(self, tr("Стиль рисунка"), tr("Удалить выбранный стиль?") + "\n" + name)
                == QMessageBox.Yes):
            self._write_styles({k: v for k, v in self._styles.items() if k != name})

    @property
    def trend_kind(self):
        return self.trend_kind_box.currentData()

    @trend_kind.setter
    def trend_kind(self, value):
        self.trend_kind_box.setCurrentIndex(self.trend_kind_box.findData(value))

    @property
    def trend_role(self):
        return self.trend_role_box.currentData()

    @trend_role.setter
    def trend_role(self, value):
        self.trend_role_box.setCurrentIndex(self.trend_role_box.findData(value))

    def set_trend_metric(self, metric: str, group: str):
        if not isinstance(metric, str) or metric not in TITLES or not isinstance(group, str):
            raise ValueError("Проверьте показатель и группу тренда.")
        self.trend_metric_box.setCurrentIndex(self.trend_metric_box.findData(metric))
        self._requested_group = group
        self._changed()

    def _trend_settings(self):
        metric = self.trend_metric_box.currentData()
        sensitivity = metric == "sensitivity"
        with QSignalBlocker(self.trend_role_box):
            if sensitivity:
                if self._previous_role is None:
                    self._previous_role = self.trend_role
                self.trend_role = "reference"
            elif self._previous_role is not None:
                self.trend_role = self._previous_role
                self._previous_role = None
        self.trend_role_box.setEnabled(not sensitivity)
        context = self.trend_channel.currentData(), self.trend_kind, self.trend_role, metric
        box = self.trend_group_box
        if context != self._trend_context or self._requested_group is not None:
            _, rows = trend_rows(self._trend_preview.trend_summary(), *context)
            groups = choices(rows, metric)
            requested = self._requested_group
            if requested and requested not in groups:
                # Imported selections must not silently switch to another standard.
                groups[requested] = f"Недоступная группа · {requested}"
            selected = box.currentData() if requested is None else requested
            with QSignalBlocker(box):
                box.clear()
                for key, label in groups.items():
                    box.addItem(channel_labels(label) if metric == "ratio" else label, key)
                box.setCurrentIndex(max(0, box.findData(selected)))
            box.setVisible(bool(groups))
            self._trend_context, self._requested_group = context, None
        box.setToolTip(box.currentText())
        return dict(channels=[context[0]], trend_kind=self.trend_kind, trend_role=self.trend_role,
                    trend_metric=metric, trend_group_name=box.currentData() or "")

    def _changed(self):
        self.svg = b""
        for button in self.buttons.values():
            button.setEnabled(False)
        self.timer.start()

    def refresh(self):
        self.timer.stop()
        panels = [box.currentData() for box in self.panels if box.currentData()]
        profile = bool({"net", "ratio", "ppm"}.intersection(panels))
        fft_only = all(key == "fft" for key in panels)
        trend = "trend" in panels
        can_split = len(panels) == 1 and panels[0] in SEPARABLE
        if not can_split:
            with QSignalBlocker(self.separate):
                self.separate.setChecked(False)
        self.separate.setEnabled(can_split)
        separate = self.separate.isChecked()
        for box in self.panels[1:]:
            box.setEnabled(not separate)
        self.channel_title.setText(f"<b>Каналы</b> · до {3 if separate else 12}")
        self.channel_group.setVisible(not fft_only and not trend)
        self.trend_group.setVisible(trend)
        self.fft_label.setVisible("fft" in panels)
        self.fft_channel.setVisible("fft" in panels)
        self.distance_check.setVisible(profile and self.has_path)
        channel = self.fft_channel.currentData()
        all_traces = "timeline" in panels and "raw" not in panels and not profile
        selected = []
        for k, box in self.checks.items():
            available = all_traces or k in self.trace_keys
            box.setVisible(available)
            if available and box.isChecked():
                selected.append(k)
        width = self.width_box.currentData()
        spec = dict(panels=panels, width=width, lang=self.language.currentData(),
                    title=self.title_edit.text(), distance=self.distance_check.isChecked(),
                    log=self.log_check.isChecked(), colors=self.colors, separate=separate,
                    channels=[channel] if fft_only else selected)
        if self.unit != "ppm":
            spec["unit"] = self.unit
        notes = []
        if trend:
            notes.append("Сверху показан фон всей серии. Фильтры относятся к нижней панели.")
            if self.trend_metric_box.currentData() == "sensitivity":
                notes.append("Чувствительность показана для одного материала и типа измерений.")
            elif self.trend_role == "all":
                notes.append("При наличии образцов значения стандартов видны в группе «Стандарты».")
        if self.analysis.raw["demo"]:
            notes.append("Синтетические данные.")
        if separate:
            notes.append("Общая шкала X и отдельная шкала Y для каждого канала.")
        if "timeline" in panels:
            notes.append("Разрывы отделяют измерения. На условной шкале паузы составляют 1 с.")
        if profile and self.periods:
            notes.append(f"Число периодов лазера в окне усреднения профиля — {self.periods}.")
        if spec["log"]:
            notes.append("Значения ≤ 0 скрыты.")
        if "spots" in panels:
            notes.append("Усы показывают выборочное SD сигнала.")
        if "ppm" in panels:
            notes.append("ВС и каналы без калибровки скрыты на профиле концентраций.")
        if "fft" in panels:
            notes.append("БПФ исходного канала на интервале сигнала.")
        self.info.setText("\n".join(notes))
        try:
            self.spec = spec
            if trend:
                spec.update(self._trend_settings())
            source = drawing(self._trend_preview if trend else self.analysis,
                             self.index, channel, self.periods, spec).encode("utf-8")
            renderer = QSvgRenderer(QByteArray(source))
            if not renderer.isValid():
                raise ValueError("Не удалось отобразить рисунок.")
            view = renderer.viewBoxF()
            self.mm = QSizeF(width, width * view.height() / view.width())
            px = _pixels(self.mm, self.dpi_box.currentData())
            self.status.setText(f"{width} × {self.mm.height():.1f} мм   ·   {px.width()} × {px.height()} px")
            self.svg = source
            self.preview.renderer = renderer
            self.preview.error = ""
        except (ValueError, ArithmeticError) as exc:
            self.svg = b""
            self.status.clear()
            self.preview.renderer = None
            self.preview.error = str(exc)
        self.preview.fit(self.zoom.isChecked())
        self.preview.update()
        for button in self.buttons.values():
            button.setEnabled(bool(self.svg))

    def write(self, path, kind):
        if not self.svg:
            raise ValueError("Сначала настройте рисунок.")
        file = QSaveFile(str(path))
        if not file.open(QIODevice.OpenModeFlag.WriteOnly):
            raise OSError(file.errorString())
        try:
            if kind == "svg":
                if file.write(self.svg) != len(self.svg):
                    raise OSError(file.errorString())
            else:
                _render_to(file, self.preview.renderer, self.mm, kind, self.dpi_box.currentData())
        except Exception:
            file.cancelWriting()
            raise
        if not file.commit():
            raise OSError(file.errorString())

    def _save(self, kind):
        name = self.analysis.items[self.index]["name"]
        stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "Figure"
        if self.analysis.raw["demo"]:
            stem = "DEMO-" + stem
        dialog = QFileDialog(self, "Сохранить рисунок")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setNameFilter(f"{kind.upper()} (*.{kind})")
        dialog.setDefaultSuffix(kind)
        dialog.setDirectory(str(folders.last("figures")))
        dialog.selectFile(f"{stem}.{kind}")
        path = Path(dialog.selectedFiles()[0]) if dialog.exec() else None
        dialog.deleteLater()
        if path is None:
            return
        try:
            if path.suffix.lower() != "." + kind:
                raise ValueError(f"Укажите расширение .{kind} для выбранного формата.")
            self.write(path, kind)
            folders.remember("figures", path)
            self.status.setText(f"Сохранено — {path.name}")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Не удалось сохранить рисунок", str(exc))
