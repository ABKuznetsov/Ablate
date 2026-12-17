"""Read selected Iolite data from ZIP and RAR archives without extracting files."""

import os
import re
import shutil
import stat
import subprocess
import tarfile
import time
import zlib
from fnmatch import fnmatchcase
from io import BytesIO
from pathlib import Path
from threading import Timer
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from launcher.fast_start import sci_root
try:
    from .rar_support import _PROBE, _supports_rar5, installed, system_tar, winrar
except ModuleNotFoundError:  # Source tree, before packaging the independent Shell.
    from launcher.rar_support import _PROBE, _supports_rar5, installed, system_tar, winrar
from .filenames import reserved


_TOTAL = 256 << 20
_MEMBER = 128 << 20
_ENTRIES = 4096
_LISTING = 2 << 20
_TIMEOUT = 60
_PATTERNS = ("*.pxp", "*_output_*.txt", "*_metadata*.txt", "*_metadata")
_TOO_LARGE = "Архив превышает допустимый объём данных."
_RAR_ERROR = "Не удалось прочитать RAR. Проверьте целостность архива, пароль и размер файлов."
_NO_WINRAR = "Запустите «Установить окружение Sci» для поддержки RAR или откройте ZIP."


def _selected(names):
    if len(names) > _ENTRIES:
        raise ValueError("Слишком много записей в архиве.")
    seen = set()
    for i, original in enumerate(names):
        name = original.replace("\\", "/")
        parts = name.removesuffix("/").split("/")
        if (re.search(r'[<>:"|?*\x00-\x1f]', name)
                or any(not p or p.endswith((" ", ".")) or reserved(p)
                       for p in parts)):
            raise ValueError("В архиве обнаружен недопустимый путь.")
        if name.endswith("/") or "__MACOSX" in parts or parts[-1].startswith("._"):
            continue
        filename = parts[-1].casefold()
        standard = len(parts) > 1 and parts[-2].casefold() == "standards" and filename.endswith(".txt")
        if not standard and not any(fnmatchcase(filename, pattern) for pattern in _PATTERNS):
            continue
        if name.casefold() in seen:
            raise ValueError(f"Файл {name} повторяется в архиве.")
        seen.add(name.casefold())
        yield i, name


def _read_zip(path):
    result = {}
    remaining = _TOTAL
    with ZipFile(path) as archive:
        entries = archive.infolist()
        for i, name in _selected([entry.orig_filename for entry in entries]):
            entry = entries[i]
            if entry.flag_bits & 1:
                raise ValueError("Запароленные архивы не поддерживаются.")
            mode = stat.S_IFMT(entry.external_attr >> 16)
            if mode not in (0, stat.S_IFREG) or entry.external_attr & 0x10:
                raise ValueError("Вместо файла данных в ZIP найдена ссылка или каталог.")
            if entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
                raise ValueError("Для ZIP используйте Deflate или хранение без сжатия.")
            if entry.file_size > min(_MEMBER, remaining):
                raise ValueError(_TOO_LARGE)
            with archive.open(entry) as stream:
                data = stream.read(entry.file_size + 1)
            if len(data) != entry.file_size:
                raise ValueError("Размер данных в ZIP не совпадает с заявленным.")
            remaining -= len(data)
            result[name] = data
    return result


def _unrar():
    if os.name != "nt":
        exe = shutil.which("unrar")
        if exe:
            return Path(exe)
        raise ValueError("Для чтения RAR требуется unrar. Также можно открыть ZIP.")
    reader = winrar() or installed(sci_root())
    if reader:
        return reader
    raise ValueError(_NO_WINRAR)


def _rar_candidates():
    try:
        exe = _unrar()
    except ValueError:
        exe = None
    if exe:
        yield "UnRAR", exe
    if os.name == "nt":
        exe = system_tar()
        if exe:
            yield "bsdtar", exe


def rar_tools() -> list[tuple[str, Path]]:
    """Readers available for RAR import, in the order used by the importer."""
    return list(_rar_candidates())


def _run(args, limit, deadline):
    # Do not let a forged member size or a blocked child consume unbounded
    # memory or time. The deadline covers the listing and all selected files.
    timeout = deadline - time.monotonic()
    if timeout <= 0:
        raise ValueError("Превышено время чтения RAR.")
    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as p:
        timer = Timer(timeout, p.kill)
        timer.daemon = True
        timer.start()
        try:
            # A single 256 MiB read from a Windows pipe repeatedly allocates
            # nearly that much even when the file is only a few KiB.
            data = BytesIO()
            while True:
                n = min(1 << 20, limit - data.tell() + 1)
                chunk = p.stdout.read(n)
                if data.tell() + len(chunk) > limit:
                    p.kill()
                    raise ValueError(_TOO_LARGE)
                data.write(chunk)
                if len(chunk) < n:  # EOF on the blocking buffered pipe
                    break
            code = p.wait()
        finally:
            timer.cancel()
    if time.monotonic() >= deadline:
        raise ValueError("Превышено время чтения RAR.")
    if code:
        raise ValueError(_RAR_ERROR)
    return data.getvalue()


def _read_unrar(exe, path, deadline):
    # UTF-8 redirected listing, no prompts, user config, comments or @list files.
    flags = ["-cfg-", "-p-", "-scfr", "-@", "-c-"]
    listing = _run([exe, "lb", *flags, "--", path], _LISTING, deadline)
    names = listing.decode("utf-8-sig").splitlines()
    result = {}
    remaining = _TOTAL
    for i, name in _selected(names):
        limit = min(_MEMBER, remaining)
        # "p" writes bytes only to stdout. Pass the original Windows separators
        # for exact matching and return a portable POSIX key to the caller.
        args = [exe, "p", *flags, "-inul", "-ol-", f"-sl{limit + 1}", "--", path, names[i]]
        result[name] = _run(args, limit, deadline)
        remaining -= len(result[name])
    return result


def _read_bsdtar(exe, path, deadline):
    with path.open("rb") as source:
        if not source.read(8).startswith((b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00")):
            raise ValueError(_RAR_ERROR)
    # Repack the RAR into a bounded PAX stream on stdout. This preserves Unicode
    # paths, avoids parsing localized listings or matching glob patterns, and
    # never passes a member name to a shell or the filesystem. -P keeps unsafe
    # prefixes intact so that _selected can reject them before any data is used.
    limit = _TOTAL + _LISTING + 2048 * _ENTRIES + 10240
    payload = _run([exe, "-cPf", "-", "--format", "pax", "--", "@" + str(path)], limit, deadline)
    result = {}
    try:
        with tarfile.open(fileobj=BytesIO(payload), mode="r:") as archive:
            entries, names = [], []
            total = listing = 0
            for entry in archive:
                if len(entries) >= _ENTRIES:
                    raise ValueError("Слишком много записей в архиве.")
                listing += len(entry.name.encode("utf-8", "surrogateescape")) + 1
                total += entry.size
                if entry.size < 0 or total > _TOTAL or listing > _LISTING:
                    raise ValueError(_TOO_LARGE)
                entries.append(entry)
                names.append(entry.name + ("/" if entry.isdir() else ""))
            for i, name in _selected(names):
                entry = entries[i]
                if not entry.isfile() or entry.issparse():
                    raise ValueError(_RAR_ERROR)
                if entry.size > _MEMBER:
                    raise ValueError(_TOO_LARGE)
                with archive.extractfile(entry) as stream:
                    data = stream.read(entry.size + 1)
                if len(data) != entry.size:
                    raise ValueError(_RAR_ERROR)
                result[name] = data
    except (tarfile.TarError, EOFError) as error:
        raise ValueError(_RAR_ERROR) from error
    return result


def _read_rar(path):
    deadline = time.monotonic() + _TIMEOUT
    for name, exe in _rar_candidates():
        try:
            reader = _read_unrar if name == "UnRAR" else _read_bsdtar
            return reader(exe, path, deadline)
        except (FileNotFoundError, PermissionError):
            # A reader might have been uninstalled or blocked since discovery.
            if not path.is_file():
                raise
    raise ValueError(_NO_WINRAR if os.name == "nt" else
                     "Для чтения RAR требуется unrar. Также можно открыть ZIP.")


def read_archive(path: Path) -> dict[str, bytes]:
    """Return PXP, Output, metadata and Standards text files keyed by POSIX path."""
    path = Path(path).resolve()
    if path.stat().st_size > _TOTAL:
        raise ValueError(_TOO_LARGE)
    if path.suffix.casefold() == ".rar":
        return _read_rar(path)
    if path.suffix.casefold() == ".zip":
        try:
            return _read_zip(path)
        except (BadZipFile, zlib.error, EOFError) as error:
            raise ValueError("Повреждённый или неподдерживаемый архив ZIP.") from error
    raise ValueError("Выберите архив ZIP или RAR.")
