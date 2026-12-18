"""Point d'entrée de l'interface graphique."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QLibraryInfo, QLocale, Qt, QTranslator
from PySide6.QtGui import QFont, QGuiApplication, QIcon
from PySide6.QtWidgets import QApplication

from .. import APP_NAME
from ..config import database_path
from ..i18n import is_right_to_left, preferred_language, set_language
from ..services.library import Library
from .main_window import MainWindow
from .theme import STYLESHEET


_qt_translator: QTranslator | None = None


def apply_language(code: str) -> None:
    """Langue des textes et sens de lecture (l'arabe se lit de droite à gauche). Les nombres gardent le format
    du système : chiffres occidentaux dans les champs, même en arabe."""
    global _qt_translator
    code = set_language(code)
    QGuiApplication.setLayoutDirection(Qt.RightToLeft if is_right_to_left() else Qt.LeftToRight)
    # Textes fournis par Qt lui-même : boutons Oui / Non / Annuler, menus contextuels des champs…
    if _qt_translator is not None:
        QCoreApplication.removeTranslator(_qt_translator)
    _qt_translator = QTranslator()
    if _qt_translator.load(f"qtbase_{code}", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        QCoreApplication.installTranslator(_qt_translator)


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
    apply_language(preferred_language(QLocale.system().name()))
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
