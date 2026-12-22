"""Host-owned command routing. Plugins never receive Qt objects or callbacks."""
from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import QComboBox, QWidget

from laicp import extensions, sci_runtime
from .controls import label, lay, row
from .dialogs import settings
from laicp.language import tr

ROUTES = {"intervals": "Авто · интервалы", "quality": "QA/QC · серия"}
MISSING = "Выбранный плагин недоступен. Проверьте права или выберите встроенный метод в настройках обработки."


def available(manager, name, method):
    obj = manager.host.scientific.get(name)
    if not obj or obj.manifest["method"] != method:
        return False
    rights = ["ui.menu", *sci_runtime.rights(obj)]
    if method == "intervals":
        rights.append("project.apply")
    try:
        manager.require(name, *rights)
    except (ValueError, OSError):
        return False
    return True


def dispatch(owner, method):
    """False asks the caller to run its normal algorithm. Never silently change providers."""
    key = settings().value("commands/" + method, "", type=str)
    if not key:
        return False
    name, _, digest = key.partition("@")
    try:
        manager = extensions.controller()
        if (not available(manager, name, method)
                or manager.host.scientific[name].sha256 != digest):
            owner.message(tr(MISSING))
            return True
        manager.host.verify(name)
    except (OSError, ValueError) as exc:
        owner.message(str(exc))
        return True
    owner.run_extension(name, method)
    return True


class Routes(QWidget):
    changed = Signal()

    def __init__(self, manager):
        super().__init__()
        self.manager, self.boxes = manager, {}
        col = lay(self, 9, 8, True)
        col.addWidget(label("Команды интерфейса", "heading"))
        col.addWidget(label("Выберите, что откроется по кнопке. Плагин предложит результат для проверки.", "sub", True))
        for method, text in ROUTES.items():
            box = self.boxes[method] = QComboBox()
            box.setAccessibleName(text)
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(18)
            line = row(label(text), box)
            line.layout().setStretch(1, 1)
            col.addWidget(line)
            box.activated.connect(lambda _, m=method: self.save(m))
        self.note = label("", "sub", True)
        col.addWidget(self.note)
        self.refresh()

    def refresh(self):
        missing = False
        for method, box in self.boxes.items():
            selected = settings().value("commands/" + method, "", type=str)
            with QSignalBlocker(box):
                box.clear()
                box.addItem(tr("Встроенный метод"), "")
                for name, obj in self.manager.host.scientific.items():
                    if available(self.manager, name, method):
                        box.addItem(obj.manifest["title"] + " · " + obj.version, name + "@" + obj.sha256)
                if box.findData(selected) < 0:
                    missing = True
                    box.addItem(tr("Недоступен") + " · " + selected.partition("@")[0], selected)
                    box.model().item(box.count()-1).setEnabled(False)
                box.setCurrentIndex(box.findData(selected))
        self.note.setText(tr(MISSING) if missing else "")
        self.note.setVisible(missing)

    def save(self, method):
        store = settings()
        store.setValue("commands/" + method, self.boxes[method].currentData())
        store.sync()
        self.refresh()
        if store.status() != store.Status.NoError:
            self.note.setText(tr("Не удалось сохранить настройки интерфейса."))
            self.note.show()
            return
        self.changed.emit()
