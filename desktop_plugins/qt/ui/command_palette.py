"""Find and pin existing menu actions. No second command or permission registry."""
import json

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QLineEdit, QListWidget, QListWidgetItem, QToolBar

from .controls import button, lay, row
from .dialogs import Dialog, settings
from laicp.language import tr

_PIN_KEY = "commands/v1/pinned"
_ALIASES = {
    "Тепловая карта": "хитмэп хитмап хитмеп теплокарта heat map heatmap",
    "Привязка эталонов…": "стандарт внутренний внешний internal standard",
    "Контрольные карты · QA/QC…": "качество quality control",
    "Аналит по серии…": "канал элемент изотоп analyte element isotope",
    "История обработки…": "ревизии сравнить контрольные точки revision compare checkpoint",
    "Показать расчёт…": "происхождение результата формула provenance formula",
}


def commands(menu, prefix=""):
    """Read live menu paths, including permission-filtered plugin actions."""
    for action in menu.actions():
        if action.isSeparator() or not action.isVisible() or not action.isEnabled():
            continue
        if action.menu():
            yield from commands(action.menu(), prefix + action.text().replace("&", "") + "  ›  ")
        elif key := action.property("commandKey"):
            yield key, prefix.rstrip(" ›"), action


def pins():
    try:
        data = json.loads(settings().value(_PIN_KEY, "[]"))
        if isinstance(data, list):
            return list(dict.fromkeys(x for x in data if isinstance(x, str)))[:40]
    except (TypeError, ValueError, RecursionError):
        pass
    return []


def refresh_pins(owner):
    bar = owner.pinned_bar
    bar.clear()
    saved = pins()
    if saved:
        actions = {key: action for key, _, action in commands(owner.menuBar())}
        for key in saved:
            if key in actions:
                bar.addAction(actions[key])
    bar.setVisible(bool(bar.actions()))


def make_pins(owner):
    bar = QToolBar(owner)
    bar.setToolButtonStyle(Qt.ToolButtonTextOnly)
    bar.setMovable(False)
    bar.setAccessibleName(tr("Закреплённые команды"))
    bar.hide()
    return bar


class Palette(Dialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.setWindowTitle(tr("Поиск команд"))
        self.resize(655, 470)
        self.selected = None
        self.pinned = pins()
        self.query = QLineEdit(placeholderText=tr("Введите команду, например «тепловая карта»"))
        self.query.setClearButtonEnabled(True)
        self.query.installEventFilter(self)
        self.list = QListWidget()
        self.list.setAlternatingRowColors(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.list.itemActivated.connect(self.run)
        self.list.currentRowChanged.connect(self.sync)
        self.pin_button = button("", self.toggle_pin)
        self.go = button("Выполнить", self.run, "blue")
        self.go.setDefault(True)
        layout = lay(self, 12, 8, True)
        layout.addWidget(self.query)
        layout.addWidget(self.list, 1)
        layout.addWidget(row(self.pin_button, None, button("Закрыть", self.reject), self.go))
        self.query.textChanged.connect(self.filter)
        self.filter()

    def eventFilter(self, obj, event):
        if obj is self.query and event.type() == QEvent.KeyPress:
            if event.key() in (Qt.Key_Down, Qt.Key_Up):
                i = self.list.currentRow() + (1 if event.key() == Qt.Key_Down else -1)
                if 0 <= i < self.list.count():
                    self.list.setCurrentRow(i)
                return True
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                self.run()
                return True
        return super().eventFilter(obj, event)

    def filter(self):
        query = self.query.text().casefold().replace("ё", "е").split()
        self.list.clear()
        rows = []
        for key, path, act in commands(self.owner.menuBar()):
            if act is self.owner.palette_action:
                continue
            shortcut = act.shortcut().toString()
            name = act.text().replace("&&", "&")
            text = " ".join((name, path, key, shortcut, _ALIASES.get(key, ""))).casefold().replace("ё", "е")
            if all(word in text for word in query):
                title = ("•  " if key in self.pinned else "") + name
                if shortcut:
                    title += "    " + shortcut
                rows.append((key not in self.pinned, key, title + "     ·     " + path))
        for _, key, title in sorted(rows, key=lambda x: x[0]):
            item = QListWidgetItem(title)
            item.setData(Qt.UserRole, key)
            self.list.addItem(item)
        self.list.setCurrentRow(0)
        self.sync()

    def current(self):
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def sync(self):
        key = self.current()
        self.pin_button.setEnabled(bool(key) and (len(self.pinned) < 40 or key in self.pinned))
        self.pin_button.setText(tr("Открепить" if key in self.pinned else "Закрепить на панели"))
        self.go.setEnabled(bool(key))

    def toggle_pin(self):
        key = self.current()
        if not key:
            return
        if key in self.pinned:
            self.pinned.remove(key)
        elif len(self.pinned) < 40:
            self.pinned.append(key)
        settings().setValue(_PIN_KEY, json.dumps(self.pinned, ensure_ascii=False))
        refresh_pins(self.owner)
        self.filter()
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == key:
                self.list.setCurrentRow(i)
                break

    def run(self):
        self.selected = self.current()
        if self.selected:
            self.accept()


def open_palette(owner):
    palette = Palette(owner)
    if palette.exec():
        # A plugin may have been disabled while the dialog was open.
        for key, _, action in commands(owner.menuBar()):
            if key == palette.selected:
                action.trigger()
                break
    palette.deleteLater()
