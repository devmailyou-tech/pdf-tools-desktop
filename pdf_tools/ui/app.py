"""Point d'entrée de l'interface graphique."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication

from .. import APP_NAME
from ..config import database_path
from ..services.library import Library
from .main_window import MainWindow
from .theme import STYLESHEET


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("PDF Tools Desktop")
    app.setStyle("Fusion")
    if sys.platform.startswith("win"):
        app.setFont(QFont("Segoe UI", 10))
    icon = Path(__file__).with_name("icon.png")
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    if sys.platform.startswith("win"):
        # Icône correcte dans la barre des tâches Windows (sinon celle de python.exe).
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PDFTools.Desktop")
    app.setStyleSheet(STYLESHEET)
    library = Library(database_path())
    window = MainWindow(library)
    window.show()
    # Fichiers passés en argument (ex. « Ouvrir avec PDF Tools Desktop ») : import + ouverture.
    for arg in argv[1:]:
        if arg.lower().endswith(".pdf") and Path(arg).exists():
            doc = library.import_file(arg)
            library.open(doc.id)
            window.open_in_viewer(doc.path)
    window.library_page.refresh()
    return app.exec()
