"""Select releases in the UI and process exactly one plugin at a time."""
from collections import Counter, deque

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import QCheckBox, QPlainTextEdit, QTableWidgetItem

from . import extensions, plugin_catalogue, sci_dialog, sci_package, update_dialog
from .controls import button, label, lay, row, table
from .core_dialog import _WORKER
from .dialogs import Dialog
from .language import tr


def _install(offer, *, path=None, blob=None, signer=None):
    """Recheck pins after user interaction, including changes while the card was open."""
    manager = extensions.controller()
    if plugin_catalogue.pending((offer,)) != (offer,):
        raise ValueError("Состав плагинов изменился. Проверьте обновления ещё раз.")
    asset = offer.asset
    if offer.scientific:
        extensions.install_scientific(manager, blob, signer)
    else:
        manager.change(asset.id, "install", path, asset.sha256)
    if asset.id in manager.errors:
        raise ValueError(manager.errors[asset.id])
    # Some first-install data packs can also be the bundled fallback on disk.
    # A user-initiated download must never inherit their factory defaults.
    policy = manager.center.policy(asset.id)
    if policy["active"] or policy["grants"]:
        manager.configure(asset.id, False, [], {})
    pin = manager.host.verify(asset.id)
    if (pin.version, pin.sha256) != (asset.version, asset.sha256):
        raise ValueError("Установленный пакет не совпадает с выбранным.")
    return "installed", None


def _fetch(offer, installed):
    asset = offer.asset
    path = plugin_catalogue.download(asset, update_dialog.CACHE / asset.sha256)
    if not offer.scientific:
        return _install(offer, path=path) if installed else ("saved", str(path))
    # Bind the card to the bytes actually displayed and install those same bytes.
    blob = sci_package.read(path)
    obj = sci_package.parse(blob)
    if (obj.sha256, obj.manifest["id"], obj.version, obj.fingerprint) != (
            asset.sha256, asset.id, asset.version, asset.signer_sha256):
        raise ValueError("Пакет изменился после проверки.")
    return "trust", (obj, blob)


_STATUS = {"installed": "Установлен", "saved": "Файл сохранён", "skipped": "Пропущен", "error": "Ошибка"}


class PluginOffers(Dialog):
    def __init__(self, center, offers):
        super().__init__(center)
        self.center = center
        self.offers = tuple(offers)
        self.completed = set()
        self.messages = {}
        self.queue = deque()
        self.current = None
        self.timer = QTimer(self, interval=60)
        self.timer.timeout.connect(self._poll)
        self.setWindowTitle("Новые плагины и обновления")
        self.setSizeGripEnabled(True)
        area = self.screen().availableGeometry()
        self.resize(min(1080, area.width()-30), min(530, area.height()-70))
        col = lay(self, 12, 8, True)
        self.select_all = QCheckBox("Выбрать все")
        self.count = label("", "sub")
        col.addWidget(row(self.select_all, self.count, None, label("GitHub Releases", "sub")))
        self.table = table(["", "Тип", "Плагин", "Текущая", "Доступная", "Описание", "Статус"],
                           "plugins.offers", (34, 96, 130, 76, 84, 150, 114), (2, 5))
        self.table.setWordWrap(False)
        self.table.setProperty("translateStatusColumns", [1, 6])
        self.table.setEditTriggers(self.table.EditTrigger.NoEditTriggers)
        self.table.setRowCount(len(self.offers))
        col.addWidget(self.table, 3)
        for i, offer in enumerate(self.offers):
            asset = offer.asset
            choice = QTableWidgetItem()
            choice.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            choice.setCheckState(Qt.Unchecked)
            choice.setData(Qt.AccessibleTextRole, offer.title)
            self.table.setItem(i, 0, choice)
            fields = ("Обновление" if offer.current else "Новый", offer.title, offer.current or "—",
                      asset.version, " ".join(asset.summary.split()) or "—", "—")
            for j, text in enumerate(fields, 1):
                cell = QTableWidgetItem(text)
                if j in (3, 4):
                    cell.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(i, j, cell)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMinimumHeight(78)
        col.addWidget(self.details, 1)
        col.addWidget(label("После установки плагины выключены. Выберите разрешения и включите их в центре плагинов.",
                            "sub", True))
        if center.installed and any(o.asset.id == "lang-ru" and o.current for o in self.offers):
            col.addWidget(label("При обновлении lang-ru интерфейс переключится на английский. "
                                "Чтобы вернуть русский, разрешите перевод и включите lang-ru.", "sub", True))
        if not center.installed and any(not o.scientific for o in self.offers):
            col.addWidget(label("При запуске из исходников пакеты .whl можно только скачать.", "sub", True))
        self.note = label("", "sub", True)
        self.install_button = button("Установить выбранные", self.install_selected, "primary")
        self.close_button = button("Закрыть", self.reject)
        col.addWidget(row(self.note, None, self.install_button, self.close_button))
        self.table.currentCellChanged.connect(self._details)
        self.table.cellChanged.connect(self._changed)
        self.select_all.clicked.connect(self._toggle_all)
        self.table.setCurrentCell(0, 0)
        self._changed()

    def is_busy(self):
        return self.current is not None

    def reject(self):
        if not self.is_busy():
            super().reject()

    def _details(self, *_):
        i = self.table.currentRow()
        if i >= 0:
            offer = self.offers[i]
            asset = offer.asset
            info = [self.messages.get(i), offer.title + "  ·  " + asset.name, "SHA-256  " + asset.sha256, asset.summary]
            self.details.setPlainText("\n".join(filter(None, info)))

    def _selected(self):
        return [i for i in range(len(self.offers)) if self.table.item(i, 0).checkState() == Qt.Checked
                and i not in self.completed]

    def _toggle_all(self, checked):
        with QSignalBlocker(self.table):
            for i in range(len(self.offers)):
                if i not in self.completed:
                    self.table.item(i, 0).setCheckState(Qt.Checked if checked else Qt.Unchecked)
        self._changed()

    def _changed(self, _=None, column=0):
        if column != 0 or self.is_busy():
            return
        selected = self._selected()
        remaining = len(self.offers) - len(self.completed)
        self.select_all.setEnabled(bool(remaining))
        self.select_all.setChecked(bool(selected) and len(selected) == remaining)
        self.count.setText(f"{tr('Выбрано')}  {len(selected)} / {remaining}")
        self.install_button.setEnabled(bool(selected))
        candidates = selected or range(len(self.offers))
        save_only = not self.center.installed and not any(self.offers[i].scientific for i in candidates)
        self.install_button.setText(tr("Скачать выбранные" if save_only else "Установить выбранные"))

    def install_selected(self):
        if self.is_busy() or not (selected := self._selected()):
            return
        self.queue = deque(selected)
        self.counts = Counter()
        self.failed = []
        self.table.setEnabled(False)
        self.select_all.setEnabled(False)
        self.install_button.setEnabled(False)
        self.close_button.setEnabled(False)
        self._next()

    def _next(self):
        if self.queue:
            self.current = self.queue.popleft()
            offer = self.offers[self.current]
            self.table.setCurrentCell(self.current, 0)
            self.messages.pop(self.current, None)
            self._details()
            done = sum(self.counts.values())
            self.note.setText(f"{done+1} / {done+1+len(self.queue)}  ·  {offer.asset.id}")
            self.table.item(self.current, 6).setText(tr("Проверка…"))
            self.future = _WORKER.submit(_fetch, offer, self.center.installed)
            self.timer.start()
            return
        self.current = None
        self.table.setEnabled(True)
        self.close_button.setEnabled(True)
        self._changed()
        summary = "  ·  ".join(f"{tr(title)} {self.counts[key]}" for key, title in (
            ("installed", "Установлено"), ("saved", "Скачано"), ("skipped", "Пропущено"),
            ("error", "Ошибок")) if self.counts[key])
        self.note.setText(summary)
        self.center.note.setText(summary)
        if self.failed:
            self.table.setCurrentCell(self.failed[0], 0)
        self._details()

    def _poll(self):
        if not self.future.done():
            return
        self.timer.stop()
        i = self.current
        offer = self.offers[i]
        try:
            state, message = self.future.result()
            if state == "trust":
                obj, blob = message
                card = sci_dialog.MethodCard(self, self.center.manager, obj, blob)
                try:
                    trusted = card.exec() and card.trust.isChecked()
                finally:
                    card.deleteLater()
                if trusted:
                    self.table.item(i, 6).setText(tr("Установка…"))
                    self.future = _WORKER.submit(_install, offer, blob=blob, signer=obj.fingerprint)
                    self.timer.start()
                    return
                state, message = "skipped", None
            if state == "installed":
                self.center.refresh_layers(offer.asset.id)
                self.table.item(i, 3).setText(offer.asset.version)
        except Exception as exc:
            self.failed.append(i)
            state, message = "error", tr(str(exc) or "Не удалось выполнить операцию.")
        self.future = None
        self.counts[state] += 1
        self.messages[i] = message
        self.table.item(i, 6).setText(tr(_STATUS[state]))
        choice = self.table.item(i, 0)
        choice.setCheckState(Qt.Unchecked)
        if state in ("installed", "saved"):
            self.completed.add(i)
            choice.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        self._next()
