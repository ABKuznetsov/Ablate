"""Qt rendering of the shared handbook, calculation explanations and reading pages."""
from html import escape

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractItemView, QApplication, QComboBox, QFrame, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QMenuBar, QPlainTextEdit, QSplitter, QTabBar, QTableWidget, QTableWidgetItem,
    QTextBrowser, QWidget,
)
from shiboken6 import isValid

from laicp import help_model, result_explanation as calculation
from laicp.language import tr
from .controls import button, label, lay, row
from .dialogs import Dialog
from .style import colors


_MOUSE = {QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick, QEvent.ContextMenu}
_KEYS = {QEvent.KeyPress, QEvent.KeyRelease, QEvent.ShortcutOverride}
_HELP_EVENTS = _MOUSE | _KEYS | {QEvent.Enter, QEvent.MouseMove, QEvent.HoverMove, QEvent.Wheel, QEvent.ToolTip}


class ContextHelp(QObject):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.enabled = False
        self.handbook = self.card = None

    @property
    def lang(self):
        return self.owner.ui_language

    def text(self, key):
        return calculation.word(self.lang, *help_model.UI_TEXT[key])

    def invoke(self, section, **request):
        commands = self.owner.contract.ui["help"]
        kind = commands["calculation"]["readings"] if section == "readings" else commands[section]["command"]
        return self.owner.contract.dispatch(kind, **request)

    def attach(self, menu):
        spec = self.owner.contract.ui["help"]["inspect"]
        self.action = self.owner.action(menu, help_model.label(spec, self.lang), self.toggle, spec["shortcut"])
        self.action.setProperty("actionId", "help_context_toggle")
        self.action.setCheckable(True)
        self.action.setShortcutContext(Qt.ApplicationShortcut)
        self.button = self.owner.buttons[spec.get("toolbar_action", "help")]
        self.button.setCheckable(True)

    def toggle(self):
        self.set_enabled(not self.enabled)

    def set_enabled(self, enabled):
        if self.enabled == enabled:
            return
        self.enabled = enabled
        app = QApplication.instance()
        if enabled:
            app.installEventFilter(self)
            app.setOverrideCursor(Qt.WhatsThisCursor)
            self.owner.statusBar().showMessage(self.text("on"), 0)
        else:
            app.removeEventFilter(self)
            app.restoreOverrideCursor()
            if self.card is not None:
                self.card.dismiss()
            self.owner.statusBar().clearMessage()
        self.action.setChecked(enabled)
        self.button.setChecked(enabled)
        if self.handbook is not None:
            self.handbook.update_mode()

    def _parent(self):
        active = QApplication.activeModalWidget()
        return active if active is not None and self.owner.isAncestorOf(active) else self.owner

    def show(self, target=None, *, caption="", note=""):
        parent = self._parent()
        if self.handbook is None:
            self.handbook = Handbook(parent, self)
            self.handbook.destroyed.connect(lambda: setattr(self, "handbook", None))
        elif self.handbook.parentWidget() is not parent:
            self.handbook.setParent(parent, Qt.Dialog)
        if target is not None:
            self.handbook.open_topic(target, caption, note)
        self.handbook.show()
        self.handbook.raise_()
        return self.handbook

    def _panel(self, parent):
        if self.card is not None and self.card.parentWidget() is not parent:
            self.card.dismiss()
            self.card.deleteLater()
            self.card = None
        if self.card is None:
            card = self.card = HelpCard(parent, self)
            card.destroyed.connect(lambda: setattr(self, "card", None) if self.card is card else None)
        return self.card

    def _card(self, parent=None, anchor=None, point=None):
        parent = parent or (anchor.window() if anchor is not None else self._parent())
        card = self._panel(parent)
        if point is None:
            point = anchor.mapToGlobal(anchor.rect().center()) if anchor is not None else QCursor.pos()
        card.point = parent.mapFromGlobal(point)
        card.highlight(anchor)
        return card

    def inspect(self, target, parent=None, *, anchor=None, point=None, caption="", note=""):
        article = self.invoke("inspect", target=str(target)[:256])
        return self._card(parent, anchor, point).article(article, caption, note)

    def explain(self, selection, parent=None, *, anchor=None, point=None):
        target = selection.get("target")
        caption, note = selection.get("caption", ""), selection.get("note", "")
        if target is None:
            return self.inspect(selection["topic"], parent, anchor=anchor, point=point, caption=caption, note=note)
        try:
            report = self.invoke("calculation", target=target)
        except (ValueError, KeyError, OSError, RuntimeError, ArithmeticError) as exc:
            return self.inspect(selection["topic"], parent, anchor=anchor, point=point, caption=caption, note=str(exc))
        return self._card(parent, anchor, point).calculation(report, note)

    def _target(self, widgets, point, *, resolve_cell=True):
        for widget in widgets:
            if isinstance(widget, QMenu):
                action = widget.actionAt(widget.mapFromGlobal(point))
                key = (action.property("actionId") or action.property("helpTopic") or action.text()) if action else "help"
                return None, str(key)
            if pick := getattr(widget, "_help_cell", None):
                idx = widget.indexAt(widget.viewport().mapFromGlobal(point))
                if resolve_cell and idx.isValid():
                    return widget, pick(idx)
                return widget, widget.property("helpTopic") or "results"
            if isinstance(widget, QTabBar):
                i = widget.tabAt(widget.mapFromGlobal(point))
                if i >= 0:
                    return widget, str(widget.tabText(i))
            key = widget.property("actionId") or widget.property("helpTopic")
            if key:
                return widget, str(key)
            if isinstance(widget, QAbstractButton) and widget.text():
                return widget, widget.text().replace("&", "").strip()
            if isinstance(widget, (QComboBox, QLineEdit)) and widget.accessibleName():
                return widget, widget.accessibleName()
        return widgets[0] if widgets else self.owner, "help"

    def _at_point(self, parent, point, fallback):
        node = parent.childAt(parent.mapFromGlobal(point)) or fallback
        chain = []
        while node is not None and node is not self.owner:
            if getattr(node, "_help_window", False) or node is self.button:
                return None
            chain.append(node)
            node = node.parentWidget()
        return chain

    def eventFilter(self, watched, event):
        if not self.enabled or not isinstance(watched, QWidget) or not isValid(watched) or not isValid(event):
            return False
        kind = event.type()
        if kind not in _HELP_EVENTS:
            return False
        widgets = []
        node = watched
        while node is not None and node is not self.owner:
            if getattr(node, "_help_window", False) or node is self.button:
                if kind == QEvent.KeyPress and event.key() == Qt.Key_Escape:
                    self.set_enabled(False)
                    return True
                return False
            widgets.append(node)
            node = node.parentWidget()
        if node is None:
            return False

        if kind in _KEYS:
            if kind == QEvent.KeyPress:
                if event.key() == Qt.Key_Escape or (event.key() == Qt.Key_F1 and event.modifiers() & Qt.ShiftModifier):
                    self.set_enabled(False)
                elif event.key() == Qt.Key_F1:
                    self.show()
            event.accept()
            return True
        if kind in _MOUSE:
            if isinstance(watched, QMenuBar):
                return False
            if isinstance(watched, QMenu) and kind != QEvent.ContextMenu:
                current = watched.actionAt(event.position().toPoint())
                if current and (current.menu() or current.property("actionId") in ("help", "help_context_toggle")):
                    return False
            if kind == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                point = event.globalPosition().toPoint()
                menu = isinstance(watched, QMenu)
                parent = self._parent() if menu else watched.window()
                chain = widgets if menu else self._at_point(parent, point, watched)
                if chain is None:
                    return True
                anchor, target = self._target(chain, point)
                if menu:
                    watched.close()
                if isinstance(target, dict):
                    self.explain(target, parent, anchor=anchor, point=point)
                else:
                    self.inspect(target, parent, anchor=anchor, point=point)
            return True
        if kind in (QEvent.Enter, QEvent.MouseMove, QEvent.HoverMove) and not isinstance(watched, (QMenu, QMenuBar)):
            point = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else QCursor.pos()
            parent = watched.window()
            chain = self._at_point(parent, point, watched)
            if chain is not None:
                anchor, _ = self._target(chain, point, resolve_cell=False)
                self._panel(parent).highlight(anchor)
        if kind in (QEvent.Wheel, QEvent.ToolTip):
            return True
        return False


class Handbook(Dialog):
    _help_window = True

    def __init__(self, parent, controller):
        super().__init__(parent, layout_key="help.handbook")
        self.controller = controller
        t = controller.text
        self.setWindowTitle(t("title"))
        self.resize(930, 630)
        self.setMinimumSize(580, 390)
        layout = lay(self, 10, 7, True)
        split = QSplitter()
        nav = QWidget()
        nav_layout = lay(nav, 0, 5, True)
        self.search = QLineEdit(placeholderText=t("search"))
        self.search.setAccessibleName(t("search"))
        self.search.setClearButtonEnabled(True)
        self.list = QListWidget()
        nav_layout.addWidget(self.search)
        nav_layout.addWidget(self.list, 1)
        split.addWidget(nav)
        page = QWidget()
        page_layout = lay(page, 6, 6, True)
        self.heading = QLabel()
        self.heading.setTextFormat(Qt.PlainText)
        self.heading.setObjectName("heading")
        self.box = QPlainTextEdit(readOnly=True)
        self.related = QComboBox()
        page_layout.addWidget(self.heading)
        page_layout.addWidget(self.box, 1)
        page_layout.addWidget(self.related)
        split.addWidget(page)
        split.setSizes([270, 650])
        split.setStretchFactor(1, 1)
        layout.addWidget(split, 1)
        self.mode = button("", controller.toggle)
        layout.addWidget(row(self.mode, None, button(t("close"), self.close)))
        self.list.currentItemChanged.connect(self._select)
        self.search.textChanged.connect(self.refresh)
        self.related.activated.connect(self._related)
        self.update_mode()
        self.refresh()

    def update_mode(self):
        spec = self.controller.owner.contract.ui["help"]["inspect"]
        self.mode.setText(self.controller.text("off") if self.controller.enabled else help_model.label(spec, self.controller.lang))
        self.mode.setToolTip(self.controller.text("on") if self.controller.enabled else spec["shortcut"])

    def refresh(self):
        current = self.list.currentItem()
        selected = current.data(Qt.UserRole) if current else None
        self.list.clear()
        for article in self.controller.invoke("browse", query=self.search.text()[:256]):
            item = QListWidgetItem(article["title"], self.list)
            item.setData(Qt.UserRole, article["id"])
            if article["id"] == selected:
                self.list.setCurrentItem(item)
        if self.list.currentItem() is None:
            self.list.setCurrentRow(0)
        if not self.list.count():
            self.heading.setText(self.controller.text("empty"))
            self.box.clear()
            self.related.hide()

    def _select(self, item, _prior):
        if item is not None:
            self.open_topic(item.data(Qt.UserRole))

    def _related(self, _index):
        self.open_topic(self.related.currentData())

    def open_topic(self, target, caption="", note=""):
        article = self.controller.invoke("inspect", target=str(target)[:256])
        self.heading.setText(article["title"])
        self.box.setPlainText("\n\n".join(filter(None, (tr(caption), tr(note), help_model.article_text(article)))))
        self.related.clear()
        for related in article["related"]:
            self.related.addItem(related["title"], related["id"])
        self.related.setPlaceholderText(calculation.word(self.controller.lang, "Связанные темы", "Related topics"))
        self.related.setCurrentIndex(-1)
        self.related.setVisible(self.related.count() > 0)


class HelpCard(QFrame):
    _help_window = True

    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller, self.anchor = controller, None
        self.expanded = False
        palette = colors()
        self.setObjectName("contextHelpCard")
        self.setStyleSheet("QFrame#contextHelpCard {background:" + palette["panel"] +
                           ";border:1px solid " + palette["border"] + ";border-radius:6px}")
        self.outline = QFrame(parent)
        self.outline._help_window = True
        self.outline.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.outline.setStyleSheet("border:2px solid " + palette["accent"] + ";border-radius:4px")
        self.destroyed.connect(self.outline.deleteLater)
        self.content_layout = lay(self, 8, 5, True)
        self.heading = label(wrap=True)
        self.heading.setStyleSheet("font-weight:600")
        self.content_layout.addWidget(row(self.heading, None, button(controller.text("close"), self.exit)))
        self.body = None
        parent.installEventFilter(self)

    def dismiss(self):
        self.hide()
        self.outline.hide()

    def exit(self):
        self.dismiss()
        self.controller.set_enabled(False)

    def eventFilter(self, watched, event):
        if watched is self.parentWidget() and event.type() == QEvent.Resize:
            if self.outline.isVisible():
                self.highlight(self.anchor)
            if self.isVisible():
                self.place_card(self.expanded)
        return False

    def highlight(self, anchor):
        self.anchor = anchor
        parent = self.parentWidget()
        if anchor is None or not isValid(anchor) or anchor is parent or not anchor.isVisible():
            self.outline.hide()
            return
        rect = anchor.rect().translated(anchor.mapTo(parent, anchor.rect().topLeft()))
        self.outline.setGeometry(rect.intersected(parent.rect()))
        self.outline.show()
        self.outline.raise_()
        self.raise_()

    def place_card(self, readings=False):
        self.expanded = readings
        parent = self.parentWidget()
        width = min((600 if readings else 418), max(1, parent.width()-16))
        height = min((386 if readings else 314), max(1, parent.height()-16))
        x, y = self.point.x(), self.point.y()
        left = x + 14 if x + width + 22 <= parent.width() else x - width - 14
        top = y + 16 if y + height + 24 <= parent.height() else y - height - 12
        self.setGeometry(max(8, min(left, parent.width()-width-8)), max(8, min(top, parent.height()-height-8)),
                         width, height)
        self.show()
        self.raise_()
        return self

    def _reset(self, title):
        self.heading.setText(title)
        if self.body is not None:
            self.content_layout.removeWidget(self.body)
            self.body.hide()
            self.body.deleteLater()
        self.body = QWidget(self)
        self.content_layout.addWidget(self.body, 1)
        return lay(self.body, 0, 5, True)

    def article(self, article, caption, note):
        layout = self._reset(article["title"])
        box = QTextBrowser()
        box.setOpenLinks(False)
        paragraphs = ["<p>" + escape(tr(value)) + "</p>" for value in (caption, note) if value]
        for section in article["sections"]:
            heading = "<b>" + escape(section["title"]) + "</b><br>" if section["title"] else ""
            paragraphs.append("<p>" + heading + escape(section["text"]).replace("\n", "<br>") + "</p>")
        box.setHtml("".join(paragraphs))
        layout.addWidget(box)
        return self.place_card()

    def calculation(self, report, note):
        layout = self._reset(report["title"])
        box = QPlainTextEdit(readOnly=True)
        text = calculation.explanation_text(report, self.controller.lang)
        box.setPlainText(text + ("\n\n" + tr(note) if note else ""))
        layout.addWidget(box, 1)
        tools = [None, button(self.controller.text("copy"),
                              lambda: QApplication.clipboard().setText(box.toPlainText()))]
        if report["sources"]:
            tools.insert(0, button(self.controller.text("readings"), lambda: self.readings(report, note)))
        layout.addWidget(row(*tools))
        return self.place_card()

    def readings(self, report, note):
        layout = self._reset(self.controller.text("readings"))
        layout.addWidget(ReadingPages(self.controller, report["sources"], lambda: self.calculation(report, note)))
        self.place_card(readings=True)


class ReadingPages(QWidget):
    def __init__(self, controller, sources, back):
        super().__init__()
        self.controller, self.sources = controller, sources
        t = controller.text
        layout = lay(self, 0, 5, True)
        self.source = QComboBox()
        for item in sources:
            self.source.addItem(item["title"])
        layout.addWidget(self.source)
        self.file = QLabel()
        self.file.setTextFormat(Qt.PlainText)
        self.file.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.file)
        self.grid = QTableWidget()
        self.grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
        layout.addWidget(self.grid, 1)
        self.status = QLabel()
        self.prev = button(t("previous"), lambda: self.load(self.offset - self.size))
        self.next = button(t("next"), lambda: self.load(self.offset + self.size))
        back_text = calculation.word(controller.lang, *help_model.UI_TEXT.get(
            "calculation", ("К расчёту", "Back to calculation")))
        layout.addWidget(row(self.prev, self.next, self.status, None, button(back_text, back)))
        self.source.currentIndexChanged.connect(lambda: self.load(0))
        self.load(0)

    def load(self, offset):
        source = self.sources[self.source.currentIndex()]
        self.file.setText(source["file"])
        try:
            page = self.controller.invoke("readings", source=source, offset=max(0, offset))
        except (ValueError, KeyError, OSError, RuntimeError, ArithmeticError) as exc:
            self.grid.setRowCount(0)
            self.prev.setEnabled(False)
            self.next.setEnabled(False)
            self.status.setText(str(exc))
            return
        self.offset, self.size = page["offset"], len(page["rows"])
        self.status.setText(f"{self.offset+1}–{self.offset+self.size} / {page['total']}")
        self.prev.setEnabled(self.offset > 0)
        self.next.setEnabled(self.offset + self.size < page["total"])
        self.grid.setColumnCount(len(page["columns"]))
        self.grid.setHorizontalHeaderLabels(page["columns"])
        self.grid.setRowCount(self.size)
        for i, values in enumerate(page["rows"]):
            for j, value in enumerate(values):
                self.grid.setItem(i, j, QTableWidgetItem(calculation.display(value)))
        self.grid.resizeColumnsToContents()
        self.grid.scrollToTop()

