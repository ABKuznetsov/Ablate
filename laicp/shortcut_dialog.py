"""Editable single-stroke workbench shortcuts, stored per user in portable Qt notation."""
import json

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QGridLayout, QKeySequenceEdit, QScrollArea, QWidget, QTabWidget, QLineEdit, QTableWidgetItem, QAbstractItemView

from .dialogs import Dialog
from .controls import button, label, lay, row, table
from .language import tr


_KEY = "shortcuts/v1"
_FORMAT = QKeySequence.SequenceFormat.PortableText
_ACTIONS = {
    "prev": ("Предыдущее измерение", "Up"),
    "next": ("Следующее измерение", "Down"),
    "accept": ("Принять и далее", "Return"),
    "bg": ("Выбрать фон", "B"),
    "signal": ("Выбрать сигнал", "S"),
    "mask": ("Исключить участок", "X"),
    "auto": ("Подобрать интервалы", "A"),
    "fit": ("Вписать график", "F"),
    "log": ("Логарифмическая шкала", "L"),
    "heat": ("Тепловая карта", "H"),
    "warning": ("Следующее предупреждение", "N"),
    "copy": ("Скопировать интервалы", "Ctrl+C"),
    "paste": ("Вставить интервалы", "Ctrl+V"),
}
DEFAULTS = {action: spec[1] for action, spec in _ACTIONS.items()}
# Keep file, processing and view actions, dialog navigation and standard editing shortcuts available.
_RESERVED = frozenset("""
Esc F1 Tab Backtab Shift+Tab Ctrl+, Ctrl+0 Alt+F4 Ctrl+A Ctrl+X Ctrl+W Ctrl+N Ctrl+O Ctrl+S Ctrl+Shift+S
Ctrl+I Ctrl+Q Ctrl+B Ctrl+Z Ctrl+Y Ctrl+Shift+Z Ctrl+M Ctrl+Shift+O Ctrl+J Ctrl+F Ctrl+D Ctrl+G
Ctrl+Shift+F Alt+Left Alt+Right Ctrl+Shift+K Ctrl+Shift+A Ctrl+K Ctrl+H Ctrl+L Ctrl+R Ctrl+T Ctrl+E Ctrl+Shift+P Ctrl+P
""".split())


def _validate(mapping):
    seen = {}
    for action, value in mapping.items():
        if not isinstance(value, str) or len(value) > 80:
            raise ValueError(tr("Недопустимое сочетание клавиш."))
        if not value:
            continue
        seq = QKeySequence.fromString(value, _FORMAT)
        if seq.count() != 1 or seq[0].key() == Qt.Key.Key_unknown or seq.toString(_FORMAT) != value:
            raise ValueError(tr("Нужно одно сочетание клавиш."))
        key = value.removeprefix("Num+").replace("Enter", "Return")
        if key in _RESERVED or key in ("Ctrl+C", "Ctrl+V") and key != DEFAULTS[action]:
            raise ValueError(key + " · " + tr("Эта комбинация занята основной командой."))
        if key in seen:
            raise ValueError(key + " · " + tr(_ACTIONS[seen[key]][0]) + " / " + tr(_ACTIONS[action][0]))
        seen[key] = action
    return mapping


def bindings() -> dict[str, str]:
    try:
        payload = QSettings("SCI", "Ablate").value(_KEY, "")
        if isinstance(payload, str) and 0 < len(payload) <= 4096:
            values = json.loads(payload)
            if isinstance(values, dict):
                return _validate({k: values.get(k, v) for k, v in DEFAULTS.items()})
    except (ValueError, RecursionError):
        pass
    return DEFAULTS.copy()


class ShortcutDialog(Dialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.setWindowTitle("Горячие клавиши")
        screen = self.screen().availableGeometry()
        self.resize(min(836, screen.width() - 34), min(466, screen.height() - 70))
        outer = lay(self, 12, 8, True)
        tabs = QTabWidget()
        outer.addWidget(tabs)
        processing, commands = QWidget(), QWidget()
        tabs.addTab(processing, tr("Команды обработки"))
        tabs.addTab(commands, tr("Команды меню"))
        self.menu_shortcuts(owner, commands)
        main = lay(processing, 10, 9, True)
        main.addWidget(label("Выберите поле и нажмите сочетание клавиш. Очистите поле, чтобы отключить команду.",
                             "sub", True))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        area = QWidget()
        grid = QGridLayout(area)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(7)
        grid.setColumnMinimumWidth(2, 14)
        scroll.setWidget(area)
        main.addWidget(scroll, 1)
        self.fields = {}
        current = bindings()
        for i, (action, (name, _)) in enumerate(_ACTIONS.items()):
            col = 0 if i < 7 else 3
            edit = QKeySequenceEdit(QKeySequence.fromString(current[action], _FORMAT))
            edit.setMaximumSequenceLength(1)
            edit.setClearButtonEnabled(True)
            edit.setMinimumWidth(115)
            edit.setAccessibleName(tr(name))
            edit.keySequenceChanged.connect(self.validate)
            self.fields[action] = edit
            caption = label(name)
            caption.setBuddy(edit)
            grid.addWidget(caption, i % 7, col)
            grid.addWidget(edit, i % 7, col + 1)
        self.note = label("", "sub", True)
        main.addWidget(self.note)
        self.save_button = button("Сохранить", self.save, "primary")
        main.addWidget(row(button("По умолчанию", self.reset), None, button("Отмена", self.reject), self.save_button))
        self.validate()

    def menu_shortcuts(self, owner, page):
        from . import ui_schema
        def walk(menu, path=""):
            for action in menu.actions():
                command = action.text().replace("&", "").rstrip("…")
                if action.menu():
                    yield from walk(action.menu(), path + " › " + command if path else command)
                elif not action.shortcut().isEmpty():
                    yield path, command, action.shortcut().toString(_FORMAT)
        rows = list(walk(owner.menuBar())) if hasattr(owner, "menuBar") else []
        if not rows:
            rows = list(ui_schema.menu_shortcuts(ui_schema.definition(), getattr(owner, "ui_language", "ru")))
        layout = lay(page, 10, 8, True)
        search = QLineEdit(placeholderText=tr("Найти команду или сочетание клавиш"))
        search.setClearButtonEnabled(True)
        grid = table([tr("Раздел"), tr("Команда"), tr("Сочетание клавиш")],
                     "shortcuts.menu", (142, 290, 154), (1,))
        grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
        grid.setRowCount(len(rows))
        for r, entry in enumerate(rows):
            for col, value in enumerate(entry):
                grid.setItem(r, col, QTableWidgetItem(tr(value)))
        def filter_commands(text):
            terms = text.casefold().split()
            for r in range(grid.rowCount()):
                content = " ".join(grid.item(r, col).text() for col in range(3)).casefold()
                grid.setRowHidden(r, not all(term in content for term in terms))
        search.textChanged.connect(filter_commands)
        layout.addWidget(search)
        layout.addWidget(grid, 1)
        layout.addWidget(row(None, button("Закрыть", self.reject)))

    def reset(self):
        for key, edit in self.fields.items():
            edit.setKeySequence(QKeySequence.fromString(DEFAULTS[key], _FORMAT))

    def validate(self):
        try:
            mapping = _validate({k: edit.keySequence().toString(_FORMAT) for k, edit in self.fields.items()})
        except ValueError as exc:
            self.note.setText(tr("Конфликт клавиш") + " · " + str(exc))
            self.save_button.setEnabled(False)
            return None
        self.note.setText(tr("Изменения действуют после сохранения."))
        self.save_button.setEnabled(True)
        return mapping

    def save(self):
        values = self.validate()
        if values is None:
            return
        store = QSettings("SCI", "Ablate")
        store.setValue(_KEY, json.dumps(values))
        store.sync()
        if store.status() != QSettings.Status.NoError:
            self.note.setText(tr("Не удалось сохранить горячие клавиши."))
            return
        self.accept()
