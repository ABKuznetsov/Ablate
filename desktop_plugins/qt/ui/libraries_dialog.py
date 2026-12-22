"""Inspect dependencies on demand. No web requests or inventory of unrelated Sci packages."""
import os
from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QHeaderView, QPlainTextEdit,
                               QTableWidget, QTableWidgetItem, QTabWidget, QWidget)

from .dialogs import Dialog
from laicp.archive import rar_tools
from .controls import button, label, lay, row, table as make_table
from .columns import columns
from .panels import split
from laicp.dependencies import libraries
from laicp.language import tr


class LibrariesDialog(Dialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Библиотеки и форматы файлов")
        self.setSizeGripEnabled(True)
        self.entries = libraries()
        body = lay(self, 12, 10, True)
        self.pages = QTabWidget()
        body.addWidget(self.pages, 1)
        page = QWidget()
        self.pages.addTab(page, "Библиотеки и лицензии")
        layout = lay(page, 11, 9, True)
        layout.addWidget(label("Библиотеки, которые использует Ablate. Выберите строку, "
                               "чтобы посмотреть источник или текст лицензии.", "sub", True))
        table = self.table = QTableWidget(len(self.entries), 3)
        table.setHorizontalHeaderLabels(["Компонент", "Версия", "Лицензия"])
        table.verticalHeader().hide()
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setShowGrid(False)
        table.setStyleSheet("QTableWidget::item {padding: 5px 10px 5px 6px;}")
        table.setAlternatingRowColors(True)
        table.setTextElideMode(Qt.TextElideMode.ElideNone)
        header = table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        columns(table, "dependencies", (185, 140, 245), (2,))
        for i, record in enumerate(self.entries):
            values = [record["name"], record["version"] or tr("Версия не определена"),
                      record["license"] or tr("Не указана в пакете")]
            for j, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setToolTip(text.replace("<", "‹"))
                table.setItem(i, j, item)
        table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.sectionResized.connect(lambda index, *_: table.resizeRowsToContents() if index == 2 else None)
        details = lay(vertical=True)
        self.title = label("", "heading", True)
        self.title.setProperty("keepText", True)
        self.source = button("Открыть источник ↗", self.open_source, "flat")
        details.addWidget(row(self.title, None, self.source))
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setAccessibleName("Текст лицензии")
        details.addWidget(self.text, 1)
        layout.addWidget(split("dependencies", [table, details], [275, 160], vertical=True), 1)
        self.copy = button("Скопировать список", self.copy_list, "", "copy")
        self.formats_page()
        body.addWidget(row(self.copy, None, button("Закрыть", self.accept)))
        self.pages.currentChanged.connect(lambda _: self.copy.setText(tr("Скопировать список")))
        table.currentCellChanged.connect(self.display)
        table.selectRow(0)
        area = self.screen().availableGeometry()
        self.resize(min(900, area.width()-30), min(620, area.height()-70))

    def formats_page(self):
        page = QWidget()
        self.pages.addTab(page, "Форматы файлов")
        layout = lay(page, 11, 10, True)
        self.formats = make_table(["Формат", "Компонент", "Состояние"], "dependencies.formats",
                                  (175, 215, 136), (0, 1, 2))
        self.formats.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.formats.setWordWrap(False)
        layout.addWidget(self.formats, 1)
        self.rar_note = label("", "sub", True)
        self.rar_note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.rar_note)
        self.get_rar = button("Скачать WinRAR ↗", lambda: QDesktopServices.openUrl(
            QUrl("https://www.rarlab.com/download.htm")), "flat")
        layout.addWidget(row(self.get_rar, None, button("Проверить снова", self.check_formats)))
        self.check_formats()

    def check_formats(self):
        readers = rar_tools()
        try:
            from PySide6.QtPdf import QPdfDocument
            pdf = QPdfDocument is not None
        except (ImportError, OSError):
            pdf = False
        from .origin_dialog import available
        origin = available()
        built_in = tr("Встроено")
        ready, missing = tr("Доступно"), tr("Недоступно")
        rows = [("RAR · Iolite", " / ".join(name for name, _ in readers) or "—", ready if readers else missing),
                ("ZIP · Iolite", "Python · zipfile", built_in),
                ("PXP · Iolite", "Ablate · Igor", built_in),
                ("CSV / TSV / TXT", "Ablate", built_in),
                ("XLSX", "Ablate · XML / ZIP", built_in),
                ("PDF · NIST 610 / 612", "PySide6-Pdf · QtPdf", ready if pdf else missing),
                ("ACF", "Scientific Core", built_in),
                ("Origin · OPJ", "OrgLab 9", ready if "opj" in origin else missing),
                ("Origin · OPJU", "Origin / OriginPro", ready if "opju" in origin else missing),
                ("Origin · OPJU", "OrgLab 9", ready if "book" in origin else missing),
                ("Origin · TXT / ZIP", "Ablate", built_in)]
        grid = self.formats
        grid.setRowCount(len(rows))
        for r, values in enumerate(rows):
            for c, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                grid.setItem(r, c, item)
        self.get_rar.setVisible(not readers and os.name != 'nt')
        if readers:
            note = tr("Компоненты для чтения RAR в порядке выбора") + "\n" + "\n".join(
                f"{name}   ·   {path}" for name, path in readers)
        elif os.name == 'nt':
            note = tr("Запустите «Установить окружение Sci» для поддержки RAR или откройте ZIP.")
        else:
            note = tr("Нет компонента для RAR. Установите UnRAR или откройте ZIP либо файл Experiment.pxp.")
        if not pdf:
            note += "\n" + tr("Для чтения сертификатов нужен QtPdf из окружения Sci.")
        self.rar_note.setText(note)

    def display(self, index, *_):
        if index < 0:
            return
        record = self.entries[index]
        self.title.setText(record["name"])
        self.text.setPlainText(record["text"])
        self.text.setVisible(bool(record["text"]))
        self.source.setVisible(record["url"].startswith("https://"))
        self.source.setToolTip(record["url"])

    def open_source(self):
        url = QUrl(self.entries[self.table.currentRow()]["url"])
        if url.scheme() == "https" and url.host() and not url.userInfo():
            QDesktopServices.openUrl(url)

    def copy_list(self):
        table = self.formats if self.pages.currentIndex() else self.table
        rows = [[table.horizontalHeaderItem(i).text() for i in range(3)]]
        for j in range(table.rowCount()):
            rows.append([table.item(j, i).text() for i in range(3)])
        if table is self.table:
            rows[0].append("URL")
            for line, record in zip(rows[1:], self.entries):
                line.append(record["url"])
        QApplication.clipboard().setText("\n".join("\t".join(row) for row in rows))
        self.copy.setText(tr("Список скопирован"))
