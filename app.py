"""Ablate, native Qt desktop application. Accepts an optional project or data files."""
import os
import sys
import traceback
from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase, QIcon
from PySide6.QtWidgets import QApplication, QMessageBox


def application():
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
    if os.name == "nt":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Ablate.LA.ICP.MS")
    app = application()

    def report(kind, error, trace):
        if sys.stderr:
            traceback.print_exception(kind, error, trace)
        QMessageBox.critical(None, "Ablate", f"Ошибка приложения\n{kind.__name__} · {error}")

    sys.excepthook = report
    from laicp.window import Workbench
    window = Workbench()
    window.showMaximized()
    if sys.argv[1:]:
        window.load_paths([Path(arg) for arg in sys.argv[1:]])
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
