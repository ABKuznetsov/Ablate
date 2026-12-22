"""Live translation of Qt chrome. Never edit the models behind project data."""
from PySide6.QtCore import QEvent, QObject, QSignalBlocker, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QGroupBox, QLabel,
                               QLineEdit, QListWidget, QMenu, QTabBar, QTableWidget, QTreeWidget,
                               QWidget)
from laicp import language


class Translator(QObject):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.busy = False
        self.listening = False

    def refresh(self):
        app = QApplication.instance()
        if self.listening:
            app.removeEventFilter(self)
        self.listening = language._current is not None
        self.busy = True
        try:
            self.translate(self.owner)
            for widget in self.owner.findChildren(QWidget):
                self.translate(widget)
            for action in self.owner.findChildren(QAction):
                self.translate(action)
        finally:
            self.busy = False
            if self.listening:
                app.installEventFilter(self)

    def eventFilter(self, obj, event):
        kind = event.type()
        if (self.busy or kind not in (QEvent.Type.Show, QEvent.Type.LayoutRequest, QEvent.Type.ActionAdded)
                or not isinstance(obj, QWidget)):
            return False
        # QWidget.isAncestorOf stops at window boundaries, including a modal
        # preferences dialog. Follow its owner chain back to this Workbench.
        root = obj.window()
        while root is not self.owner:
            parent = root.parentWidget()
            if parent is None:
                return False
            root = parent.window()
        self.busy = True
        try:
            if kind == QEvent.Type.ActionAdded:
                self.translate(event.action())
            else:
                self.translate(obj)
                if isinstance(obj, QMenu):
                    for action in obj.actions():
                        self.translate(action)
                if kind == QEvent.Type.LayoutRequest:
                    for child in obj.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
                        self.translate(child)
        finally:
            self.busy = False
        return False

    def translate(self, w):
        # Keep the source alongside its last rendering, even on a transient
        # Python wrapper. A new string from the UI replaces the previous source.
        history = w.property("_ablateMessages") or {}
        changed = False

        def field(name, value, setter, *args, exact=False):
            nonlocal changed
            old = history.get(name)
            source = old[0] if old and old[1] == value else value
            new = language.tr(source, exact=exact)
            if new != value:
                setter(*args, new)
            if new != source:
                if not old or old != [source, new]:
                    history[name] = [source, new]
                    changed = True
            elif old:
                del history[name]
                changed = True

        if isinstance(w, QAction):
            if w.menu() is None:
                field("action", w.text(), w.setText)
                field("tip", w.toolTip(), w.setToolTip)
        else:
            field("tip", w.toolTip(), w.setToolTip)
            field("accessible", w.accessibleName(), w.setAccessibleName)
            if isinstance(w, QMenu):
                field("menu", w.title(), w.setTitle)
            elif w.isWindow():
                if w is not self.owner or not w.a.items:
                    field("window", w.windowTitle(), w.setWindowTitle)
            if w.property("keepText"):
                pass
            elif isinstance(w, (QLabel, QAbstractButton)):
                field("label", w.text(), w.setText)
            elif isinstance(w, QGroupBox):
                field("group", w.title(), w.setTitle)
            elif isinstance(w, QLineEdit):
                field("hint", w.placeholderText(), w.setPlaceholderText)
            elif isinstance(w, QComboBox) and not w.isEditable():
                exact = not w.property("translateFragments")
                with QSignalBlocker(w):
                    for i in range(w.count()):
                        field(str(i), w.itemText(i), w.setItemText, i, exact=exact)
            elif isinstance(w, QTabBar):
                for i in range(w.count()):
                    field(str(i), w.tabText(i), w.setTabText, i)
            elif isinstance(w, QListWidget) and w.property("translateItems"):
                for i in range(w.count()):
                    item = w.item(i)
                    field(str(i), item.text(), item.setText, exact=True)
            elif isinstance(w, QTreeWidget) and w is getattr(self.owner, "tree", None):
                for i in range(w.topLevelItemCount()):
                    item = w.topLevelItem(i)
                    field(str(i), item.text(0), item.setText, 0)
            elif isinstance(w, QTableWidget):
                with QSignalBlocker(w):
                    for i in range(w.columnCount()):
                        item = w.horizontalHeaderItem(i)
                        if item:
                            field(str(i), item.text(), item.setText, exact=True)
                    for i in w.property("translateStatusColumns") or []:
                        for j in range(w.rowCount()):
                            item = w.item(j, i)
                            if item:
                                field(f"{i}/{j}", item.text(), item.setText, exact=True)
        if changed:
            w.setProperty("_ablateMessages", history)


def apply(window, code, translations=None):
    language.activate(code, translations)
    if not hasattr(window, "_translator"):
        window._translator = Translator(window)
    window._translator.refresh()
