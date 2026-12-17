"""Shared entry point for Sci discovery, setup and launch. Requires only the stdlib."""
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE if (HERE / "app.json").is_file() else HERE.parent
if __package__:
    from . import fast_start, rar_support
else:
    sys.path.insert(0, str(HERE))
    import fast_start, rar_support

APP = json.loads((ROOT / "app.json").read_text(encoding="utf-8-sig"))
VERSION = APP["python"]
MINOR = ".".join(VERSION.split(".")[:2])
SLOT = "env" + MINOR.replace(".", "")
NEED_PYTHON = 76  # Ask the Windows bootstrap for CPython, then run this same script again.
OWNER = APP["id"] + " " + VERSION
MARKER = ".ablate-pending"


class SetupError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def report(percent, text):
    if sys.stdout:
        print(percent, text, flush=True)


def platform_check(system, machine, version, libc):
    """Match the actual OS limits of our Qt wheels before creating any files."""
    arch = machine.lower()
    intel = arch in ("amd64", "x86_64")
    arm = arch in ("arm64", "aarch64")
    if system == "win32" and ((intel and version >= (10, 0, 17763)) or (arm and version >= (10, 0, 22000))):
        return
    if system == "darwin" and (intel or arm) and version >= (14, 4):
        return
    if system.startswith("linux") and libc[0] == "glibc":
        if (intel and libc[1] >= (2, 34)) or (arm and libc[1] >= (2, 39)):
            return
    raise SetupError(3, f"Нет подходящей сборки Qt для {system} {machine}. "
                     "Нужны Windows 10 1809+ x64, macOS 14.4+ или Linux "
                     "с glibc 2.34+ на x86_64 либо 2.39+ на ARM64.")


def host_check():
    version, libc = (), ("", ())
    if sys.platform == "win32":
        version = tuple(sys.getwindowsversion().platform_version)
    elif sys.platform == "darwin":
        version = tuple(map(int, platform.mac_ver()[0].split(".")[:2]))
    elif sys.platform.startswith("linux"):
        name, number = platform.libc_ver()
        if name == "glibc" and number:
            libc = name, tuple(map(int, number.split(".")[:2]))
    platform_check(sys.platform, platform.machine(), version, libc)


def python_in(folder):
    return folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def slots(root):
    # Never replace another application's Sci environment.
    return (root / SLOT, root / "env", root / "apps" / APP["id"] / SLOT)


def ready(folder):
    python = python_in(folder)
    if not (folder / "pyvenv.cfg").is_file() or not python.is_file():
        return False
    if os.name == "nt" and not python.with_name("pythonw.exe").is_file():
        return False
    if Path(sys.prefix) == folder:
        try:
            fast_start._runtime()
            return True
        except fast_start.SciUnavailable:
            return False
    try:
        return subprocess.run([str(python), "-I", "-B", str(HERE / "fast_start.py"), "--check"],
                              capture_output=True, timeout=40).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def existing(root):
    return next((folder for folder in slots(root) if not os.path.lexists(folder / MARKER) and ready(folder)), None)


def base_python(root):
    if os.name == "nt":
        candidates = [root / "runtimes" / ("python-" + VERSION + "-amd64") / "python.exe"]
    else:
        candidates = [shutil.which("python" + MINOR),
                      "/Library/Frameworks/Python.framework/Versions/" + MINOR + "/bin/python3",
                      "/opt/homebrew/bin/python" + MINOR, "/usr/local/bin/python" + MINOR]
    candidates.append(getattr(sys, "_base_executable", sys.executable))
    check = ("import sys,sysconfig,venv,ensurepip; assert sys.implementation.name=='cpython' "
             f"and sys.version_info[:2]=={tuple(map(int, MINOR.split('.')))!r} "
             "and sys.version_info.releaselevel=='final' and sys.maxsize==2**63-1 "
             "and not sysconfig.get_config_var('Py_GIL_DISABLED') "
             "and (sys.platform!='win32' or sysconfig.get_platform()=='win-amd64')")
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            try:
                if subprocess.run([str(candidate), "-I", "-B", "-c", check],
                                  capture_output=True, timeout=20).returncode == 0:
                    return Path(candidate)
            except (OSError, subprocess.SubprocessError):
                continue
    raise SetupError(NEED_PYTHON, f"Для создания среды нужен CPython {MINOR} с venv и ensurepip.")


def run(python, args, code, description):
    env = dict(os.environ, PIP_CONFIG_FILE=os.devnull)
    try:
        completed = subprocess.run([str(python), "-I", "-B", *args], env=env, capture_output=True,
                                   timeout=600 if code == 9 else 180)
    except (OSError, subprocess.SubprocessError) as exc:
        raise SetupError(code, description) from exc
    if completed.returncode:
        reason = completed.stderr.decode("utf-8", "replace").strip().splitlines()
        raise SetupError(code, description + (" " + reason[-1][:240] if reason else ""))


def prepare(root):
    """Create only an unused slot or resume our own interrupted installation."""
    root.mkdir(exist_ok=True, parents=True)
    env, _, alternate = slots(root)
    for dest in (env, alternate):
        marker = dest / MARKER
        if not os.path.lexists(dest):
            break
        if (not dest.is_symlink() and not marker.is_symlink() and marker.is_file()
                and marker.read_bytes() == OWNER.encode()):
            break
    else:
        raise SetupError(4, "Обе папки Sci заняты несовместимыми средами. Их файлы сохранены.")
    base = base_python(root)
    if not os.path.lexists(dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        pending = dest.with_name(".new-" + uuid4().hex)
        pending.mkdir()
        (pending / MARKER).write_bytes(OWNER.encode())
        pending.rename(dest)
    report(52, "Подготовка " + str(dest))
    run(base, ["-m", "venv", str(dest)], 8, "Не удалось создать виртуальную среду Sci.")
    python = python_in(dest)
    pip = ["-m", "pip", "--isolated", "--disable-pip-version-check", "--no-input"]
    report(68, "Установка компонентов Qt с PyPI…")
    run(python, [*pip, "install", "--index-url", "https://pypi.org/simple", "--no-cache-dir",
                 "--only-binary=:all:", "--require-hashes", "-r", str(ROOT / APP["requirements"])],
        9, "Не удалось установить компоненты Qt.")
    report(94, "Проверка Python, Qt и зависимостей…")
    run(python, [*pip, "check"], 10, "Проверьте зависимости Sci.")
    if not ready(dest):
        raise SetupError(10, "Проверка Python и Qt не пройдена.")
    marker.unlink()
    return dest


def setup(root):
    root.mkdir(parents=True, exist_ok=True)
    # OS locks are released even if the setup process is terminated.
    with (root / (".setup-" + SLOT + ".lock")).open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise SetupError(5, "Подготовка Sci уже выполняется.") from exc
        return existing(root) or prepare(root)


def launch(folder, args):
    if Path(sys.prefix) == folder:
        return fast_start.main()
    python = python_in(folder)
    if os.name == "nt" and sys.stdout is None:
        python = python.with_name("pythonw.exe")
    command = [str(python), "-I", "-B", str(HERE / "fast_start.py"), *args]
    if os.name == "nt":
        return subprocess.call(command)
    os.execv(command[0], command)


def main():
    args = sys.argv[1:]
    check = args == ["--check"]
    install = args == ["--setup"]
    try:
        host_check()
        root = fast_start.sci_root()
        if install:
            report(5, "Проверка среды Sci…")
        folder = existing(root)
        if check:
            if not folder:
                return 12
            return 0 if rar_support.available(root) else 14
        if install:
            result = folder or setup(root)
            if not rar_support.available(root):
                report(96, "Установка поддержки RAR в Sci…")
                run(python_in(result), [str(HERE / "rar_support.py"), "--install", str(root.resolve())],
                    15, "Не удалось установить UnRAR в Sci.")
                if not rar_support.available(root):
                    raise SetupError(15, "Проверка UnRAR не пройдена.")
            report(100, "Среда готова · " + str(result))
            return 0
        if folder is None:
            raise SetupError(75, f"Не найдена совместимая среда Sci. Запустите подготовку окружения для {APP['name']}.")
        return launch(folder, args)
    except (SetupError, OSError) as exc:
        if sys.stderr and not check:
            print(exc, file=sys.stderr)
        elif not (check or install or args == ["--probe"]) and os.name == "nt":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, str(exc), APP["name"], 16)
        return exc.code if isinstance(exc, SetupError) else 11


if __name__ == "__main__":
    raise SystemExit(main())
