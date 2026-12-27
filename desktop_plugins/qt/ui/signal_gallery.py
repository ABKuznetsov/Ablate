"""A single, scrollable canvas for visual review. Only visible tiles are painted."""
import math

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QCheckBox, QMenu, QScrollArea, QWidget

from laicp import review
from laicp.display.gallery import Gallery as GalleryData, SCALES, TILE
from .controls import combo, lay, row, shown
from laicp.navigation import axis
from laicp.language import tr
from laicp.notation import isotope
from .plot import _curve, _font
from laicp.shell import SIGNAL_STAGES


class GalleryCanvas(QWidget):
    selected = Signal(int)
    activated = Signal(int)
    context = Signal(int, object)

    def __init__(self):
        super().__init__()
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(tr("Галерея измерений"))
        self.rows = []
        self.columns = 1
        self.current = -1

    def clear(self):
        self.rows = []
        self.data = None
        self._layout()
        self.update()

    def populate(self, data):
        self.data = data
        self.rows = data.rows
        self.scale, self.unit, self.color = data.scale, data.unit, data.color
        self._layout()
        self.update()

    def _layout(self):
        self.columns = max(1, self.width()//235)
        self.setMinimumHeight(math.ceil(len(self.rows)/self.columns)*TILE)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout()

    def tile(self, n):
        w = self.width()/self.columns
        return QRectF((n % self.columns)*w, (n//self.columns)*TILE, w, TILE).adjusted(4, 4, -4, -4)

    def _item(self, pos):
        n = int(pos.y()//TILE)*self.columns + int(pos.x()*self.columns/max(self.width(), 1))
        if 0 <= n < len(self.rows) and self.tile(n).contains(pos):
            return self.rows[n][0]

    def mousePressEvent(self, event):
        i = self._item(event.position())
        if i is not None and event.button() == Qt.LeftButton:
            self.selected.emit(i)

    def mouseDoubleClickEvent(self, event):
        i = self._item(event.position())
        if i is not None and event.button() == Qt.LeftButton:
            self.activated.emit(i)

    def contextMenuEvent(self, event):
        i = self._item(QPointF(event.pos()))
        if i is not None:
            self.context.emit(i, event.globalPos())

    def keyPressEvent(self, event):
        moves = {Qt.Key_Left: -1, Qt.Key_Right: 1, Qt.Key_Up: -self.columns, Qt.Key_Down: self.columns}
        pos = next((p for p, r in enumerate(self.rows) if r[0] == self.current), -1)
        if self.rows and event.key() in moves:
            n = min(len(self.rows)-1, max(0, pos+moves[event.key()]))
            self.selected.emit(self.rows[n][0])
        elif pos >= 0 and event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.activated.emit(self.current)
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.fillRect(event.rect(), Qt.white)
            p.setRenderHint(QPainter.Antialiasing)
            if not self.rows:
                p.setPen(QColor("#58677a"))
                p.drawText(self.rect(), Qt.AlignCenter, tr("Нет измерений для галереи."))
                return
            first = (event.rect().top()//TILE)*self.columns
            stop = min(len(self.rows), (event.rect().bottom()//TILE+1)*self.columns)
            for n in range(first, stop):
                p.save()
                self._paint(p, self.tile(n), *self.rows[n])
                p.restore()

    def _paint(self, p, box, i, item, times, values, lo, hi):
        selected = self.current == i
        p.setPen(QPen(QColor("#8544b6" if selected else "#d7dce8"), 2 if selected else 1))
        p.setBrush(QColor("#f9f5ff" if selected else "#ffffff"))
        p.drawRoundedRect(box, 6, 6)
        area = box.adjusted(8, 41, -8, -20)
        p.setClipRect(box.adjusted(2, 2, -2, -2))
        _font(p, 12, True)
        p.setPen(QColor("#64279b" if selected else "#29384c"))
        name = f"{i+1}  {item['name']}"
        if not item.get("included", True) and not item.get("unmarked"):
            name = "×  " + name
        p.drawText(box.topLeft()+QPointF(8, 16), p.fontMetrics().elidedText(name, Qt.ElideRight, int(box.width()-18)))
        _font(p, 11)
        p.setPen(QColor("#50617a"))
        if lo is None:
            p.drawText(area, Qt.AlignCenter, tr("Нет данных канала"))
            return
        axes = self.data.axes(times, lo, hi)
        if not axes:
            return
        span, low, high, factor = axes
        top = f"{shown(lo, 4)}  …  {shown(hi, 4)}  {self.unit}"
        p.drawText(box.topLeft()+QPointF(8, 32), top)
        p.drawText(area.bottomLeft()+QPointF(0, 14), "0")
        end = shown(span, 4) + tr(" с")
        p.drawText(area.bottomRight()+QPointF(-p.fontMetrics().horizontalAdvance(end), 14), end)
        def x(t):
            return area.left() + axis(0, span, area.width()).x(t-times[0])
        if item.get("role") != "blank":
            for key, color in (("bg", "#e7ebfa"), ("signal", "#dff4ef")):
                if not item[key]:
                    continue
                a, b = item[key]
                p.fillRect(QRectF(x(times[a]), area.top(), x(times[b])-x(times[a]), area.height()), QColor(color))
        p.setPen(QColor("#bcc6d6"))
        p.drawLine(area.bottomLeft(), area.bottomRight())
        def y(v):
            return area.bottom() - axis(low, high, area.height()).x(v/factor)
        if low < 0 < high:
            p.drawLine(QPointF(area.left(), y(0)), QPointF(area.right(), y(0)))
        p.setClipRect(area)
        path, drawing = QPainterPath(), False
        points = _curve(times, values, 0, len(times), span/max(area.width(), 1), False)
        for j, entry in enumerate(points):
            if entry is None:
                drawing = False
                continue
            t, v = entry
            pt = QPointF(x(t), y(v))
            if drawing:
                path.lineTo(pt)
            elif j+1 < len(points) and points[j+1] is not None:
                path.moveTo(pt)
                drawing = True
            else:
                path.addEllipse(pt, 1, 1)
        p.strokePath(path, QPen(QColor(self.color).darker(113), 1.25))


class Gallery(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self._key = None
        self.channel = combo({})
        self.channel.setAccessibleName("Канал галереи")
        self.mode = combo(SIGNAL_STAGES)
        self.mode.setAccessibleName("Стадия обработки галереи")
        self.scale = combo(SCALES)
        self.scale.setToolTip("Нормирование делит каждую кривую на её максимум по модулю.")
        self.group = QCheckBox("Группа")
        self.group.setToolTip("Только текущая группа измерений")
        for box in (self.channel, self.mode, self.scale):
            box.setSizeAdjustPolicy(box.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            box.currentIndexChanged.connect(self.refresh)
        self.group.toggled.connect(self.refresh)
        layout = lay(self, 0, 3, True)
        layout.addWidget(row(self.channel, self.mode, self.scale, self.group, spacing=4))
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.canvas = GalleryCanvas()
        self.scroll.setWidget(self.canvas)
        self.canvas.selected.connect(owner.select_region)
        self.canvas.context.connect(self._menu)
        layout.addWidget(self.scroll, 1)

    def _menu(self, i, pos):
        a = self.owner.a
        menu = QMenu(self)
        menu.addAction(tr("К сигналу"), lambda: self.canvas.activated.emit(i))
        for enabled, targets in review.inclusion_actions(a, [i]):
            title = tr("Вернуть в расчёт" if enabled else "Исключить из расчёта")
            menu.addAction(title, lambda checked=False, flag=enabled, ids=targets:
                           self.owner.include_regions(ids, flag) if self.owner.a is a else None)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(pos)

    def clear(self):
        self._key = None
        self.canvas.clear()

    def refresh(self):
        w = self.owner
        if self.isHidden() or not w.a.items or w.refreshing:
            return
        a = w.a
        keys = tuple(w.colors)
        if tuple(self.channel.itemData(i) for i in range(self.channel.count())) != keys:
            with QSignalBlocker(self.channel):
                self.channel.clear()
                for key in keys:
                    self.channel.addItem(isotope(key), key)
                self.channel.setCurrentIndex(max(0, self.channel.findData(w.channel)))
        c, mode, scale = (box.currentData() for box in (self.channel, self.mode, self.scale))
        if self.group.isChecked():
            indices = tuple(w.group_indices())
        else:
            nodes = getattr(w, "_nodes", {})
            indices = tuple(i for i in range(len(a.items)) if i not in nodes or not nodes[i].isHidden())
        key = (a, c, mode, scale, indices, w.unit)
        if self._key != key:
            try:
                self.canvas.populate(GalleryData(a, indices, c, mode, scale, w.unit, w.colors[c]))
            except (ValueError, ArithmeticError) as exc:
                self.clear()
                w.plot_info.setText(str(exc))
                return
            self._key = key
        if self.canvas.current != w.index:
            self.canvas.current = w.index
            self.canvas.update()
            if w.index in indices:
                area = self.canvas.tile(indices.index(w.index))
                self.scroll.ensureVisible(int(area.center().x()), int(area.center().y()), 1, TILE//2)
        hint = ("Диапазоны указаны до нормирования. Двойной щелчок открывает сигнал."
                if scale == "relative" else
                "Двойной щелчок открывает сигнал. Синим отмечен фон, бирюзовым — сигнал.")
        w.plot_info.setText(f"{isotope(c)}   ·   {len(indices)}   ·   " + tr(hint)
                            + "   ·   " + tr("Правый щелчок по пробе открывает меню расчёта."))
