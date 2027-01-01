"""Qt entry point. Loaded only after the host has selected this plugin."""
import os
from pathlib import Path
import sys
import traceback


def application():
    from PySide6.QtGui import QFont, QFontDatabase, QIcon
    from PySide6.QtWidgets import QApplication
    from laicp.typography import font_files
    app = QApplication.instance() or QApplication(sys.argv)
    if not app.property("ablateFontsLoaded"):
        for path in font_files():
            QFontDatabase.addApplicationFont(str(path))
        app.setProperty("ablateFontsLoaded", True)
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


def launch(paths):
    from ..ui.window import Workbench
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
    from ..ui import startup_updates
    startup_updates.attach(window)
    from laicp import components
    if components.INSTALLED and app.platformName() not in {"offscreen", "minimal", "minimalegl"}:
        from PySide6.QtCore import QTimer
        QTimer.singleShot(1000, lambda: window.show_changes(automatic=True) if window.isVisible() else None)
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
