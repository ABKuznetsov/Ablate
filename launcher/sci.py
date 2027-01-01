"""Discover Python/Tk and start Ablate. Install the optional Qt runtime only on request."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import platform
import re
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
MINOR = ("%d.%d" % sys.version_info[:2] if sys.version_info[:2] in fast_start.SUPPORTED_PYTHON
         else VERSION.rsplit(".", 1)[0])
SLOT = "env" + MINOR.replace(".", "")
NEED_PYTHON = 76  # Ask the Windows bootstrap for CPython, then run this same script again.
OWNER = APP["id"] + " " + (VERSION if VERSION.startswith(MINOR + ".") else MINOR)
MARKER = ".ablate-pending"
_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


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


def host_check(*, qt=False):
    # The minimum Windows version is common to the installer and the launchers.
    # Other systems can use their own Tk regardless of Qt wheel availability.
    if not qt and sys.platform != "win32":
        return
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
    if folder.name == "python" or folder.parent.name == "runtimes":
        return folder / ("python.exe" if os.name == "nt" else "bin/python3")
    return folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def slots(root):
    # Never replace another application's Sci environment.
    return (root / SLOT, root / "env", root / "apps" / APP["id"] / SLOT)


def all_slots(root):
    """Public Sci environments, then Ablate's own slots. Ignore interrupted setups."""
    names = ["env"]
    if sys.platform == "darwin":
        names.append("env-" + platform.machine().lower())
    for major, minor in fast_start.SUPPORTED_PYTHON:
        for separator in ("", "-", "_"):
            names.extend((f"env{separator}{major}{minor}", f"env{separator}{major}.{minor}"))
    local = root / "apps" / APP["id"]
    paths = [root / name for name in names] + [local / ("env%d%d" % pair) for pair in fast_start.SUPPORTED_PYTHON]
    return tuple(p for p in paths if p.is_dir() and not p.is_symlink()
                 and not any(os.path.lexists(p / tag) for tag in (MARKER, ".installing")))


def managed_pythons(root):
    standalone = root / "python"
    if (not standalone.is_symlink() and not any(os.path.lexists(standalone / tag)
                                                for tag in (MARKER, ".installing"))):
        yield python_in(standalone)
    for folder in sorted((root / "runtimes").glob("python-3.*"), reverse=True):
        if (re.fullmatch(r"python-3\.\d+\.\d+(?:-[a-zA-Z0-9_]+)?", folder.name)
                and not folder.is_symlink() and not any(os.path.lexists(folder / tag)
                                                        for tag in (MARKER, ".installing"))):
            yield python_in(folder)


def candidates(root):
    yield from all_slots(root)
    for executable in managed_pythons(root):
        if executable.is_file():
            yield executable.parent if os.name == "nt" else executable.parents[1]


def ready(folder):
    python = python_in(folder)
    if not python.is_file() or (folder.name.startswith("env") and not (folder / "pyvenv.cfg").is_file()):
        return False
    if os.name == "nt" and not python.with_name("pythonw.exe").is_file():
        return False
    if Path(sys.prefix) == folder:
        try:
            fast_start._runtime()
            return True
        except (fast_start.SciUnavailable, OSError, ImportError):
            return False
    try:
        return subprocess.run([str(python), "-I", "-B", str(HERE / "fast_start.py"), "--check"],
                              capture_output=True, timeout=40, creationflags=_HIDDEN).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def existing(root):
    return next((folder for folder in candidates(root) if ready(folder)), None)


def base_python(root):
    seeds = [getattr(sys, "_base_executable", sys.executable), *managed_pythons(root)]
    if os.name != "nt":
        seeds.extend([shutil.which("python" + MINOR),
                           "/Library/Frameworks/Python.framework/Versions/" + MINOR + "/bin/python3",
                           "/opt/homebrew/bin/python" + MINOR, "/usr/local/bin/python" + MINOR])
    check = ("import sys,sysconfig,venv,ensurepip,tkinter; tkinter.Tcl(); assert sys.implementation.name=='cpython' "
             f"and sys.version_info[:2]=={tuple(map(int, MINOR.split('.')))!r} "
             "and sys.version_info.releaselevel=='final' and sys.maxsize==2**63-1 "
             "and not sysconfig.get_config_var('Py_GIL_DISABLED') "
             "and (sys.platform!='win32' or sysconfig.get_platform()=='win-amd64')")
    for candidate in seeds:
        if candidate and Path(candidate).is_file():
            try:
                if subprocess.run([str(candidate), "-I", "-B", "-c", check],
                                  capture_output=True, timeout=20, creationflags=_HIDDEN).returncode == 0:
                    return Path(candidate)
            except (OSError, subprocess.SubprocessError):
                continue
    raise SetupError(NEED_PYTHON, "Для создания среды нужен CPython 3.11–3.15 с Tk, venv и ensurepip.")


def run(python, args, code, description):
    env = dict(os.environ, PIP_CONFIG_FILE=os.devnull)
    try:
        completed = subprocess.run([str(python), "-I", "-B", *args], env=env, capture_output=True, creationflags=_HIDDEN,
                                   timeout=600 if code == 9 else 180)
    except (OSError, subprocess.SubprocessError) as exc:
        raise SetupError(code, description) from exc
    if completed.returncode:
        reason = completed.stderr.decode("utf-8", "replace").strip().splitlines()
        raise SetupError(code, description + (" " + reason[-1][:240] if reason else ""))


def prepare(root, *, private=False):
    """Create only an unused slot or resume our own interrupted installation."""
    root.mkdir(exist_ok=True, parents=True)
    env, _, alternate = slots(root)
    for dest in ((alternate,) if private else (env, alternate)):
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
    try:
        run(base, ["-m", "venv", str(dest)], 8, "Не удалось создать виртуальную среду Sci.")
    except SetupError as exc:
        # Some Windows distributions have Tcl/Tk but no usable pip bootstrap.
        # Neither the Tk shell nor the numerical modules require pip.
        if "ensurepip" not in str(exc):
            raise
        run(base, ["-m", "venv", str(dest), "--without-pip"], 8, "Не удалось создать среду Sci с Tk.")
    report(94, "Проверка Python и Tk…")
    if not ready(dest):
        raise SetupError(10, "Проверка Python и Tk не пройдена.")
    marker.unlink()
    return dest


@contextmanager
def _setup_lock(root):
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
        yield


def setup(root):
    with _setup_lock(root):
        return existing(root) or prepare(root)


def _console_python():
    python = Path(sys.executable)
    if os.name == "nt" and python.with_name("python.exe").is_file():
        return python.with_name("python.exe")
    return python


def _qt_check(python):
    # Never load Qt DLLs in the running Tk interpreter, including during repairs.
    try:
        result = subprocess.run([str(python), "-I", "-B", str(HERE / "fast_start.py"), "--check-qt"],
                                capture_output=True, timeout=45, creationflags=_HIDDEN)
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def existing_qt(root, *, current=False):
    """Probe outside Tk. Never import Qt or run pip in a candidate during discovery."""
    here = Path(sys.prefix).resolve()
    if current and _qt_check(_console_python()):
        return here
    for folder in candidates(root):
        if current and folder.resolve() == here:
            continue
        python = python_in(folder)
        if python.is_file() and _qt_check(python):
            return folder
    return None


def qt_ready():
    return existing_qt(fast_start.sci_root(), current=True) is not None


def install_qt():
    """Only explicit activation can install Qt, always in Ablate's private environment."""
    root = fast_start.sci_root().resolve()
    found = existing_qt(root, current=True)
    if found:
        return found
    host_check(qt=True)
    try:
        with _setup_lock(root):
            found = existing_qt(root)
            if found:
                return found
            folder = slots(root)[2]
            if folder not in all_slots(root) or not ready(folder):
                folder = prepare(root, private=True)
            python = python_in(folder)
            packages = folder / ("Lib/site-packages" if os.name == "nt" else f"lib/python{MINOR}/site-packages")
            if not (packages / "pip/__main__.py").is_file():
                run(python, ["-m", "ensurepip", "--upgrade"], 9, "Для загрузки Qt нужен pip в Sci.")
            pip = ["-m", "pip", "--isolated", "--disable-pip-version-check", "--no-input"]
            wheelhouse = ROOT / "offline" / "wheels" / APP["version"]
            source = (["--no-index", "--find-links", str(wheelhouse)] if wheelhouse.is_dir()
                      else ["--index-url", "https://pypi.org/simple"])
            run(python, [*pip, "install", *source, "--no-cache-dir",
                         "--no-user", "--only-binary=:all:", "--require-hashes",
                         "-r", str(ROOT / APP["requirements"])], 9, "Не удалось установить компоненты Qt.")
            run(python, [*pip, "check"], 10, "Проверьте зависимости Sci.")
            if not _qt_check(python):
                raise SetupError(10, "Не удалось загрузить компоненты Qt после установки.")
            (folder / ".ablate-qt").touch()
            return folder
    except OSError as exc:
        raise SetupError(11, f"Не удалось подготовить Qt в Sci. {exc}") from exc


def launch(folder, args):
    if Path(sys.prefix) == folder:
        return fast_start.main()
    python = python_in(folder)
    if os.name == "nt" and sys.stdout is None and python.with_name("pythonw.exe").is_file():
        python = python.with_name("pythonw.exe")
    command = [str(python), "-I", "-B", str(HERE / "fast_start.py"), *args]
    if os.name == "nt":
        return subprocess.call(command, creationflags=_HIDDEN if sys.stdout is None else 0)
    os.execv(command[0], command)


def main():
    args = sys.argv[1:]
    if args[:1] in (["--cli"], ["--plugins"]):
        # Batch clients use the invoking interpreter. Never probe GUI packages or run setup.
        fast_start._runtime(python_only=True)
        return fast_start.main()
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
            if not (HERE / "programdata.flag").is_file():
                # Direct source launches can use plain CPython with the standard Tk module.
                try:
                    fast_start._runtime()
                except (fast_start.SciUnavailable, ImportError, OSError):
                    pass
                else:
                    return fast_start.main()
            raise SetupError(75, f"Не найдена совместимая среда Sci. Запустите подготовку окружения для {APP['name']}.")
        # The profile supplies only a registered identifier. Never load a path from it.
        profile = Path(os.environ.get("ABLATE_LOCAL_DATA_DIR") or root / "apps" / APP["id"])
        try:
            qt = json.loads((profile / "shell.json").read_text(encoding="utf-8"))["id"] == "shell-qt"
        except (OSError, KeyError, TypeError, ValueError):
            qt = False
        if args in (["--safe-qt"], ["--setup-qt"]) or (qt and "--safe-tk" not in args):
            folder = existing_qt(root) or folder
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
