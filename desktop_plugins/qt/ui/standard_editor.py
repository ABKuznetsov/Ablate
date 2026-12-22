"""Editable reference material with a read-only provenance and channel preview."""

from copy import deepcopy
from html import escape

from PySide6.QtCore import Qt, QSignalBlocker, QUrl, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QFormLayout, QGridLayout, QLineEdit, QPlainTextEdit, QTableWidgetItem, QWidget,
)

from .dialogs import Dialog
from .controls import button, combo, label, lay, number, row, table
from laicp.notation import channels as channel_labels, isotope
from .notation_qt import NotationDelegate
from laicp.standard_import import STATUSES, formula_label, normalize_key, revision_date
from laicp.standards import matched_key, validate_record, value_info


_DETAILS = Qt.ItemDataRole.UserRole + 1


def _label_key(text):
    key = normalize_key(text)
    return isotope(key) if key else text


class ValueDialog(Dialog):
    """Source declarations remain distinct from the numerical uncertainty budget."""

    def __init__(self, parent, key, amount, info, uncertainty):
        super().__init__(parent)
        self.setWindowTitle("Источник значения")
        self.resize(490, 355)
        self.initial = info
        self.info = None
        body = lay(self, 15, 10, True)
        body.addWidget(label(f"{isotope(key)}  ·  {amount} ppm", "heading"))
        form = QFormLayout()
        body.addLayout(form)
        statuses = {s: s if s != "Not available" else "Не указан" for s in STATUSES}
        self.status = combo(statuses, info["status"])
        for i, status in enumerate(STATUSES):
            if i < STATUSES.index(info["status"]) and status != "User-defined":
                self.status.model().item(i).setEnabled(False)
        self.source = QLineEdit(info["source"])
        self.source.setCursorPosition(0)
        self.revision = QLineEdit(info["revision"], placeholderText="ГГГГ-ММ-ДД")
        self.coverage = QLineEdit(str(info["k"]) if info["k"] is not None else "")
        self.coverage.setEnabled(uncertainty is not None)
        self.coverage.setPlaceholderText("Только если указан в источнике")
        form.addRow(label("Статус значения"), self.status)
        form.addRow(label("Источник"), self.source)
        form.addRow(label("Дата редакции"), self.revision)
        u = "—" if uncertainty is None else str(uncertainty)
        if info["unit"] and not u.endswith(info["unit"]):
            u += " " + info["unit"]
        details = label(" · ".join(filter(None, (u, info["uncertainty_type"]))), wrap=True)
        details.setProperty("keepText", True)
        form.addRow(label("Неопределённость"), details)
        form.addRow(label("Коэффициент охвата k"), self.coverage)
        body.addWidget(label("Статус можно только понизить. Изменение содержания или данных сертификата "
                             "снимает статус Certified. Исходная неопределённость не пересчитывается.", "sub", True))
        self.error = label("", "flag", True)
        self.error.hide()
        body.addWidget(self.error)
        body.addStretch(1)
        body.addWidget(row(None, button("Отмена", self.reject), button("Применить", self.accept, "primary")))

    def accept(self):
        try:
            revision = self.revision.text().strip()
            source = self.source.text().strip()
            if len(source) > 4096:
                raise ValueError("Источник должен содержать не более 4096 символов.")
            k = number(self.coverage)
            if k is not None and not 0 < k <= 1e30:
                raise ValueError("Коэффициент охвата k должен быть положительным числом.")
            info = dict(self.initial, source=source, status=self.status.currentData(),
                        revision=revision_date(revision) if revision else "", k=k)
            if info["status"] == "Certified" and info != self.initial:
                info["status"] = "User-defined"
            self.info = info
        except ValueError as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        super().accept()


class StandardEditor(QWidget):
    edited = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        body = lay(self, spacing=6, vertical=True)
        form = QGridLayout()
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(5)
        form.setColumnStretch(1, 3)
        form.setColumnStretch(3, 2)
        body.addLayout(form)
        self.name = QLineEdit(placeholderText="Название стандарта")
        self.matrix = QLineEdit(placeholderText="Не указана")
        self.source = QLineEdit(placeholderText="Не указан")
        self.origin = QLineEdit(placeholderText="Не указан", readOnly=True)
        self.link = label()
        self.link.setTextFormat(Qt.TextFormat.RichText)
        self.link.setOpenExternalLinks(True)
        self.excluded = label("", "sub")
        form.addWidget(label("Название"), 0, 0)
        form.addWidget(self.name, 0, 1)
        form.addWidget(label("Матрица"), 0, 2)
        form.addWidget(self.matrix, 0, 3)
        form.addWidget(label("Источник"), 1, 0)
        form.addWidget(self.source, 1, 1, 1, 3)
        self.file_label = label("Файл")
        self.file_details = row(self.link, None, self.excluded)
        form.addWidget(self.file_label, 2, 0)
        form.addWidget(self.origin, 2, 1)
        form.addWidget(self.file_details, 2, 2, 1, 2)

        self.summary = label("", "heading")
        self.series_button = button("Каналы серии", self.fill_channels,
                                    hint="Добавить по одной строке на каждый недостающий элемент серии")
        self.add = button("Добавить", self.add_row, symbol="plus")
        self.remove = button("Убрать", self.remove_row, symbol="minus")
        body.addWidget(row(self.summary, None, self.series_button, self.add, self.remove))
        self.missing = label("", "sub", True)
        self.missing.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.addWidget(self.missing)
        self.grid = table(["Элемент / изотоп", "Содержание, ppm", "Неопределённость", "Каналы серии", "Статус"],
                          "standard-editor", (135, 125, 140, 110, 110))
        self.grid.setProperty("translateStatusColumns", [4])
        self.grid.setItemDelegateForColumn(0, NotationDelegate(self.grid, _label_key))
        self.grid.setItemDelegateForColumn(3, NotationDelegate(self.grid, channel_labels))
        self.grid.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.grid.setEditTriggers(QAbstractItemView.EditTrigger.AllEditTriggers &
                                  ~QAbstractItemView.EditTrigger.CurrentChanged)
        self.grid.horizontalHeaderItem(0).setToolTip("Символ элемента или изотоп, например Fe, ⁵⁷Fe, Fe57 или 57Fe")
        self.grid.horizontalHeaderItem(2).setToolTip("Исходное значение без пересчёта единиц")
        self.grid.horizontalHeaderItem(3).setToolTip("Если указан изотоп, его значение имеет приоритет")
        self.grid.horizontalHeaderItem(4).setToolTip("Дважды щёлкните, чтобы посмотреть источник значения")
        body.addWidget(self.grid, 1)
        self.warning = label("", "sub", True)
        self.info_button = button("Источник значения…", self.edit_info)
        notice = row(self.warning, self.info_button)
        notice.layout().setStretch(0, 1)
        body.addWidget(notice)
        body.addWidget(label("Примечания"))
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("Сведения о материале или внесённых изменениях")
        self.notes.setFixedHeight(68)
        body.addWidget(self.notes)
        for field in (self.name, self.matrix, self.notes, self.source):
            field.textChanged.connect(self._changed)
        self.grid.cellChanged.connect(self._refresh)
        self.grid.currentCellChanged.connect(self._update_remove)
        self.grid.cellDoubleClicked.connect(lambda _, col: self.edit_info() if col == 4 else None)
        self.set_record({}, [])

    def _changed(self):
        self.edited.emit()

    def _update_remove(self):
        self.remove.setEnabled(self.grid.currentRow() >= 0)
        self.info_button.setEnabled(self.grid.currentRow() >= 0)

    def set_record(self, record: dict, channels: list[str]):
        self._base = deepcopy(record)
        self._channels = list(dict.fromkeys(channels))
        self.series_button.setVisible(bool(self._channels))
        for field in (self.file_label, self.origin, self.file_details):
            field.setVisible(bool(record))
        for name, field in (("name", self.name), ("matrix", self.matrix),
                            ("source", self.source), ("origin", self.origin)):
            with QSignalBlocker(field):
                value = record.get(name, "")
                field.setText(formula_label(value) if name == "matrix" else value)
                field.setCursorPosition(0)
                field.setToolTip(field.text())
        self.source.setReadOnly(bool(record))
        if record.get("based_on"):
            self.source.setToolTip(f"{self.source.text()}\nИсходный материал — {record['based_on']}")
        url = record.get("url", "")
        address = QUrl(url)
        if address.isValid() and address.scheme() in ("http", "https") and address.host():
            self.link.setText(f'<a href="{escape(url, quote=True)}">Ссылка ↗</a>')
        else:
            self.link.setText("Ссылка" if url else "")
        self.link.setToolTip(url)
        self.link.setVisible(bool(url))
        self.excluded.setText(f"Исключено при импорте · {record.get('excluded', 0)}")
        with QSignalBlocker(self.notes):
            self.notes.setPlainText(record.get("notes", ""))
        self._initial_notes = self.notes.document().toRawText()
        with QSignalBlocker(self.grid):
            self.grid.setRowCount(0)
            for key, value in record.get("values", {}).items():
                self._append(key, str(value))
            self.grid.scrollToTop()
        self._refresh(notify=False)
        self._initial = self._state()

    def _append(self, key="", amount="", *, template=False):
        r = self.grid.rowCount()
        self.grid.insertRow(r)
        for col, text in enumerate((key, amount, "", "", "")):
            cell = QTableWidgetItem(text)
            if col == 0:
                # Identity follows the row, so deleting another row cannot
                # move its uncertainty to a different element.
                cell.setData(Qt.ItemDataRole.UserRole, key)
            if col == 1:
                cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if template:
                    cell.setData(Qt.ItemDataRole.UserRole, True)
                    cell.setToolTip("Если значение неизвестно, оставьте ячейку пустой.")
            if col >= 2:
                cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.grid.setItem(r, col, cell)
        return r

    def _missing_elements(self, keys):
        return list(dict.fromkeys(
            key.rstrip("0123456789") for c in self._channels
            if (key := normalize_key(c)) and not matched_key(keys, c)))

    def fill_channels(self):
        keys = {k: v for k, v, _ in self._rows() if k}
        missing = self._missing_elements(keys)
        if not missing:
            return
        first = self.grid.rowCount()
        with QSignalBlocker(self.grid):
            for key in missing:
                self._append(key, template=True)
        self.grid.setCurrentCell(first, 1)
        self.grid.setFocus()
        self._refresh()

    def add_row(self):
        with QSignalBlocker(self.grid):
            r = self._append()
        self.grid.setCurrentCell(r, 0)
        self.grid.setFocus()
        self._refresh()
        self.grid.editItem(self.grid.item(r, 0))

    def remove_row(self):
        r = self.grid.currentRow()
        if r >= 0:
            with QSignalBlocker(self.grid):
                self.grid.removeRow(r)
            self._refresh()

    def _rows(self):
        initial = self._base.get("values", {})
        errors = self._base.get("uncertainty", {})
        for r in range(self.grid.rowCount()):
            cell = self.grid.item(r, 0)
            original = cell.data(Qt.ItemDataRole.UserRole)
            key = normalize_key(cell.text())
            try:
                value = number(self.grid.item(r, 1))
            except ValueError:
                value = None
            same = key == original and value == initial.get(original)
            yield key, value, errors.get(original) if same else None

    def _details(self, r, key, amount):
        cell = self.grid.item(r, 0)
        custom = cell.data(_DETAILS)
        if custom and custom["key"] == key and custom["amount"] == amount:
            return custom["data"]
        if not self._base:
            return None
        if key != cell.data(Qt.ItemDataRole.UserRole) or amount != self._base["values"].get(key):
            return dict(status="User-defined", source="")
        return self._base.get("value_info", {}).get(key)

    def _display_info(self, r, key, amount):
        info = value_info(self._base, key)
        details = self._details(r, key, amount)
        if not self._base:
            info.update(status="User-defined", source=self.source.text())
        if details is not None:
            # Start clean so a renamed or edited row never inherits a certificate.
            info = value_info(dict(source=info["source"], value_info={key: details}), key)
        return info

    def edit_info(self):
        r = self.grid.currentRow()
        if r < 0:
            return
        key, amount, uncertainty = list(self._rows())[r]
        if not key or amount is None or not 0 < amount <= 1e6:
            self.warning.setText("Сначала укажите элемент и положительное содержание в ppm.")
            return
        info = self._display_info(r, key, amount)
        dialog = ValueDialog(self, key, amount, info, uncertainty)
        if dialog.exec() and dialog.info != info:
            details = {k: v for k, v in dialog.info.items() if v not in (None, "") or k == "source"}
            self.grid.item(r, 0).setData(_DETAILS, dict(key=key, amount=amount, data=details))
        dialog.deleteLater()

    def _refresh(self, *_, notify=True):
        rows = list(self._rows())
        matches = {}
        values = {k: v for k, v, _ in rows if k and v is not None and 0 < v <= 1e6}
        keys = {k: v for k, v, _ in rows if k}
        self.series_button.setEnabled(bool(self._missing_elements(keys)))
        missing = []
        for channel in self._channels:
            key = matched_key(values, channel)
            if not key:
                # Show what a draft row would cover without counting its empty cell.
                missing.append(channel)
                key = matched_key(keys, channel)
            if key:
                matches.setdefault(key, []).append(channel)
        count = len(self._channels) - len(missing)
        summary = (f"Состав · {len(values)}" if self._base else f"Заполнено · {len(values)} из {len(rows)}")
        if self._channels:
            summary += f"     Каналы · {count} из {len(self._channels)}"
        self.summary.setText(summary)
        self.missing.setText("Нет значений · " + ", ".join(map(isotope, missing)) if missing else "")
        self.missing.setVisible(bool(missing))
        with QSignalBlocker(self.grid):
            for r, (key, amount, uncertainty) in enumerate(rows):
                self.grid.item(r, 0).setData(Qt.AccessibleTextRole, isotope(key) if key else "")
                cell = self.grid.item(r, 2)
                cell.setText("—" if uncertainty is None else str(uncertainty))
                cell.setToolTip(cell.text())
                channels = matches.get(key, [])
                cell = self.grid.item(r, 3)
                cell.setText(", ".join(map(isotope, channels)) or "—")
                cell.setToolTip(", ".join(channels))
                info = self._display_info(r, key, amount)
                status = info["status"]
                cell = self.grid.item(r, 4)
                cell.setText(("Не указан" if status == "Not available" else status) if amount else "—")
                cell.setToolTip("\n".join(filter(None, (info["source"], info["revision"],
                              info["uncertainty_type"], f"k = {info['k']}" if info["k"] else ""))))
        lost = len(self._base.get("uncertainty", {})) - sum(u is not None for _, _, u in rows)
        if lost:
            self.warning.setText(f"При сохранении исходная неопределённость исчезнет. Затронуто строк — {lost}.")
        elif missing and self._base and self.series_button.isEnabled():
            self.warning.setText("«Каналы серии» добавит недостающие элементы. Сохраните дополнения "
                                 "в своей копии. Пустые строки шаблона пропускаются.")
        elif missing and self._base:
            self.warning.setText("Заполните нужные строки и сохраните свою копию. "
                                 "Пустые строки шаблона пропускаются.")
        elif not self._base and self._channels:
            self.warning.setText("«Каналы серии» добавит по строке на элемент. Пустые значения шаблона "
                                 "пропускаются. Для отдельного изотопа укажите массу, например ⁵⁷Fe.")
        elif rows:
            self.warning.setText("Неопределённость дана в исходных единицах. При изменении строки она сбрасывается.")
        else:
            self.warning.setText("Добавьте элемент или изотоп, например Fe или ⁵⁷Fe, и укажите содержание в ppm.")
        self._update_remove()
        if notify:
            self.edited.emit()

    def _notes_text(self):
        # toPlainText() silently converts non-breaking spaces to spaces.
        # Preserve the source text and its line endings until the user edits it.
        raw = self.notes.document().toRawText()
        if raw == self._initial_notes:
            return self._base.get("notes", "")
        return raw.replace("\u2029", "\n")

    def _state(self):
        return (self.name.text(), self.matrix.text(), self.source.text(), self._notes_text(),
                tuple((k, v, u, self._details(r, k, v)) for r, (k, v, u) in enumerate(self._rows())
                      if not self._empty_template(r)))

    def _empty_template(self, r):
        amount = self.grid.item(r, 1)
        return bool(amount.data(Qt.ItemDataRole.UserRole)) and not amount.text().strip()

    @property
    def dirty(self) -> bool:
        return self._state() != self._initial

    def record(self) -> dict:
        result = deepcopy(self._base)
        details = {}
        matrix = self.matrix.text().strip()
        original = self._base.get("matrix", "")
        result.update(name=self.name.text().strip(), matrix=original if matrix == formula_label(original) else matrix,
                      source=self.source.text().strip() if not self._base else self._base.get("source", ""),
                      notes=self._notes_text(), values={}, uncertainty={})
        if not result["name"]:
            raise ValueError("Укажите название стандарта.")
        for n, (key, value, error) in enumerate(self._rows(), 1):
            if self._empty_template(n - 1):
                continue
            if not key:
                raise ValueError(f"Строка {n}. Укажите элемент или изотоп, например Fe или ⁵⁷Fe.")
            if key in result["values"]:
                raise ValueError(f"Строка {n}. Значение для {isotope(key)} уже указано.")
            if value is None or not 0 < value <= 1e6:
                raise ValueError(f"Строка {n}. Для {isotope(key)} нужно содержание больше нуля и до 1 000 000 ppm.")
            result["values"][key] = value
            info = self._details(n - 1, key, value)
            if info is not None:
                details[key] = info
            if error is not None:
                result["uncertainty"][key] = error
        if details or "value_info" in result:
            result["value_info"] = details
        result.update(validate_record(result))
        return result
