"""Fetch one allowed certificate from NIST while the Qt event loop stays active."""

from PySide6.QtCore import QEventLoop, QTimer, QUrl, Qt
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import QProgressDialog

from .nist_pdf import MAX_PDF_BYTES


_TIMEOUT_MS = 25_000
_HINT = "Можно скачать сертификат с сайта NIST и импортировать локальный PDF."


def fetch_certificate(number: str, parent) -> bytes | None:
    if number not in ("610", "612"):
        raise ValueError("Можно загрузить только сертификаты NIST SRM 610 и 612.")
    url = QUrl(f"https://tsapps.nist.gov/srmext/certificates/{number}.pdf")
    request = QNetworkRequest(url)
    request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                         QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
    request.setRawHeader(b"Accept", b"application/pdf")
    request.setRawHeader(b"Accept-Encoding", b"identity")

    dialog = QProgressDialog(f"Загружается сертификат NIST SRM {number}…", "Отмена", 0, 0, parent)
    dialog.setWindowTitle("Стандарты NIST")
    dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
    dialog.setMinimumDuration(0)
    manager = QNetworkAccessManager(dialog)
    reply = manager.get(request)
    reply.setReadBufferSize(128 * 1024)
    loop = QEventLoop()
    timer = QTimer(dialog, singleShot=True)
    payload = bytearray()
    failure = None

    def fail(message):
        nonlocal failure
        failure = message
        loop.quit()

    def receive():
        declared = reply.header(QNetworkRequest.KnownHeaders.ContentLengthHeader)
        if (declared or 0) > MAX_PDF_BYTES or len(payload) + reply.bytesAvailable() > MAX_PDF_BYTES:
            fail("Размер сертификата превышает 8 МБ.")
        elif not failure:
            payload.extend(bytes(reply.readAll()))

    reply.metaDataChanged.connect(receive)
    reply.readyRead.connect(receive)
    reply.finished.connect(loop.quit)
    dialog.canceled.connect(loop.quit)
    timer.timeout.connect(lambda: fail("Истекло время ожидания ответа NIST."))
    try:
        timer.start(_TIMEOUT_MS)
        dialog.show()
        if not reply.isFinished() and not dialog.wasCanceled() and not failure:
            loop.exec()
        if dialog.wasCanceled():
            return None
        if failure:
            raise ValueError(f"{failure} {_HINT}")
        if reply.error() != QNetworkReply.NetworkError.NoError:
            raise ValueError(f"Не удалось загрузить сертификат NIST. {reply.errorString()} {_HINT}")
        if reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) != 200:
            raise ValueError(f"NIST не вернул запрошенный документ. {_HINT}")
        receive()
        if failure:
            raise ValueError(f"{failure} {_HINT}")
        if not payload.startswith(b"%PDF-") or b"%%EOF" not in payload[-1024:]:
            raise ValueError(f"Получен неполный или некорректный PDF. {_HINT}")
        return bytes(payload)
    finally:
        timer.stop()
        if not reply.isFinished():
            reply.abort()
        dialog.hide()
        dialog.deleteLater()
