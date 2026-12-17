"""A disposable Windows AppContainer process for an untrusted, single-file method.

Only stdio connects the worker to Ablate. No package is imported into the host.
See Microsoft Learn, "Launch an AppContainer" and "Job Objects".
"""
from contextlib import ExitStack
from functools import lru_cache
from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from zipfile import ZipFile


_MAX_IO = 64 * 1024**2
_MAX_BINARY = 64 * 1024**2
_WIN_ERROR = "Изоляция плагинов требует Windows 10/11 x64 с поддержкой AppContainer."


def run(kind: str, runtime: bytes, request: bytes, timeout: int) -> bytes:
    """Exchange UTF-8 bytes over stdio. The caller validates the scientific schema."""
    if type(timeout) is not int or not 1 <= timeout <= 120:
        raise ValueError("Укажите время расчёта от 1 до 120 с.")
    if type(request) is not bytes or not 0 < len(request) <= _MAX_IO:
        raise ValueError("Проверьте размер запроса к плагину.")
    if type(runtime) is not bytes or not 0 < len(runtime) <= _MAX_BINARY:
        raise ValueError("Проверьте размер исполняемого модуля.")
    if kind == "native":
        _check_pe(runtime)
    elif kind == "python":
        runtime.decode("utf-8")
    else:
        raise ValueError("Неизвестный тип локального плагина.")
    if sys.platform != "win32" or sys.maxsize < 2**32:
        raise ValueError(_WIN_ERROR)
    try:
        return _launch(kind, runtime, request, timeout)
    except (OSError, AttributeError) as exc:
        # Never retry with subprocess.run or return private paths to the plugin.
        code = getattr(exc, "winerror", None) or getattr(exc, "errno", None) or "?"
        raise ValueError(f"Не удалось выполнить плагин в Windows AppContainer (код {code}).") from exc


def _check_pe(binary):
    offset = int.from_bytes(binary[60:64], "little")
    if (not binary.startswith(b"MZ") or offset < 64 or offset + 96 > len(binary)
            or binary[offset:offset+6] != b"PE\0\0\x64\x86"
            or int.from_bytes(binary[offset+22:offset+24], "little") & 0x2002 != 2
            or binary[offset+24:offset+26] != b"\x0b\x02"
            or binary[offset+92:offset+94] != b"\x03\0"):
        raise ValueError("Нужен автономный консольный EXE для Windows x64.")


@lru_cache(maxsize=1)
def _stdlib():
    """Stage stdlib only. No user/site packages, .pth hooks, venv or Qt."""
    lib = Path(sys.base_prefix) / "Lib"
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for folder in ("", "collections", "encodings", "json", "re"):
            for src in (lib / folder).glob("*.py"):
                archive.writestr(src.relative_to(lib).as_posix(), src.read_bytes())
    return buffer.getvalue()


def _stage(work, kind, runtime):
    if kind == "native":
        exe = work / "method.exe"
        exe.write_bytes(runtime)
        return exe, [exe.name]
    src = Path(sys.base_prefix)
    name = f"python{sys.version_info.major}{sys.version_info.minor}"
    for part in ("python.exe", name + ".dll", "vcruntime140.dll", "vcruntime140_1.dll",
                 "DLLs/_decimal.pyd", "DLLs/unicodedata.pyd"):
        shutil.copyfile(src / part, work / Path(part).name)
    (work / "stdlib.zip").write_bytes(_stdlib())
    (work / (name + "._pth")).write_bytes(b"stdlib.zip\n.\n")
    (work / "method.py").write_bytes(runtime)
    return work / "python.exe", ["python.exe", "-I", "-B", "-S", "-X", "utf8", "method.py"]


if sys.platform == "win32":
    import ctypes as c
    from ctypes.wintypes import BOOL, DWORD, HANDLE, LPCWSTR, WORD
    import msvcrt

    _P, _Z = c.c_void_p, c.c_size_t
    _kernel = c.WinDLL("kernel32", use_last_error=True)
    _advapi = c.WinDLL("advapi32", use_last_error=True)
    _userenv = c.WinDLL("userenv", use_last_error=True)

    class _Capabilities(c.Structure):
        _fields_ = [("sid", _P), ("caps", _P), ("count", DWORD), ("reserved", DWORD)]

    class _Startup(c.Structure):
        # STARTUPINFOEXW with an explicit handle list and security capabilities.
        _fields_ = [("cb", DWORD), ("reserved", _P), ("desktop", _P), ("title", _P),
                    ("geometry", DWORD * 7), ("flags", DWORD), ("show", WORD),
                    ("reserved2", WORD), ("reserved3", _P), ("stdin", HANDLE),
                    ("stdout", HANDLE), ("stderr", HANDLE), ("attributes", _P)]

    class _Process(c.Structure):
        _fields_ = [("process", HANDLE), ("thread", HANDLE), ("pid", DWORD), ("tid", DWORD)]

    class _BasicLimits(c.Structure):
        _fields_ = [("times", c.c_longlong * 2), ("flags", DWORD),
                    ("minimum", _Z), ("maximum", _Z), ("active", DWORD),
                    ("affinity", _Z), ("priority", DWORD), ("scheduling", DWORD)]

    class _Limits(c.Structure):
        _fields_ = [("basic", _BasicLimits), ("io", c.c_ulonglong * 6),
                    ("process_memory", _Z), ("job_memory", _Z), ("peaks", _Z * 2)]


def _call(dll, name, returns, signature, *args):
    func = getattr(dll, name)
    func.argtypes = signature
    func.restype = returns
    value = func(*args)
    if returns in (BOOL, HANDLE) and not value:
        raise c.WinError(c.get_last_error())
    return value


def _close(handle):
    _call(_kernel, "CloseHandle", BOOL, [HANDLE], handle)


def _token(owner, stack):
    token = HANDLE()
    _call(_advapi, "OpenProcessToken", BOOL, [HANDLE, DWORD, _P], owner, 8, c.byref(token))
    stack.callback(_close, token)
    return token


def _info(token, which):
    buf, size = c.create_string_buffer(1024), DWORD()
    _call(_advapi, "GetTokenInformation", BOOL, [HANDLE, DWORD, _P, DWORD, _P],
          token, which, buf, len(buf), c.byref(size))
    return buf


def _sid_text(sid):
    text = c.c_wchar_p()
    _call(_advapi, "ConvertSidToStringSidW", BOOL, [_P, _P], sid, c.byref(text))
    try:
        return text.value
    finally:
        _call(_kernel, "LocalFree", None, [_P], text)


def _delete_profile(name):
    for delay in (0, 0.1, 0.2, 0.4):
        time.sleep(delay)
        result = _call(_userenv, "DeleteAppContainerProfile", DWORD, [LPCWSTR], name)
        if not result:
            return
    raise c.WinError(result)


def _isolate(work, stack):
    token = _token(-1, stack)
    if DWORD.from_buffer(_info(token, 29)).value:
        raise ValueError("Windows не поддерживает этот запуск внутри другого AppContainer.")
    name = "Ablate." + uuid.uuid4().hex
    sid = _P()
    result = _call(_userenv, "CreateAppContainerProfile", DWORD,
                   [LPCWSTR, LPCWSTR, LPCWSTR, _P, DWORD, _P],
                   name, name, "Ablate method", None, 0, c.byref(sid))
    if result or not sid.value:
        raise c.WinError(result)
    stack.callback(_delete_profile, name)
    stack.callback(_call, _advapi, "FreeSid", None, [_P], sid)
    owner = _info(token, 1)  # TokenUser
    user = _sid_text(_P.from_buffer(owner))
    # Protected DACL. No inherited permission for other apps. Worker can only
    # read and execute staged files, which are created after applying the ACL.
    acl = f"D:P(A;OICI;FA;;;{user})(A;OICI;FA;;;SY)(A;OICI;GRGX;;;{_sid_text(sid)})"
    descriptor = _P()
    _call(_advapi, "ConvertStringSecurityDescriptorToSecurityDescriptorW", BOOL,
          [LPCWSTR, DWORD, _P, _P], acl, 1, c.byref(descriptor), None)
    try:
        _call(_advapi, "SetFileSecurityW", BOOL, [LPCWSTR, DWORD, _P],
              str(work), 0x80000004, descriptor)
    finally:
        _call(_kernel, "LocalFree", None, [_P], descriptor)
    return sid


def _verify_token(process, sid):
    with ExitStack() as stack:
        token = _token(process, stack)
        actual = _info(token, 31)  # TokenAppContainerSid
        if (DWORD.from_buffer(_info(token, 29)).value != 1
                or DWORD.from_buffer(_info(token, 30)).value != 0
                or _sid_text(_P.from_buffer(actual)) != _sid_text(sid)):
            raise ValueError("Windows не подтвердила изоляцию плагина.")


def _job(stack):
    job = _call(_kernel, "CreateJobObjectW", HANDLE, [_P, LPCWSTR], None, None)
    stack.callback(_close, job)
    limits = _Limits()
    limits.basic.flags = 0x2000 | 0x008 | 0x100  # KILL_ON_JOB_CLOSE | ACTIVE_PROCESS | PROCESS_MEMORY
    limits.basic.active = 1
    limits.process_memory = 512 * 1024**2
    _call(_kernel, "SetInformationJobObject", BOOL, [HANDLE, DWORD, _P, DWORD],
          job, 9, c.byref(limits), c.sizeof(limits))
    return job


def _spawn(exe, args, sid, streams, child, stack):
    handles = (HANDLE * 3)(*(msvcrt.get_osfhandle(s.fileno()) for s in streams))
    caps = _Capabilities(sid.value, None, 0, 0)
    policy = DWORD(1)
    attributes = (
        (0x20002, handles),  # PROC_THREAD_ATTRIBUTE_HANDLE_LIST
        (0x20009, caps),     # SECURITY_CAPABILITIES
        (0x2000E, policy),   # CHILD_PROCESS_POLICY: restricted
    )
    size = _Z()
    signature = [_P, DWORD, DWORD, _P]
    _call(_kernel, "InitializeProcThreadAttributeList", DWORD, signature,
          None, len(attributes), 0, c.byref(size))
    buf = c.create_string_buffer(size.value)
    _call(_kernel, "InitializeProcThreadAttributeList", BOOL, signature,
          buf, len(attributes), 0, c.byref(size))
    child.callback(_call, _kernel, "DeleteProcThreadAttributeList", None, [_P], buf)
    for code, item in attributes:
        _call(_kernel, "UpdateProcThreadAttribute", BOOL, [_P, DWORD, _Z, _P, _Z, _P, _P],
              buf, 0, code, c.byref(item), c.sizeof(item), None, None)
    start, pi = _Startup(), _Process()
    start.cb = c.sizeof(start)
    start.flags = 0x100  # STARTF_USESTDHANDLES
    start.stdin, start.stdout, start.stderr = handles
    start.attributes = c.addressof(buf)
    # No inherited environment, project location, user configuration or secrets.
    windows = c.create_unicode_buffer(32768)
    count = _call(_kernel, "GetWindowsDirectoryW", DWORD, [_P, DWORD], windows, len(windows))
    if not 0 < count < len(windows):
        raise c.WinError(c.get_last_error())
    # Windows resolves these names when constructing the new lowbox. All
    # private path variables point to the disposable container workspace.
    variables = {name: str(exe.parent) for name in
                 ("APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "USERPROFILE")}
    variables.update(SystemRoot=windows.value, WINDIR=windows.value, SystemDrive=windows.value[:2])
    env = c.create_unicode_buffer("".join(
        f"{k}={v}\0" for k, v in sorted(variables.items(), key=lambda item: item[0].upper())))
    command = c.create_unicode_buffer(subprocess.list2cmdline(args))
    for stream in streams:
        os.set_inheritable(stream.fileno(), True)
    # DETACHED_PROCESS avoids starting a console broker in the single-process job.
    flags = 0x8 | 0x80000 | 0x400 | 0x4  # DETACHED_PROCESS | EXTENDED_STARTUPINFO | UNICODE | SUSPENDED
    _call(_kernel, "CreateProcessW", BOOL,
          [LPCWSTR, _P, _P, _P, BOOL, DWORD, _P, LPCWSTR, _P, _P],
          str(exe), command, None, None, True, flags, env, str(exe.parent), c.byref(start), c.byref(pi))
    stack.callback(_close, pi.process)
    stack.callback(_close, pi.thread)
    return pi


def _wait(process, ms):
    state = _call(_kernel, "WaitForSingleObject", DWORD, [HANDLE, DWORD], process, ms)
    if state == 0xFFFFFFFF:
        raise c.WinError(c.get_last_error())
    return state == 0


def _stop(process):
    if not _wait(process, 0):
        try:
            _call(_kernel, "TerminateProcess", BOOL, [HANDLE, DWORD], process, 1)
        except PermissionError as exc:
            # The worker may finish after the zero-time wait. Only tolerate
            # ERROR_ACCESS_DENIED if this exact process has actually exited.
            if exc.winerror != 5 or not _wait(process, 3000):
                raise
            return
        _wait(process, 3000)


def _exchange(pi, writer, reader, errors, request, timeout):
    oversized = threading.Event()
    result = bytearray()

    def send():
        with writer:
            try:
                view = memoryview(request)
                while view:
                    view = view[writer.write(view[:65536]):]
            except OSError:
                pass  # The worker may have already exited.

    def receive(stream, limit, sink):
        with stream:
            try:
                while data := stream.read(65536):
                    limit -= len(data)
                    if limit < 0:
                        oversized.set()
                        return
                    if sink is not None:
                        sink.extend(data)
            except OSError:
                oversized.set()

    threads = [threading.Thread(target=fn, args=args, daemon=True) for fn, args in (
        (send, ()), (receive, (reader, _MAX_IO, result)), (receive, (errors, 65536, None)))]
    for thread in threads:
        thread.start()
    try:
        deadline = time.monotonic() + timeout
        if _call(_kernel, "ResumeThread", DWORD, [HANDLE], pi.thread) != 1:
            raise ValueError("Windows не запустила изолированный процесс.")
        while not _wait(pi.process, 20):
            if oversized.is_set():
                break
            if time.monotonic() >= deadline:
                raise ValueError(f"Плагин не завершил расчёт за {timeout} с.")
    finally:
        _stop(pi.process)
        for thread in threads:
            thread.join(1)
    if oversized.is_set() or any(thread.is_alive() for thread in threads):
        raise ValueError("Плагин превысил допустимый размер ответа или закрыл канал данных.")
    code = DWORD()
    _call(_kernel, "GetExitCodeProcess", BOOL, [HANDLE, _P], pi.process, c.byref(code))
    if code.value or not result:
        raise ValueError(f"Ошибка расчёта в Windows AppContainer (код {code.value}).")
    return bytes(result)


def _launch(kind, runtime, request, timeout):
    with tempfile.TemporaryDirectory(prefix="Ablate-") as folder, ExitStack() as stack:
        work = Path(folder)
        sid = _isolate(work, stack)
        exe, args = _stage(work, kind, runtime)
        job = _job(stack)
        with ExitStack() as child:
            def pipe(source, target):
                r, w = os.pipe()
                return (source.enter_context(os.fdopen(r, "rb", 0)),
                        target.enter_context(os.fdopen(w, "wb", 0)))
            stdin, writer = pipe(child, stack)
            reader, stdout = pipe(stack, child)
            errors, stderr = pipe(stack, child)
            pi = _spawn(exe, args, sid, (stdin, stdout, stderr), child, stack)
            stack.callback(_stop, pi.process)
        _call(_kernel, "AssignProcessToJobObject", BOOL, [HANDLE, HANDLE], job, pi.process)
        _verify_token(pi.process, sid)
        return _exchange(pi, writer, reader, errors, request, timeout)
