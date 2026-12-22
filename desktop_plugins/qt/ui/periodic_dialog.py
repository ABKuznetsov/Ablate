"""Responsive Qt renderer for a validated, offline periodic-table data pack."""
from decimal import Decimal
import re

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QGridLayout, QLineEdit,
                               QScrollArea, QSizePolicy, QTableWidgetItem, QWidget)

from laicp import language
from .controls import button, frame, label, lay, row, table
from .dialogs import Dialog
from laicp.language import tr
from laicp.notation import isotope, plain
from .panels import split
from .style import colors

# Periods 6 and 7 leave column 3 open for the detached f-block rows.
def position(z):
    if 57 <= z <= 71:
        return 8, z-54
    if 89 <= z <= 103:
        return 9, z-86
    for period, end, gap in ((1, 2, 16), (2, 10, 10), (3, 18, 10), (4, 36, 0), (5, 54, 0),
                             (6, 86, -14), (7, 118, -14)):
        if z <= end:
            start = (0, 2, 10, 18, 36, 54, 86)[period-1]
            col = z-start
            return period, col + (gap if col > (1 if period == 1 else 2) else 0)
    raise ValueError(z)


def percent(value):
    """Preserve decimal precision and last-digit uncertainty when multiplying by 100."""
    def fmt(x):
        return format(Decimal(x).scaleb(2), "f")
    if value.startswith("["):
        return " – ".join(fmt(v) for v in value[1:-1].split(","))
    number, _, spread = value.partition("(")
    text = fmt(number)
    if spread:
        places = len(number.partition(".")[2])
        error = Decimal(spread[:-1]).scaleb(2 - places)
        text += " ± " + format(error, "f")
    return text


def _name(record):
    return record[1] if language._code == "ru" else record[2]


def _color(row_number, column):
    if row_number > 7:
        return "#bd79dc" if row_number == 8 else "#db8b9b"
    if column == 18:
        return "#779ce8"
    if column <= 2:
        return "#dc9963"
    return "#62bdb2" if column < 13 else "#a18ad5"


class ElementTile(QAbstractButton):
    def __init__(self, number, entry):
        super().__init__()
        self.number, self.entry = number, entry
        self.tint = QColor(_color(*position(number)))
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(40, 50)
        self.match = True

    def translate(self):
        caption = f"{self.number}  ·  {self.entry[0]}  ·  {_name(self.entry)}  ·  {self.entry[3]}"
        self.setToolTip(caption)
        self.setAccessibleName(caption)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = self.window().tile_colors
        w, h = self.width(), self.height()
        chosen = self.isChecked()
        if not self.match and not self.underMouse():
            p.setOpacity(.32)
        r = self.rect().adjusted(1, 1, -1, -1)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c["accent"] if chosen else c["panel"]))
        p.drawRoundedRect(r, 5, 5)
        if not chosen:
            shade = QColor(self.tint)
            shade.setAlpha(70 if self.underMouse() else 36)
            p.setBrush(shade)
            shade.setAlpha(130)
            p.setPen(QPen(QColor(c["accent"]) if self.hasFocus() or self.underMouse() else shade,
                          1.8 if self.hasFocus() else 1))
            p.drawRoundedRect(r, 5, 5)

        def field(text, y, height, size, bold=False, align=Qt.AlignHCenter, ink="text"):
            f = self.font()
            f.setPixelSize(size)
            f.setBold(bold)
            p.setFont(f)
            p.setPen(QColor(c["strong" if chosen else ink]))
            p.drawText(QRect(3, y, w-6, height), Qt.AlignVCenter | align,
                       QFontMetrics(f).elidedText(text, Qt.ElideRight, w-6))

        small = min(13, max(10, w//6))
        field(str(self.number), 1, small+4, small, align=Qt.AlignLeft, ink="muted")
        names = h >= 72 and w >= 54
        foot = (small+4) * (2 if names else 1)
        middle = h-foot-small-4
        field(self.entry[0], small+1, middle+3, min(27, max(14, min(w//2, middle-1))), True)
        if names:
            field(_name(self.entry), h-foot-2, small+4, small)
        field(self.entry[3].partition(" ±")[0], h-small-6, small+4, small, ink="muted")
        p.end()


class Abundances(QWidget):
    """Show central values or the published interval without assuming its midpoint."""
    def __init__(self):
        super().__init__()
        self.values = []
        self.selected = None
        self.setMinimumSize(142, 98)

    def paintEvent(self, _event):
        if not self.values:
            return
        c = self.window().tile_colors
        p = QPainter(self)
        f = self.font()
        f.setPixelSize(11)
        p.setFont(f)
        w, h = self.width(), self.height()
        top, bottom, left = 10, h-23, 35
        step = (w-left) / len(self.values)
        for t in (0, 50, 100):
            y = bottom - round(t * (bottom-top)/100)
            p.setPen(QColor(c["muted"]))
            p.drawText(QRect(0, y-8, left-6, 16), Qt.AlignRight | Qt.AlignVCenter, str(t)+"%")
            p.setPen(QColor(c["border"]))
            p.drawLine(left, y, w, y)
        for i, (n, fraction) in enumerate(self.values):
            x = round(left+step*(i+.5))
            width = max(3, min(22, int(step*.55)))
            span = fraction.startswith("[")
            if span:
                lo, hi = map(float, fraction[1:-1].split(","))
            else:
                lo, hi = 0, float(fraction.partition("(")[0])
            first, last = (bottom-round(k*(bottom-top)) for k in (hi, lo))
            p.setPen(QColor(c["accent_text"] if n == self.selected else c["muted"]))
            if step >= 21 or n == self.selected:
                p.drawText(QRect(x-14, bottom+4, 28, 16), Qt.AlignCenter, n)
            color = QColor(c["accent"])
            if n != self.selected:
                color.setAlpha(130)
            p.fillRect(x-width//2, first, width, max(2, last-first), color)
            if span and step >= 15:
                p.setPen(QColor(c["text"]))
                for y in (first, last):
                    p.drawLine(x-width//2, y, x+width//2, y)
        p.end()


class PeriodicDialog(Dialog):
    def __init__(self, parent, document):
        super().__init__(parent, layout_key="plugins.periodic")
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.setSizeGripEnabled(True)
        self.document = document
        self.tile_colors = colors()
        self.buttons = {}
        self.current = "Fe"
        self.query = QLineEdit()
        self.query.setClearButtonEnabled(True)
        self.query.setMinimumWidth(275)
        self.query.setMaximumWidth(375)
        self.hits = label("", "sub")
        col = lay(self, 13, 9, True)
        col.addWidget(row(label("Таблица Менделеева", "heading"), None, self.hits, self.query))

        canvas = QWidget()
        grid = QGridLayout(canvas)
        grid.setContentsMargins(2, 1, 2, 2)
        grid.setSpacing(3)
        def marker(text, y, x, span=1):
            title = label(text, "sub")
            title.setAlignment(Qt.AlignCenter)
            grid.addWidget(title, y, x, 1, span)
        for x in range(1, 19):
            grid.setColumnStretch(x, 1)
            marker(str(x), 0, x)
        for y in range(1, 10):
            grid.setRowStretch(y, 1)
            if y < 8:
                marker(str(y), y, 0)
        marker("57–71", 6, 3)
        marker("89–103", 7, 3)
        marker("57–71", 8, 1, 2)
        marker("89–103", 9, 1, 2)
        for z, entry in enumerate(document["periodic"], 1):
            tile = self.buttons[entry[0]] = ElementTile(z, entry)
            tile.clicked.connect(lambda _, s=entry[0]: self.choose(s))
            grid.addWidget(tile, *position(z))

        sample = frame("panel")
        inner = lay(sample, 12, 8)
        sample_col = lay(vertical=True)
        self.big = label()
        self.big.setStyleSheet("font-size:38px; font-weight:600; color:" + self.tile_colors["accent_text"])
        self.head = label("", "heading", True)
        self.mass = label("", "sub", True)
        sample_col.addStretch(1)
        sample_col.addWidget(self.big)
        sample_col.addWidget(self.head)
        sample_col.addWidget(self.mass)
        sample_col.addStretch(1)
        inner.addLayout(sample_col, 4)
        self.chart = Abundances()
        inner.addWidget(self.chart, 6)
        grid.addWidget(sample, 1, 3, 3, 10)
        self.scroller = QScrollArea()
        self.scroller.setWidgetResizable(True)
        self.scroller.setFrameShape(QScrollArea.NoFrame)
        self.scroller.setWidget(canvas)
        self.scroller.setMinimumSize(240, 240)

        card = frame("panel")
        right = lay(card, 11, 8, True)
        self.title = label("", "heading", True)
        right.addWidget(self.title)
        self.subtitle = label("", "sub", True)
        right.addWidget(self.subtitle)
        self.grid = table(["Изотоп", "Доля, %"], "periodic.isotopes", (81, 151), (1,))
        self.grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.grid.setWordWrap(False)
        self.grid.setMinimumHeight(100)
        right.addWidget(self.grid, 1)
        self.details = label("", "sub", True)
        right.addWidget(self.details)
        self.grid.currentCellChanged.connect(self.highlight)
        card.setMinimumWidth(250)
        col.addWidget(split("periodic.layout", [self.scroller, card], [1060, 300]), 1)
        col.addWidget(row(label(document["source"], "teal"),
                          label("Природные доли могут различаться в разных материалах.", "sub", True),
                          None, button("Закрыть", self.accept)))
        self.query.textChanged.connect(self.search)
        self.query.returnPressed.connect(self.first)
        self.matches = []
        self.retranslate()
        area = self.screen().availableGeometry()
        self.resize(min(1460, max(700, area.width()-55)), min(835, max(430, area.height()-85)))

    def retranslate(self):
        self.tile_colors = colors()
        self.setWindowTitle(tr("Таблица Менделеева с изотопами"))
        self.query.setPlaceholderText(tr("Поиск по названию, номеру или изотопу"))
        self.grid.setHorizontalHeaderLabels([tr("Изотоп"), tr("Доля, %")])
        for tile in self.buttons.values():
            tile.translate()
        self.choose(self.current)
        self.search()

    def search(self):
        original = self.query.text().strip()
        query = plain(original).replace("-", "").replace(" ", "").casefold()
        iso = re.fullmatch(r"([a-z]{1,2})([0-9]+)|([0-9]+)([a-z]{1,2})", query)
        self.matches = []
        self.wanted = None
        for symbol, tile in self.buttons.items():
            entry = tile.entry
            if iso:
                self.wanted = iso[2] or iso[3]
                match = symbol.casefold() == (iso[1] or iso[4]) and self.wanted in entry[4]
            else:
                match = (not query or query == str(tile.number)
                         or any(query in s.casefold() for s in entry[:3]))
            tile.match = match
            tile.update()
            if match:
                self.matches.append(symbol)
        if query and self.matches:
            if not iso and query.capitalize() in self.matches:
                self.choose(query.capitalize(), reveal=True)
            elif len(self.matches) == 1:
                self.first()
        self.hits.setText((str(len(self.matches)) + " / 118") if query else "")

    def first(self):
        if self.matches:
            self.choose(next((s for s in self.matches if s.lower() == self.query.text().strip().lower()),
                             self.matches[0]), self.wanted, True)

    def choose(self, symbol, mass=None, reveal=False):
        self.buttons[self.current].setChecked(False)
        tile = self.buttons[symbol]
        self.current = symbol
        tile.setChecked(True)
        if reveal:
            self.scroller.ensureWidgetVisible(tile)
        entry = tile.entry
        self.head.setText(f"{tile.number}   ·   {_name(entry)}")
        self.mass.setText(tr("Стандартная атомная масса") + "\n" + entry[3])
        self.title.setText(_name(entry) + "   ·   " + tr("Изотопы"))
        self.subtitle.setText(tr("Массовое число слева сверху. Заряд иона справа сверху."))
        self.grid.setRowCount(0)
        values = sorted(entry[4].items(), key=lambda pair: int(pair[0]))
        self.chart.values = values
        self.chart.setVisible(bool(values))
        self.chart.setToolTip(tr("Доля, %") + " · " + tr("Массовое число"))
        self.grid.setRowCount(len(values))
        focus = 0
        for i, (n, fraction) in enumerate(values):
            key = symbol + n
            item = QTableWidgetItem(isotope(key))
            item.setData(Qt.UserRole, key)
            item.setToolTip(f"{item.text()}  ·  {key}")
            self.grid.setItem(i, 0, item)
            amount = QTableWidgetItem(percent(fraction))
            amount.setToolTip(tr("Доля единицы") + "   " + fraction)
            self.grid.setItem(i, 1, amount)
            if n == mass:
                focus = i
        if values:
            self.grid.setCurrentCell(focus, 0)
            self.highlight(focus)
        else:
            self.big.setText(symbol)
            self.details.setText(tr("В справочнике нет представительных природных долей для этого элемента."))

    def highlight(self, index, *_):
        item = self.grid.item(index, 0) if index >= 0 else None
        if item:
            z = self.buttons[self.current].number
            n = int(item.data(Qt.UserRole)[len(self.current):])
            self.big.setText(item.text())
            self.chart.selected = str(n)
            self.chart.update()
            self.details.setText(item.text() + "   ·   " + tr("Протоны") + f"  {z}   ·   " +
                                 tr("Нейтроны") + f"  {n-z}")
