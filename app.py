"""Ablate. Standard-library Tk by default, Qt through a verified optional shell pack."""
import os
import sys
import traceback
from pathlib import Path



def application():
    from PySide6.QtGui import QFont, QFontDatabase, QIcon
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Ablate")
    app.setApplicationDisplayName("Ablate · LA-ICP-MS")
    if os.name == "nt":
        if app.platformName() == "offscreen":
            for face in ("segoeui", "seguisb", "segoeuib", "arial", "arialbd"):
                QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"], "Fonts", face+".ttf")))
        app.setFont(QFont("Segoe UI", 10))
    from laicp.core_loader import ROOT
    app.setWindowIcon(QIcon(str(ROOT / "icon.ico")))
    return app


def main():
    return launch_desktop()


def launch_desktop(check_qt=None):
    if "--view" in sys.argv[1:] or any(v.startswith("--view=") for v in sys.argv[1:]):
        from laicp.cli import main as portable
        return portable()
    from laicp import components, shell_plugins
    if components.INSTALLED and not {"--safe-tk", "--safe-qt"}.intersection(sys.argv[1:]):
        from laicp.first_run import setup
        status = setup(sys.argv[1:])
        if status is not None:
            return status
    paths = [Path(arg) for arg in sys.argv[1:] if arg not in ("--safe-qt", "--safe-tk")]
    if "--safe-tk" in sys.argv[1:]:
        return shell_plugins.launch(paths, builtin=True)
    try:
        if "--safe-qt" not in sys.argv[1:]:
            result = shell_plugins.launch(paths)
            if result is not None:
                return result
        if check_qt:
            check_qt()
        from laicp.window import Workbench
    except Exception:
        if sys.stderr:
            traceback.print_exc()
        if shell_plugins.preference() == "tk" and "--safe-qt" not in sys.argv[1:]:
            # A corrupt policy must not prevent access to the built-in desktop.
            if sys.exc_info()[0] not in (OSError, ValueError, KeyError):
                raise
        return shell_plugins.launch(paths, builtin=True, fallback=True)
    from PySide6.QtWidgets import QMessageBox
    if os.name == "nt":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Ablate.LA.ICP.MS")
    app = application()

    def report(kind, error, trace):
        if sys.stderr:
            traceback.print_exception(kind, error, trace)
        QMessageBox.critical(None, "Ablate", f"Ошибка приложения\n{kind.__name__} · {error}")

    sys.excepthook = report
    window = Workbench()
    window.showMaximized()
    if paths:
        window.load_paths(paths)
    from laicp import startup_updates
    startup_updates.attach(window)
    result = app.exec()
    if window.pending_installer is not None and os.name == "nt":
        from hashlib import file_digest
        path, digest = window.pending_installer
        try:
            with path.open("rb") as stream:
                if path.is_symlink() or file_digest(stream, "sha256").hexdigest() != digest:
                    raise ValueError("Файл установщика изменился после загрузки.")
            os.startfile(str(path))
        except (ValueError, OSError) as exc:
            QMessageBox.warning(None, "Ablate", str(exc))
    return result


if __name__ == "__main__":
    sys.exit(main())
