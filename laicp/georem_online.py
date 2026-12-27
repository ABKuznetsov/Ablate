"""Read GeoReM's two sample forms. No credentials, project data, or Qt dependencies."""
from html.parser import HTMLParser
from http.client import HTTPException
import re
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


_BASE = "https://georem.earth/"
_FORMS = {"preferred": "sample_query_pref.asp", "published": "sample_query.asp"}
_TIMEOUT = 25
_MIB = 1024 * 1024
_DETAIL_LIMIT = 64 * _MIB

_KIND = "Неизвестный каталог GeoReM."
_SELECTION = "Проверьте выбор эталонов GeoReM."
_ONE = "В Published Values выберите один эталон."
_UNAVAILABLE = "Не удалось получить ответ GeoReM. Проверьте подключение и повторите попытку."
_TIME = "Истекло время ожидания ответа GeoReM."
_HTTP = "Ошибка загрузки GeoReM"
_REDIRECT = "GeoReM перенаправил запрос на недопустимый адрес."
_TOO_LARGE = "Ответ GeoReM превышает допустимый размер."
_INCOMPLETE = "Получен неполный ответ GeoReM."
_CATALOG = "Не удалось прочитать список эталонов GeoReM."
_SUMMARY_ONLY = "Индивидуальные данные недоступны. Использована сводка GeoReM."
_LARGE_TABLE = "Таблица индивидуальных данных превышает 64 МиБ. Использована сводка GeoReM."



class _Redirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        # Never forward a form submission or silently convert it into a GET.
        if req.data is not None or target.scheme != "https" or target.netloc.lower() != "georem.earth":
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _read(response, limit, deadline):
    length = response.headers.get("Content-Length")
    if length is not None:
        if not re.fullmatch(r"[0-9]{1,18}", length):
            raise ValueError(_INCOMPLETE)
        length = int(length)
        if length > limit:
            raise ValueError(_TOO_LARGE)
    data = bytearray()
    while True:
        if monotonic() >= deadline:
            raise ValueError(_TIME)
        chunk = response.read1(min(65536, limit + 1 - len(data)))
        if not chunk:
            break
        data.extend(chunk)
        if len(data) > limit:
            raise ValueError(_TOO_LARGE)
    if not data or (length is not None and length != len(data)):
        raise ValueError(_INCOMPLETE)
    return bytes(data)


def _request(page, limit, fields=()):
    headers = {"User-Agent": "Ablate", "Accept": "text/html", "Accept-Encoding": "identity"}
    try:
        # GeoReM declares Windows-1252 in both forms. Keep spaces and special
        # characters in option.value, including the double space in Seronorm.
        body = urlencode(fields, encoding="cp1252").encode("ascii") if fields else None
    except UnicodeEncodeError as exc:
        raise ValueError(_SELECTION) from exc
    if body is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    request = Request(_BASE + page, data=body, headers=headers)
    timeout = 120 if len(fields) > 5 or page == "single_values.asp" else _TIMEOUT
    deadline = monotonic() + timeout
    try:
        with build_opener(_Redirects()).open(request, timeout=timeout) as response:
            if response.status != 200:
                raise ValueError(f"{_HTTP} · HTTP {response.status}")
            return _read(response, limit, deadline)
    except HTTPError as exc:
        exc.close()
        message = _REDIRECT if 300 <= exc.code < 400 else f"{_HTTP} · HTTP {exc.code}"
        raise ValueError(message) from exc
    except (OSError, HTTPException) as exc:
        reason = exc.reason if isinstance(exc, URLError) else exc
        raise ValueError(_TIME if isinstance(reason, TimeoutError) else _UNAVAILABLE) from exc


class _Materials(HTMLParser):
    """Only the sample selector, not distributors, categories or the selection echo."""
    def __init__(self):
        super().__init__()
        self.active = self.complete = False
        self.key = None
        self.parts = []
        self.names = {}

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "select":
            self.active = fields.get("name") == "refnames" and not self.complete
        elif tag == "option" and self.active:
            self._finish()
            self.key = fields.get("value") if "disabled" not in fields else None

    def handle_data(self, data):
        if self.key:
            self.parts.append(data)

    def _finish(self):
        label = " ".join("".join(self.parts).split())
        if self.key and self.key.strip() and label:
            if self.names.setdefault(self.key, label) != label:
                raise ValueError(_CATALOG)
        self.key = None
        self.parts.clear()

    def handle_endtag(self, tag):
        if self.active and tag in ("option", "select"):
            self._finish()
            if tag == "select":
                self.complete = bool(self.names)
                self.active = False


def _form(kind):
    if kind not in _FORMS:
        raise ValueError(_KIND)
    return _FORMS[kind]


def start(kind, names=None):
    """Only public identifiers enter the downloader. Never hold a GUI reference."""
    from queue import SimpleQueue
    from threading import Thread
    queue = SimpleQueue()

    def fetch():
        try:
            if names is None:
                result = fetch_catalog(kind)
            else:
                aqueous = {}
                records, warnings = fetch_records(kind, names, aqueous=aqueous)
                result = records, warnings, aqueous
            queue.put((result, ""))
        except Exception as exc:
            queue.put((None, str(exc) or type(exc).__name__))

    Thread(target=fetch, name="AblateGeoReM", daemon=True).start()
    return queue


def fetch_catalog(kind: str) -> dict[str, str]:
    data = _request(_form(kind), 2 * _MIB)
    parser = _Materials()
    try:
        encoding = "utf-8-sig" if (data.startswith(b"\xef\xbb\xbf") or
                                    re.search(rb"""charset\s*=\s*["']?utf-?8""", data[:4096], re.I)) else "cp1252"
        parser.feed(data.decode(encoding))
        parser.close()
    except (UnicodeError, AssertionError) as exc:
        raise ValueError(_CATALOG) from exc
    if not parser.complete:
        raise ValueError(_CATALOG)
    return parser.names


def _too_large(summary):
    # The single-values form emits a matrix. Even an empty cell in the
    # observed format needs 100+ bytes, a populated one around 300 or more.
    counts = [int(n) for n in re.findall(rb"\b(\d{1,9})\s+values?\b", summary, re.I)]
    cells = max(counts, default=0) * summary.count(b"arialtblval")
    return 100 * cells + 180 * sum(counts) > _DETAIL_LIMIT


def fetch_records(kind: str, requested: dict[str, str], *, aqueous=None) -> tuple[list[dict], list[str]]:
    page = _form(kind)
    if not isinstance(requested, dict) or not requested or len(requested) > 100 or any(
            not isinstance(k, str) or not k.strip() or len(k) > 256 or not isinstance(v, str)
            for k, v in requested.items()):
        raise ValueError(_SELECTION)
    fields = [("refnames", key) for key in requested]
    if kind == "preferred":
        from .georem_preferred import parse_preferred
        options = {"aqueous": aqueous} if aqueous is not None else {}
        return parse_preferred(_request(page, 16 * _MIB, fields), requested, **options)
    if len(requested) != 1:
        raise ValueError(_ONE)

    from .georem_published import parse_published, published_ids
    key = next(iter(requested))
    summary = _request(page, 4 * _MIB, fields)
    ids = published_ids(summary)
    note = None
    if _too_large(summary):
        note = _LARGE_TABLE
    elif ids:
        try:
            details = _request("single_values.asp", _DETAIL_LIMIT,
                               [("chk_singlevalues", value) for value in ids])
            return parse_published(summary, details, key)
        except ValueError as exc:
            note = f"{_SUMMARY_ONLY} {exc}"
    records, messages = parse_published(summary, None, key)
    return records, [note, *messages] if note else messages
