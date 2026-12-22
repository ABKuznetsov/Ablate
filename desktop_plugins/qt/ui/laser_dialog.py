"""Import a local-time laser log. The file never defines a clock offset or a background."""
from collections import Counter, defaultdict
from copy import deepcopy
import csv
from io import StringIO
from math import isfinite
from pathlib import Path

from PySide6.QtCore import QIODevice, QSaveFile
from PySide6.QtWidgets import QFileDialog, QTableWidgetItem

from .dialogs import Dialog
from laicp import folders
from laicp.analysis import Analysis
from .controls import button, label, lay, row, table
from laicp.integration import _nearest
from laicp.language import tr
from laicp.masks import validate_masks
from laicp.series import positive, require, validate

FIELDS = ("name", "start_s", "end_s", "laser_hz", "speed_um_s")
LIMIT = 4 * 1024**2


def parse_log(payload):
    require(len(payload) <= LIMIT, "Журнал должен быть не больше 4 МиБ.")
    try:
        text = payload.decode("utf-8-sig")
        first = text.partition("\n")[0]
        delimiter = next((c for c in ("\t", ";", ",") if c in first), ",")
        reader = csv.reader(StringIO(text, newline=""), delimiter=delimiter, strict=True)
        keys = [x.strip().lower() for x in next(reader, [])]
        require(set(FIELDS[:3]) <= set(keys) <= set(FIELDS) and len(keys) == len(set(keys)),
                "Проверьте заголовок журнала. Обязательны name, start_s и end_s.")
        entries = []
        for values in reader:
            if not values:
                continue
            require(len(values) == len(keys), "Число столбцов в строке журнала не совпадает с заголовком.")
            entries.append(dict(zip(keys, (v.strip() for v in values))))
            require(len(entries) <= 5000, "Допускается до 5000 строк журнала.")
        require(entries, "Заполните журнал лазера.")
        return entries
    except (csv.Error, UnicodeError) as exc:
        raise ValueError("Нужен журнал CSV или TSV в кодировке UTF-8.") from exc


def _number(text):
    try:
        value = float(text.replace(",", "."))
        require(isfinite(value), "Нужно конечное число.")
        return value
    except ValueError as exc:
        raise ValueError("Проверьте числовые поля журнала.") from exc


def plan(a, entries):
    by_name = defaultdict(list)
    for i, item in enumerate(a.items):
        by_name[item["name"].strip().casefold()].append(i)
    names = Counter(r["name"].casefold() for r in entries)
    report, settings = [], deepcopy(a.settings)
    check_profiles = []
    for record in entries:
        name = record["name"].casefold()
        row_data = dict(record=record, index=None, old="", new="", error="")
        report.append(row_data)
        try:
            require(name and name in by_name, "Нет совпадения имени.")
            require(names[name] == len(by_name[name]) == 1, "Имя неоднозначно.")
            i = by_name[name][0]
            old = a.items[i]
            require(old.get("role") != "blank" and old.get("included", True), "Холостая или исключённая запись.")
            times = a.trace(i)["time"]
            row_data["old"] = " – ".join(f"{times[j]:.7g}" for j in old["signal"])
            start, end = (_number(record[key]) for key in FIELDS[1:3])
            require(times[0] <= start < end <= times[-1], "Проверьте порядок и пределы времени записи.")
            lo, hi = _nearest(times, start), _nearest(times, end)
            require(lo < hi, "В окне меньше двух отсчётов.")
            require(hi < old["bg"][0] or lo > old["bg"][1], "Пересечение с фоном.")
            item = dict(old, signal=[lo, hi])
            if record.get("laser_hz"):
                item["laser"] = _number(record["laser_hz"])
                require(positive(item["laser"]), "Частота должна быть положительной.")
            if record.get("speed_um_s"):
                require(old["kind"] == "profile", "Скорость применима только к профилям.")
                item["speed"] = _number(record["speed_um_s"])
                require(positive(item["speed"]), "Скорость должна быть положительной.")
            row_data["new"] = " – ".join(f"{times[j]:.7g}" for j in (lo, hi))
            require(item != old, "Без изменений.")
            if item["signal"] != old["signal"]:
                item["auto"] = True
            validate_masks(item, a.trace(i)["channels"])
            if item.get("periods"):
                check_profiles.append(row_data)
            settings["items"][i] = item
            row_data["index"] = i
        except ValueError as exc:
            row_data["error"] = str(exc)
    if check_profiles:
        trial = Analysis(a.raw, dict(settings, items=settings["items"].copy()))
        for row_data in check_profiles:
            i = row_data["index"]
            try:
                trial.profile(i, trial.items[i]["periods"])
            except ValueError as exc:
                settings["items"][i] = deepcopy(a.items[i])
                row_data.update(error=str(exc), index=None)
    validate(a.raw, settings)
    return report, settings


class LaserDialog(Dialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner, self.original = owner, owner.session.analysis
        self.settings = None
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
        self.settings = None
        self.apply_button.setEnabled(False)
        self.table.setRowCount(0)
        rows, self.settings = plan(self.original, parse_log(payload))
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
            self.settings = None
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
        if not self.apply_button.isEnabled() or self.settings is None:
            return
        if self.owner.session.analysis is not self.original:
            self.note.setText(tr("Проект изменился. Откройте журнал заново."))
            return
        try:
            self.owner.session.edit(self.settings)
        except ValueError as exc:
            self.note.setText(tr(str(exc)))
            return
        self.owner.refresh()
        self.accept()
