"""Render the application's laser log preview and apply the reviewed entries."""

from pathlib import Path

from PySide6.QtCore import QIODevice, QSaveFile
from PySide6.QtWidgets import QFileDialog, QTableWidgetItem

from .dialogs import Dialog
from .controls import button, label, lay, row, table
from laicp import folders
from laicp.desktop_api import ActionRequest
from laicp.language import tr
from laicp.laser_log import FIELDS, LIMIT


class LaserDialog(Dialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.log = None
        self.setWindowTitle("Синхронизация с журналом лазера")
        self.resize(min(1080, self.screen().availableGeometry().width()-36), 560)
        root = lay(self, 15, 10, True)
        root.addWidget(row(label("Журнал лазера", "heading"), None,
                           button("Сохранить шаблон…", self.save_template), button("Открыть CSV или TSV…", self.open_file)))
        root.addWidget(label("UTF-8 · name, start_s, end_s, laser_hz, speed_um_s", "teal"))
        root.addWidget(label("Имя измерения и две границы сигнала в секундах по оси отдельной записи. "
                             "Частота в Гц и скорость профиля в мкм/с необязательны. "
                             "Разделитель — запятая, точка с запятой или табуляция.", "sub", True))
        self.table = table(["Имя", "Было, с", "Журнал, с", "По отсчётам, с", "Гц", "мкм/с", "Проверка"],
                           "laser", (158, 133, 134, 135, 62, 70, 235), (6,))
        self.table.setEditTriggers(self.table.EditTrigger.NoEditTriggers)
        root.addWidget(self.table, 1)
        root.addWidget(label("Совпадение по имени без учёта регистра. Фон сохраняется. "
                             "Границы привязываются к ближайшим отсчётам без смещения времени. "
                             "Изменённые окна требуют проверки, прежние снимки плагинов перестают действовать.",
                             "sub", True))
        self.note = label("Откройте журнал для проверки совпадений.", "sub", True)
        root.addWidget(self.note)
        self.apply_button = button("Применить совпадения", self.commit, "primary")
        self.apply_button.setEnabled(False)
        root.addWidget(row(None, button("Отмена", self.reject), self.apply_button))

    def read(self, payload):
        self.log = None
        self.apply_button.setEnabled(False)
        self.table.setRowCount(0)
        try:
            log = payload.decode("utf-8-sig")
        except UnicodeError as exc:
            raise ValueError("Нужен журнал CSV или TSV в кодировке UTF-8.") from exc
        rows = self.owner.contract.dispatch("preview_laser_log", log=log)
        self.log = log
        self.version = self.owner.contract.version
        self.table.setRowCount(len(rows))
        count = 0
        for j, row_data in enumerate(rows):
            entry = row_data["record"]
            count += int(row_data["index"] is not None)
            for k, text in enumerate((entry["name"], row_data["old"], entry["start_s"]+" – "+entry["end_s"],
                                      row_data["new"], entry.get("laser_hz"), entry.get("speed_um_s"),
                                      tr(row_data["error"] or "Будет применено"))):
                cell = QTableWidgetItem(text or "—")
                cell.setToolTip(cell.text())
                self.table.setItem(j, k, cell)
        self.apply_button.setEnabled(bool(count))
        self.note.setText(tr("Будет изменено") + f"  {count}   ·   " + tr("Пропущено") + f"  {len(rows)-count}")

    def open_file(self):
        name, _ = QFileDialog.getOpenFileName(self, tr("Журнал лазера"), str(folders.last("import")),
                                               "CSV / TSV (*.csv *.tsv *.txt)")
        if name:
            self.apply_button.setEnabled(False)
            self.log = None
            try:
                with Path(name).open("rb") as stream:
                    self.read(stream.read(LIMIT+1))
                folders.remember("import", name)
            except (ValueError, OSError) as exc:
                self.note.setText(tr(str(exc)))

    def save_template(self):
        name, _ = QFileDialog.getSaveFileName(self, tr("Шаблон журнала лазера"),
                                               str(folders.last("export")/"laser.csv"), "CSV (*.csv)")
        if name:
            file = QSaveFile(name)
            data = (";".join(FIELDS)+"\r\n").encode("utf-8-sig")
            if not file.open(QIODevice.OpenModeFlag.WriteOnly) or file.write(data) != len(data) or not file.commit():
                self.note.setText(file.errorString())
                return
            folders.remember("export", name)

    def commit(self):
        if not self.apply_button.isEnabled() or self.log is None:
            return
        try:
            self.owner.contract.dispatch(ActionRequest("apply_laser_log", {"log": self.log}, self.version))
        except ValueError as exc:
            self.note.setText(tr(str(exc)))
            return
        self.owner.refresh()
        self.accept()
