"""Use the existing shared Sci interpreter. No installs or repairs on launch."""
import importlib
from importlib import metadata
import json
import os
from pathlib import Path
import re
import sys
import sysconfig
import traceback

_HERE = Path(__file__).resolve().parent
# Inno's temporary directory contains all launcher files at the same level.
ROOT = _HERE if (_HERE / "app.json").is_file() else _HERE.parent


class SciUnavailable(RuntimeError):
    """The selected interpreter cannot run the desktop application."""


def sci_root() -> Path:
    override = os.environ.get("ABLATE_SCI_ROOT")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Sci"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Sci"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "Sci"


def storage(root):
    if sys.platform == "win32" and (root / "launcher" / "programdata.flag").is_file():
        base = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "SCI" / "Ablate"
        return base / "data", base / "logs"
    sci = sci_root()
    return sci / "apps" / "ablate" / "data", sci / "logs"


def _qt_environment():
    if sys.platform == "win32":
        for key, value in (("QT_OPENGL", "software"), ("QT_QUICK_BACKEND", "software"),
                           ("QT_ANGLE_PLATFORM", "warp"), ("QT_QPA_PLATFORM", "windows")):
            os.environ.setdefault(key, value)


def _configuration():
    try:
        info = json.loads((ROOT / "app.json").read_text(encoding="utf-8-sig"))
        for key in ("python", "qt"):
            if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", info[key]):
                raise ValueError(key)
        return info
    except (OSError, KeyError, ValueError, TypeError) as exc:
        raise SciUnavailable("Проверьте версии Python и Qt в файле app.json рядом с Ablate.") from exc


# The exact Python version in app.json pins the recovery archive only.
SUPPORTED_PYTHON = tuple((3, minor) for minor in range(15, 10, -1))


def _runtime(info=None, *, python_only=False):
    info = _configuration() if info is None else info
    bundled = tuple(map(int, info["python"].split(".")[:2]))
    help_text = ("Подготовьте окружение Sci для Ablate. Нужен стандартный CPython 3.11–3.15 "
                 "(64 бита, с GIL) с компонентом Tcl/Tk и Tkinter.")
    if (bundled not in SUPPORTED_PYTHON or sys.implementation.name != "cpython"
            or sys.version_info[:2] not in SUPPORTED_PYTHON
            or sys.version_info.releaselevel != "final"
            or sys.maxsize != 2**63 - 1 or "t" in getattr(sys, "abiflags", "")
            or (sys.platform == "win32" and sysconfig.get_platform() != "win-amd64")
            or sysconfig.get_config_var("Py_GIL_DISABLED") in (1, "1")
            or not getattr(sys, "_is_gil_enabled", lambda: True)()):
        raise SciUnavailable(f"Несовместимый интерпретатор Python {sys.version.split()[0]}.\n{help_text}")
    if not python_only:
        try:
            tk = importlib.import_module("tkinter")
            importlib.import_module("tkinter.ttk")
            tk.Tcl().eval("info patchlevel")
        except Exception as exc:
            raise SciUnavailable(f"Не удалось загрузить Tkinter. {help_text}\n{exc}") from exc


def _qt_runtime(info=None):
    info = _configuration() if info is None else info
    _runtime(info, python_only=True)
    qt = info["qt"]
    help_text = f"Подготовьте окружение Sci для Ablate. Для плагина Qt нужен PySide6 {qt}."
    try:
        pins = (ROOT / info.get("requirements", "requirements.txt")).read_text(encoding="utf-8-sig")
        for name in ("shiboken6", "PySide6-Essentials", "PySide6-Pdf"):
            versions = re.findall(rf"^{name}==([0-9.]+)(?=\s|$)", pins, re.I | re.M)
            if len(versions) != 1:
                raise SciUnavailable(f"Проверьте версию {name} в файле requirements.txt.\n{help_text}")
            found = metadata.version(name)
            if found != versions[0]:
                raise SciUnavailable(f"Установлен {name} {found}, нужен {versions[0]}.\n{help_text}")
        pyside = importlib.import_module("PySide6").__version__
        core = importlib.import_module("PySide6.QtCore")
        if pyside != qt or core.qVersion() != qt:
            raise SciUnavailable(f"Найдены PySide6 {pyside} и Qt {core.qVersion()}.\n{help_text}")
        for module in ("QtGui", "QtWidgets", "QtPdf", "QtSvg", "QtNetwork"):
            importlib.import_module("PySide6." + module)
        return pyside, core.qVersion()
    except (ImportError, OSError, AttributeError) as exc:
        raise SciUnavailable(f"Не удалось загрузить компоненты Qt.\n{help_text}\n{exc}") from exc


def main():
    if sys.argv[1:] in (["--check"], ["--check-qt"]):
        # A prospective interpreter may be too old for any application module.
        try:
            if sys.argv[1] == "--check-qt":
                _qt_runtime()
            else:
                _runtime()
            return 0
        except Exception:
            return 75
    sys.path.insert(0, str(ROOT))
    if sys.argv[1:2] == ["--cli"]:
        from laicp.cli import main as command
        return command(sys.argv[2:])
    if sys.argv[1:2] == ["--plugins"]:
        from laicp.extensions import main as command
        return command(sys.argv[2:])
    data_root, log_root = storage(ROOT)
    data = os.environ.setdefault("ABLATE_DATA_DIR", str(data_root))
    logs = os.environ.setdefault("ABLATE_LOG_DIR", str(log_root))
    _qt_environment()
    probe = sys.argv[1:] == ["--probe"]
    try:
        info = _configuration()
        _runtime(info, python_only=True)
        if (ROOT / "launcher/programdata.flag").is_file():
            import laicp  # Mount the selected Shell before importing its entry point.
        if sys.argv[1:] in (["--setup-tk"], ["--setup-qt"]):
            from laicp.shell_plugins import configure_desktop
            return configure_desktop(sys.argv[1] == "--setup-qt")
        module = importlib.import_module(info["entry_module"])
        if probe:
            _runtime(info)
            from laicp.tk_shell import Desktop
            from laicp.composition import layout_plan
            from laicp.standard_library import StandardLibrary
            layout_plan()
            if not StandardLibrary(ROOT / "launcher" / "probe-missing.db").entries():
                raise ValueError("Нет встроенных эталонов.")
            if sys.stdout:
                print(f"OK  {sys.executable}  Python {sys.version.split()[0]}  "
                      f"Tkinter  {Desktop.__name__}")
            return 0
        Path(data).mkdir(parents=True, exist_ok=True)
        Path(logs).mkdir(parents=True, exist_ok=True)
        if hasattr(module, "launch_desktop"):
            return module.launch_desktop(lambda: _qt_runtime(info))
        _qt_runtime(info)  # Older Shell releases always start Qt.
        return module.main()
    except Exception as exc:
        if sys.stderr:
            if isinstance(exc, SciUnavailable):
                print(exc, file=sys.stderr)
            else:
                traceback.print_exc()
        if not probe:
            log = Path(logs) / "ablate_console.log"
            message = f"Ошибка запуска Ablate\n{sys.executable}\n{exc}"
            try:
                log.parent.mkdir(parents=True, exist_ok=True)
                log.write_text(traceback.format_exc(), encoding="utf-8")
                message += f"\n\nЖурнал ошибок\n{log}"
            except OSError:
                pass
            if sys.platform == "win32":
                import ctypes
                ctypes.windll.user32.MessageBoxW(None, message, "Ablate", 16)
        return 75 if isinstance(exc, (ImportError, SciUnavailable)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
