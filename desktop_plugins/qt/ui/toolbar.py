"""Fit complete groups of toolbar labels, keeping the leftmost groups first."""

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QLayout


class ResponsiveToolbar(QObject):
    def __init__(self, toolbar_widget, button_groups):
        super().__init__(toolbar_widget)
        self._bar = toolbar_widget
        self._groups = [[b for b in group if b.text()] for group in button_groups]
        self._original = {b: b.text() for group in self._groups for b in group}
        self._labels = self._original.copy()
        self._widths = []
        for b, label in self._labels.items():
            if not b.toolTip():
                b.setToolTip(label)
            if not b.accessibleName():
                b.setAccessibleName(b.toolTip())
        toolbar_widget.installEventFilter(self)
        self.refresh()

    def set_labels(self, transform):
        """Always translate from the original caption, even while in icon mode."""
        for b, original in self._original.items():
            label = transform(original)
            if b.toolTip() == self._labels[b]:
                b.setToolTip(label)
            if b.accessibleName() == self._labels[b]:
                b.setAccessibleName(label)
            self._labels[b] = label
        self.refresh()

    def _show_labels(self, count):
        changed = False
        for i, group in enumerate(self._groups):
            for b in group:
                text = self._labels[b] if i < count else ""
                if b.text() != text:
                    b.setText(text)
                    changed = True
        if changed:
            self._invalidate()

    def _invalidate(self):
        # A QFrame around each group normally defers propagation of size
        # changes until the next event loop iteration. Measure synchronously.
        for layout in reversed(self._bar.findChildren(QLayout)):
            layout.invalidate()
            parent = layout.parentWidget()
            if parent is not None and parent is not self._bar:
                parent.updateGeometry()

    def refresh(self):
        """Measure the real nested layout once per style, font or language change."""
        self._bar.ensurePolished()
        self._invalidate()
        self._widths = []
        for n in range(len(self._groups) + 1):
            self._show_labels(n)
            self._widths.append(self._bar.sizeHint().width())
        # Otherwise a parent layout may refuse to shrink below the *expanded*
        # minimum size before we can even receive the first resize.
        self._bar.setMinimumWidth(self._widths[0])
        self._fit()

    def _fit(self):
        width = self._bar.width()
        count = max((i for i, w in enumerate(self._widths) if w <= width), default=0)
        self._show_labels(count)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Show:
            self.refresh()
        elif event.type() == QEvent.Type.Resize and self._widths:
            self._fit()
        return False
