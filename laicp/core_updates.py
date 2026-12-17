"""Discover and verify standalone Scientific Core wheels, without installing code."""

import base64
import csv
import hashlib
import io
import json
import re
import stat
import sys
import zipfile
import zlib
from dataclasses import dataclass
from email import policy
from email.parser import BytesParser
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlsplit

from .core_loader import version_key, wheel_name


_PROJECT = "scientific-core"
_INDEX = "https://pypi.org/pypi/scientific-core/json"
_FILES = "https://files.pythonhosted.org/"
_JSON_LIMIT = 4 * 1024**2
_WHEEL_LIMIT = 8 * 1024**2
_TIMEOUT = 12
_NO_CHANGES = "Автор не опубликовал список изменений на PyPI."
_CHANGE_TITLE = re.compile(
    r"(?:change ?log|changes|release notes|what['’]s new|что нового|новое|изменения|"
    r"(?:список|журнал|история) изменений)\b", re.I)
_CHANGE_VERSION = re.compile(r"\b[vV]?(\d+\.\d+\.\d+(?:(?:a|b|rc|\.post)\d+)?)\b")


@dataclass(frozen=True)
class Release:
    version: str
    sha256: str
    url: str
    size: int


def _get(url, limit):
    """Make one HTTPS request. Never follow a redirect or accept a partial response."""
    address = urlsplit(url)
    if address.scheme != "https" or address.netloc not in ("pypi.org", "files.pythonhosted.org"):
        raise ValueError("Недопустимый адрес обновления.")
    conn = HTTPSConnection(address.netloc, timeout=_TIMEOUT)
    try:
        conn.request("GET", address.path, headers={"Accept-Encoding": "identity", "User-Agent": "Ablate"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"Сервер обновлений вернул HTTP {response.status}.")
        length = response.getheader("Content-Length")
        if length is not None and (not re.fullmatch(r"[0-9]{1,10}", length) or int(length) > limit):
            raise ValueError("Недопустимый размер ответа сервера обновлений.")
        data = response.read(limit + 1)
        if len(data) > limit or (length is not None and len(data) != int(length)):
            raise ValueError("Размер ответа сервера обновлений не совпадает с ожидаемым.")
        return data
    except (OSError, HTTPException) as exc:
        raise ValueError(f"Не удалось получить данные с {address.netloc}. Проверьте подключение.") from exc
    finally:
        conn.close()


def _compatible(spec):
    """Conservative subset of Requires-Python. Unknown syntax is not a match."""
    if spec is None or spec == "":
        return True
    if not isinstance(spec, str):
        return False
    current = sys.version_info[:3]
    for requirement in spec.split(","):
        m = re.fullmatch(r"(==|!=|>=|<=|>|<|~=)\s*([0-9]{1,6}(?:\.[0-9]{1,6}){0,2})(\.\*)?",
                         requirement.strip())
        if not m:
            return False
        op, digits, wildcard = m.groups()
        parts = tuple(map(int, digits.split(".")))
        target = parts + (0,) * (3 - len(parts))
        if wildcard:
            if op not in ("==", "!=") or (current[:len(parts)] == parts) != (op == "=="):
                return False
        elif op == "~=":
            if len(parts) < 2 or current < target or current[:len(parts)-1] != parts[:-1]:
                return False
        elif not {"==": current == target, "!=": current != target, ">=": current >= target,
                  "<=": current <= target, ">": current > target, "<": current < target}[op]:
            return False
    return True


def _valid(release):
    name = wheel_name(release.version)
    return (type(release.size) is int and 0 < release.size <= _WHEEL_LIMIT
            and isinstance(release.sha256, str) and re.fullmatch(r"[a-fA-F0-9]{64}", release.sha256) is not None
            and isinstance(release.url, str) and release.url.startswith(_FILES)
            and re.fullmatch(r"(?:[a-zA-Z0-9_-][a-zA-Z0-9._~-]*/)*" + re.escape(name),
                             release.url[len(_FILES):]) is not None)


def latest(current: str, include_prereleases: bool) -> Release | None:
    best_key = version_key(current)
    payload = _get(_INDEX, _JSON_LIMIT)
    try:
        data = json.loads(payload.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise ValueError("Некорректный ответ PyPI.") from exc
    if (not isinstance(data, dict) or not isinstance(data.get("info"), dict)
            or data["info"].get("name") != _PROJECT or not isinstance(data.get("releases"), dict)):
        raise ValueError("PyPI не вернул список версий Scientific Core.")
    best = None
    for version, files in data["releases"].items():
        try:
            key = version_key(version)
        except ValueError:
            continue
        if key <= best_key or not isinstance(files, list):
            continue
        if not include_prereleases and re.search(r"(?:a|b|rc)[0-9]+$", version):
            continue
        for item in files:
            if (not isinstance(item, dict) or item.get("yanked") is not False
                    or item.get("packagetype") != "bdist_wheel" or item.get("filename") != wheel_name(version)
                    or not _compatible(item.get("requires_python")) or not isinstance(item.get("digests"), dict)):
                continue
            digest = item["digests"].get("sha256")
            if not isinstance(digest, str):
                continue
            release = Release(version, digest.lower(), item.get("url"), item.get("size"))
            if _valid(release):
                best, best_key = release, key
                break
    return best


def _changes(description, version):
    """Read explicit Markdown or underlined headings, ignoring examples and HTML."""
    lines = description.splitlines()
    plain, exact = [], []
    target = None
    group = section = 0
    grouped_versions = False
    fence = ""
    for i, raw in enumerate(lines):
        line = raw.strip()
        if fence:
            if line.startswith(fence):
                fence = ""
            continue
        if line.startswith(("```", "~~~")):
            fence = line[:3]
            continue
        if "<" in line or raw.startswith(("    ", "\t")):
            continue
        heading = re.fullmatch(r"(#{1,6})\s+(.+)", line)
        if heading:
            depth, title = len(heading[1]), heading[2].strip(" #")
        elif line and i + 1 < len(lines) and re.fullmatch(r"={3,}|-{3,}", lines[i + 1]):
            depth, title = (1 if lines[i + 1][0] == "=" else 2), line
        elif re.fullmatch(r"={3,}|-{3,}", line):
            continue
        else:
            if target is not None:
                target.append(line)
            continue

        if depth <= section:
            target = None
        if depth <= group:
            group = 0
        tag = _CHANGE_VERSION.search(title)
        label = _CHANGE_TITLE.match(title)
        if label and (tag or not title[label.end():].strip(" :—-")):
            group, section = (0 if tag else depth), depth
            target = plain if not tag else exact if tag[1] == version else None
        elif group and (tag or title.strip("[]").lower() in ("unreleased", "не выпущено")):
            # A versioned history must not leak its introduction or another release.
            grouped_versions = True
            section = depth
            target = exact if tag and tag[1] == version else None
        elif target is not None:
            target.append(title)
    result = "\n".join(exact).strip()
    if not result and not grouped_versions:
        result = "\n".join(plain).strip()
    return result or _NO_CHANGES


def changelog(release: Release) -> str:
    """Optional release-specific PyPI notes. Failure never blocks updating."""
    try:
        version_key(release.version)
        url = f"https://pypi.org/pypi/{_PROJECT}/{release.version}/json"
        data = json.loads(_get(url, _JSON_LIMIT).decode("utf-8"))
        info = data.get("info") if isinstance(data, dict) else None
        if (isinstance(info, dict) and info.get("name", _PROJECT) == _PROJECT
                and info.get("version", release.version) == release.version
                and isinstance(info.get("description"), str)):
            return _changes(info["description"], release.version)
    except (OSError, ValueError, RecursionError, HTTPException):
        pass
    return _NO_CHANGES


def _verify_metadata(archive, directory, version):
    parser = BytesParser(policy=policy.default)
    meta = parser.parsebytes(archive.read(directory + "METADATA"), headersonly=True)
    wheel = parser.parsebytes(archive.read(directory + "WHEEL"), headersonly=True)
    if (meta.defects or wheel.defects or meta.get_all("Name") != [_PROJECT]
            or meta.get_all("Version") != [version] or wheel.get_all("Wheel-Version") != ["1.0"]
            or wheel.get_all("Root-Is-Purelib") != ["true"] or wheel.get_all("Tag") != ["py3-none-any"]):
        raise ValueError("Имя, версия или формат wheel не соответствуют Scientific Core.")
    if not all(_compatible(req) for req in meta.get_all("Requires-Python", [])):
        raise ValueError("Эта версия Scientific Core несовместима с текущим Python.")
    # Optional extras are never requested. Reject ambiguous markers rather than
    # pretending a dependency can be satisfied by inserting one wheel on sys.path.
    for dependency in meta.get_all("Requires-Dist", []):
        marker = dependency.partition(";")[2].strip()
        if not re.fullmatch(r"""extra\s*==\s*(['"])[a-zA-Z0-9_.-]+\1""", marker):
            raise ValueError("Для этой версии Scientific Core нужны дополнительные зависимости.")
    if "Requires" in meta or "Requires-External" in meta:
        raise ValueError("Для этой версии Scientific Core нужны дополнительные зависимости.")


def _verify_record(archive, members, record):
    # Only the manifest itself may be unhashed. Reading also verifies each ZIP CRC.
    seen = set()
    text = archive.read(record).decode("utf-8")
    for row in csv.reader(io.StringIO(text, newline=""), strict=True):
        if len(row) != 3 or row[0] not in members or row[0] in seen:
            raise ValueError("Неверная запись в RECORD пакета.")
        name, digest, size = row
        seen.add(name)
        if name == record and not digest and not size:
            continue
        method, _, expected = digest.partition("=")
        if method not in ("sha256", "sha384", "sha512") or size != str(members[name].file_size):
            raise ValueError("Не удалось проверить размер или хэш файла в RECORD.")
        actual = hashlib.new(method, archive.read(name)).digest()
        if base64.urlsafe_b64encode(actual).rstrip(b"=").decode("ascii") != expected:
            raise ValueError("Контрольная сумма файла в RECORD не совпадает.")
    if seen != members.keys():
        raise ValueError("В RECORD указаны не все файлы пакета.")


def _verify_wheel(payload, version):
    directory = f"scientific_core-{version}.dist-info/"
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            entries = archive.infolist()
            if len(entries) > 8192 or sum(e.file_size for e in entries) > 64 * 1024**2:
                raise ValueError("После распаковки пакет Scientific Core слишком велик.")
            members = {}
            for entry in entries:
                name = entry.filename
                if (not name.startswith(("scientific_core/", directory)) or "\\" in name
                        or any(p in ("", ".", "..") for p in name.removesuffix("/").split("/"))
                        or name != entry.orig_filename or stat.S_ISLNK(entry.external_attr >> 16)
                        or entry.flag_bits & 1 or name in members
                        or entry.compress_type not in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED)
                        or name.lower().endswith((".pyd", ".so", ".pyc", ".pyo", ".pth"))):
                    raise ValueError("Пакет не подходит для прямой загрузки из wheel.")
                if not entry.is_dir():
                    members[name] = entry
            required = {"scientific_core/__init__.py", directory + "WHEEL", directory + "METADATA",
                        directory + "RECORD"}
            if not required <= members.keys():
                raise ValueError("В wheel отсутствуют файлы Scientific Core или метаданные.")
            _verify_metadata(archive, directory, version)
            _verify_record(archive, members, directory + "RECORD")
    except (zipfile.BadZipFile, csv.Error, UnicodeError, EOFError, zlib.error, NotImplementedError) as exc:
        raise ValueError("Повреждён пакет Scientific Core.") from exc


def download(release: Release) -> bytes:
    if not isinstance(release, Release) or not isinstance(release.version, str) or not _valid(release):
        raise ValueError("Неверные сведения о выпуске Scientific Core.")
    data = _get(release.url, release.size)
    if len(data) != release.size or hashlib.sha256(data).hexdigest() != release.sha256.lower():
        raise ValueError("Размер или SHA-256 пакета Scientific Core не совпадает с данными PyPI.")
    _verify_wheel(data, release.version)
    return data
