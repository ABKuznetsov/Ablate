"""Extract NIST certificate text in memory, without external converters."""


MAX_PDF_BYTES = 8 * 1024 * 1024


def extract_text(payload: bytes) -> str:
    if not isinstance(payload, bytes) or not payload.startswith(b"%PDF-") or b"%%EOF" not in payload[-1024:]:
        raise ValueError("Нужен полный PDF-сертификат NIST с текстовым слоем.")
    if len(payload) > MAX_PDF_BYTES:
        raise ValueError("Размер PDF-сертификата превышает 8 МБ.")
    try:
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtPdf import QPdfDocument
    except ImportError as exc:
        raise ValueError("Для чтения сертификатов нужен QtPdf из окружения Sci.") from exc

    buffer = QBuffer()
    buffer.setData(payload)
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    document = QPdfDocument()
    try:
        document.load(buffer)
        if document.status() != QPdfDocument.Status.Ready or not 1 <= document.pageCount() <= 16:
            raise ValueError("Не удалось открыть PDF. Проверьте файл, защиту паролем и число страниц (до 16).")
        pages = []
        for i in range(document.pageCount()):
            pages.append(document.getAllText(i).text())
            if sum(map(len, pages)) > 120_000:
                raise ValueError("В сертификате слишком много текста.")
        text = "\n".join(pages)
        if not text.strip():
            raise ValueError("В PDF нет текста. Выберите исходный сертификат NIST без сканирования.")
        return text
    finally:
        document.close()
        buffer.close()
