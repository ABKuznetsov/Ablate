"""Qt controls for the shared plugin authoring form."""
from pathlib import Path

from PySide6.QtCore import qVersion
from PySide6.QtWidgets import QCheckBox, QFileDialog, QFormLayout, QGroupBox, QLineEdit, QPlainTextEdit, QScrollArea, QWidget

from laicp import plugin_authoring as authoring
from laicp.file_io import write_file
from .controls import button, label, lay, row
from .dialogs import Dialog


class PluginAuthor(Dialog):
    def __init__(self, parent, lang):
        super().__init__(parent)
        self.owner = parent
        self.lang = lang
        self.setWindowTitle(self.text(authoring.TITLE))
        screen = self.screen().availableGeometry()
        self.resize(min(940, screen.width()-60), min(590, screen.height()-80))
        self.setSizeGripEnabled(True)
        frame = lay(self, 14, 8, True)
        form = QFormLayout()
        frame.addLayout(form)

        self.name = QLineEdit(self.text(("Мой плагин", "My plugin")))
        self.identifier = QLineEdit("my-plugin")
        for key, editor in (("name", self.name), ("id", self.identifier)):
            form.addRow(self.text(authoring.FORM_LABELS[key]), editor)
        self.brief = QPlainTextEdit()
        self.brief.setMaximumHeight(self.fontMetrics().lineSpacing() * 3 + 14)
        self.brief.setPlaceholderText(self.text(authoring.FORM_LABELS["optional"]))
        form.addRow(self.text(authoring.FORM_LABELS["brief"]), self.brief)

        choices = QGroupBox(self.text(authoring.FORM_LABELS["features"]))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        listing = QWidget()
        space = lay(listing, 6, 6, True)
        self.choices = {}
        for feature in authoring.FEATURES:
            mark = self.choices[feature.key] = QCheckBox(self.text(feature.title))
            mark.toggled.connect(self.refresh)
            space.addWidget(mark)
        space.addStretch()
        scroll.setWidget(listing)
        lay(choices, 4, 4, True).addWidget(scroll)
        instructions = QGroupBox(self.text(authoring.FORM_LABELS["tutorial"]))
        self.help = QPlainTextEdit(readOnly=True)
        lay(instructions, 6, 6, True).addWidget(self.help)
        layout = row(choices, instructions)
        layout.layout().setStretch(1, 2)
        frame.addWidget(layout, 1)

        self.message = label("", "sub", True)
        frame.addWidget(self.message)
        self.guide = button(self.text(authoring.FORM_LABELS["guide"]), lambda: self.save(False))
        self.sdk = button(self.text(authoring.FORM_LABELS["sdk"]), lambda: self.save(True), "primary")
        self.close_button = button(self.text(("Закрыть", "Close")), self.reject)
        from .controls import combo
        self.sdk_format = combo(authoring.SDK_FORMATS, "zip")
        self.sdk_format.setAccessibleName(self.text(authoring.SDK_FORMAT_LABEL))
        frame.addWidget(row(self.guide, self.sdk, label(self.text(authoring.SDK_FORMAT_LABEL)), self.sdk_format,
                            None, self.close_button))
        self.refresh()

    def text(self, pair):
        return authoring.local(pair, self.lang)

    def selected(self):
        return [key for key, widget in self.choices.items() if widget.isChecked()]

    def refresh(self):
        chosen = self.selected()
        self.help.setPlainText(authoring.tutorial(chosen, self.lang))
        self.guide.setEnabled(bool(chosen))
        self.sdk.setEnabled(bool(chosen))
        self.message.clear()

    def save(self, for_ai):
        try:
            draft = authoring.draft(self.name.text(), self.identifier.text(), self.selected(),
                                    self.brief.toPlainText(), self.lang)
            format = self.sdk_format.currentData()
            suffix = "." + format if for_ai else ".md"
            filename = draft.identifier + ("-sdk" if for_ai else "-guide") + suffix
            path, _ = QFileDialog.getSaveFileName(
                self, self.text(authoring.FORM_LABELS["sdk" if for_ai else "guide"]), filename,
                f"{format.upper()} (*{suffix})" if for_ai else "Markdown (*.md)")
            if not path:
                return None
            if Path(path).suffix.casefold() != suffix:
                raise ValueError(self.text(("Выберите файл с расширением ", "Use the extension ")) + suffix)
            context = self.context()
            data = authoring.sdk(draft, context, format=format) if for_ai else authoring.instructions(draft, context).encode("utf-8")
            write_file(path, data)
            self.message.setText(self.text(("Сохранено", "Saved")) + " · " + path)
            return Path(path)
        except (OSError, ValueError, KeyError) as exc:
            self.message.setText(str(exc))
            return None

    def context(self):
        from laicp.qt_plugin import state
        digest = self.__class__.__module__.split(".")[0].removeprefix("_ablate_qt_")
        installed = state()
        pin = next((p for p in (installed.selected, installed.bundled, installed.previous)
                    if p and p.sha256 == digest), None)
        frontend = dict(id="shell-qt", version=pin.version if pin else None, language=self.lang,
                        toolkit="Qt", toolkit_version=qVersion(), package_sha256=digest)
        return authoring.capture(self.owner.contract.layout, frontend=frontend)

