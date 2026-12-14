"""Fenêtre principale : navigation, menus, glisser-déposer, liaison des pages."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QListWidget, QMainWindow, QMessageBox,
    QProgressDialog, QPushButton, QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .. import APP_NAME, __version__
from ..config import default_output_dir
from . import dialogs
from ..core import registry
from ..services.library import Library
from .library_page import LibraryPage
from .tool_dialog import ToolDialog
from .tools_page import ToolsPage
from .viewer import ViewerPage
from .workers import FunctionWorker

NAV = [("library", "📚  Bibliothèque"), ("recent", "🕘  Récents"), ("favorites", "★  Favoris"),
       ("viewer", "📄  Lecteur"), ("tools", "🧰  Outils PDF"), ("history", "📜  Historique")]


class HistoryPage(QWidget):
    def __init__(self, library: Library) -> None:
        super().__init__()
        self.library = library
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        head = QHBoxLayout()
        title = QLabel("Historique des opérations")
        title.setObjectName("PageTitle")
        clear = QPushButton("Effacer l'historique")
        clear.clicked.connect(self._clear)
        head.addWidget(title)
        head.addStretch()
        head.addWidget(clear)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Date", "Outil", "Statut", "Entrées", "Résultats", "Durée"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.cellDoubleClicked.connect(self._open_output)
        layout.addLayout(head)
        layout.addWidget(self.table)

    def refresh(self) -> None:
        ops = self.library.repo.operations()
        self.table.setRowCount(len(ops))
        for r, op in enumerate(ops):
            status = {"ok": "✓ Réussi", "erreur": "✗ Erreur", "annulé": "⚠ Annulé",
                      "avertissement": "✓ Réussi (avertissements)"}.get(op["status"], op["status"])
            values = [op["created_at"], op["tool_name"], status,
                      ", ".join(Path(p).name for p in op["inputs"]),
                      ", ".join(Path(p).name for p in op["outputs"]) or op["message"],
                      f"{op['duration_ms'] / 1000:.1f} s"]
            for c, v in enumerate(values):
                item = QTableWidgetItem(v)
                if c == 4:
                    item.setToolTip("\n".join(op["outputs"]) or op["message"])
                    item.setData(Qt.UserRole, op["outputs"][0] if op["outputs"] else None)
                self.table.setItem(r, c, item)

    def _open_output(self, row, _col) -> None:
        path = self.table.item(row, 4).data(Qt.UserRole)
        if path and Path(path).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))

    def _clear(self) -> None:
        if dialogs.question(self, "Historique", "Effacer tout l'historique ?"):
            self.library.repo.clear_operations()
            self.refresh()


class MainWindow(QMainWindow):
    def __init__(self, library: Library) -> None:
        super().__init__()
        self.library = library
        self.setWindowTitle(f"{APP_NAME}")
        self.resize(1320, 840)
        self.setAcceptDrops(True)

        # --- Barre latérale ---
        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(210)
        sl = QVBoxLayout(sidebar)
        sl.setContentsMargins(0, 0, 0, 12)
        app_title = QLabel("PDF Tools")
        app_title.setObjectName("AppTitle")
        subtitle = QLabel(f"Desktop · v{__version__} · 100 % hors ligne")
        subtitle.setObjectName("AppSubtitle")
        self.nav = QListWidget()
        for _, label in NAV:
            self.nav.addItem(label)
        sl.addWidget(app_title)
        sl.addWidget(subtitle)
        sl.addWidget(self.nav, 1)

        # --- Pages ---
        self.library_page = LibraryPage(library)
        self.viewer_page = ViewerPage()
        self.tools_page = ToolsPage()
        self.history_page = HistoryPage(library)
        self.stack = QStackedWidget()
        for w in (self.library_page, self.viewer_page, self.tools_page, self.history_page):
            self.stack.addWidget(w)

        central = QWidget()
        cl = QHBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(sidebar)
        cl.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        # --- Signaux ---
        self.nav.currentRowChanged.connect(self._navigate)
        self.library_page.open_requested.connect(self.open_in_viewer)
        self.library_page.tool_requested.connect(self.open_tool)
        self.library_page.import_requested.connect(self.import_files)
        self.library_page.import_folder_requested.connect(self.import_folder)
        self.library_page.create_requested.connect(self.create_pdf)
        self.library_page.status.connect(lambda m: self.statusBar().showMessage(m, 5000))
        self.tools_page.tool_requested.connect(lambda tid: self.open_tool(tid, self._context_files()))
        self.viewer_page.tools_requested.connect(self._tools_for_file)

        self._build_menus()
        self.statusBar().showMessage(f"{library.repo.count()} document(s) dans la bibliothèque")
        self.nav.setCurrentRow(0)

    # --- Menus ---
    def _build_menus(self) -> None:
        file_menu = self.menuBar().addMenu("&Fichier")
        for text, shortcut, slot in (
            ("Ouvrir un PDF…", QKeySequence.Open, self.open_file),
            ("Importer des PDF…", "Ctrl+I", self.import_files),
            ("Importer un dossier…", "Ctrl+Shift+I", self.import_folder),
            ("Créer un PDF vierge…", QKeySequence.New, self.create_pdf),
            (None, None, None),
            ("Exporter le catalogue…", None, self.export_catalog),
            ("Importer un catalogue…", None, self.import_catalog),
            ("Vérifier les fichiers introuvables", None, self.check_missing),
            (None, None, None),
            ("Quitter", QKeySequence.Quit, self.close),
        ):
            if text is None:
                file_menu.addSeparator()
                continue
            act = QAction(text, self)
            if shortcut:
                act.setShortcut(QKeySequence(shortcut))
            act.triggered.connect(slot)
            file_menu.addAction(act)

        tools_menu = self.menuBar().addMenu("&Outils")
        for category, tools in registry.by_category().items():
            sub = tools_menu.addMenu(category)
            for t in tools:
                sub.addAction(t.name, lambda tid=t.id: self.open_tool(tid, self._context_files()))

        help_menu = self.menuBar().addMenu("&Aide")
        help_menu.addAction("Ouvrir le dossier de sortie par défaut", lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(self._output_dir()))))
        help_menu.addAction("À propos", self.about)

    def _output_dir(self) -> Path:
        d = Path(self.library.repo.get_setting("output_dir") or default_output_dir())
        d.mkdir(parents=True, exist_ok=True)
        return d

    # --- Navigation ---
    def _navigate(self, row: int) -> None:
        key = NAV[row][0]
        if key in ("library", "recent", "favorites"):
            self.library_page.set_mode(key)
            self.stack.setCurrentWidget(self.library_page)
        elif key == "viewer":
            self.stack.setCurrentWidget(self.viewer_page)
        elif key == "tools":
            self.stack.setCurrentWidget(self.tools_page)
        elif key == "history":
            self.history_page.refresh()
            self.stack.setCurrentWidget(self.history_page)

    def _select_nav(self, key: str) -> None:
        self.nav.setCurrentRow([k for k, _ in NAV].index(key))

    def _context_files(self) -> list[str]:
        """Fichiers proposés par défaut à un outil : sélection de la bibliothèque ou document affiché."""
        if self.stack.currentWidget() is self.viewer_page and self.viewer_page.current_path():
            return [str(self.viewer_page.current_path())]
        return [d.path for d in self.library_page.selected_docs()]

    # --- Ouverture / outils ---
    def open_in_viewer(self, path: str) -> None:
        if self.viewer_page.open(path):
            self._select_nav("viewer")

    def open_file(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Ouvrir un PDF", "", "PDF (*.pdf)")
        for p in paths:
            try:
                doc = self.library.import_file(p)
                self.library.open(doc.id)
            except Exception as exc:
                dialogs.warning(self, "Ouvrir", str(exc))
                continue
            self.open_in_viewer(p)
        self.library_page.refresh()

    def _tools_for_file(self, path: str) -> None:
        self.library_page.search.clear()
        self._select_nav("tools")

    def open_tool(self, tool_id: str, files: list[str] | None = None) -> None:
        tool = registry.get(tool_id)
        files = [Path(f) for f in files or [] if Path(f).suffix.lower() in tool.accepts]
        dialog = ToolDialog(tool, files, repo=self.library.repo, parent=self)
        dialog.outputs_ready.connect(self._import_outputs)
        dialog.exec()
        dialog.deleteLater()
        self.history_page.refresh()

    def _import_outputs(self, paths: list) -> None:
        imported, _ = self.library.import_many(paths)
        self.library_page.reload_filters()
        self.library_page.refresh()
        if imported:
            self.statusBar().showMessage(f"{len(imported)} fichier(s) ajouté(s) à la bibliothèque", 6000)

    # --- Import ---
    def import_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Importer des PDF", "", "PDF (*.pdf)")
        if paths:
            self.import_paths(paths)

    def import_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Importer tous les PDF d'un dossier (sous-dossiers inclus)")
        if folder:
            self.import_paths([folder])

    def import_paths(self, paths: list[str]) -> None:
        dlg = QProgressDialog("Import en cours…", "Annuler", 0, 1000, self)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(300)

        def job(progress, cancelled):
            def cb(i, total, name):
                if cancelled():
                    from ..core.tool import Cancelled
                    raise Cancelled()
                progress(i / max(total, 1), f"{i + 1}/{total} · {name}")
            return self.library.import_many(paths, progress=cb)

        worker = FunctionWorker(job)
        worker.signals.progress.connect(lambda f, m: (dlg.setValue(int(f * 1000)), dlg.setLabelText(m)))
        worker.signals.finished.connect(lambda res: self._import_done(dlg, *res))
        worker.signals.failed.connect(lambda msg, _c: (dlg.close(), self.library_page.refresh(),
                                                       self.statusBar().showMessage(msg.splitlines()[0], 6000)))
        dlg.canceled.connect(worker.cancel)
        from PySide6.QtCore import QThreadPool
        QThreadPool.globalInstance().start(worker)

    def _import_done(self, dlg, imported, errors) -> None:
        dlg.close()
        self.library_page.reload_filters()
        self.library_page.refresh()
        self.statusBar().showMessage(f"{len(imported)} document(s) importé(s)", 6000)
        if errors:
            dialogs.warning(self, "Import", f"{len(errors)} fichier(s) ignoré(s) :\n\n" + "\n".join(errors[:15]))

    def create_pdf(self) -> None:
        pages, ok = QInputDialog.getInt(self, "Créer un PDF", "Nombre de pages vierges (A4) :", 1, 1, 500)
        if not ok:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Enregistrer le nouveau PDF",
                                              str(self._output_dir() / "nouveau.pdf"), "PDF (*.pdf)")
        if path:
            doc = self.library.create_blank(path, pages)
            self.library_page.refresh()
            self.open_in_viewer(doc.path)

    # --- Catalogue ---
    def export_catalog(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Exporter le catalogue", "catalogue_pdf_tools.json",
                                              "Catalogue (*.json)")
        if path:
            self.library.export_catalog(path)
            self.statusBar().showMessage(f"Catalogue exporté : {path}", 6000)

    def import_catalog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Importer un catalogue", "", "Catalogue (*.json)")
        if not path:
            return
        try:
            count, errors = self.library.import_catalog(path)
        except Exception as exc:
            dialogs.warning(self, "Importer un catalogue", str(exc))
            return
        self.library_page.reload_filters()
        self.library_page.refresh()
        msg = f"{count} document(s) importé(s)."
        if errors:
            msg += f"\n{len(errors)} introuvable(s) :\n" + "\n".join(errors[:10])
        dialogs.information(self, "Importer un catalogue", msg)

    def check_missing(self) -> None:
        missing = self.library.missing()
        if not missing:
            dialogs.information(self, "Vérification", "Tous les fichiers du catalogue sont présents.")
            return
        if dialogs.question(
                self, "Fichiers introuvables",
                f"{len(missing)} fichier(s) introuvable(s) :\n\n" + "\n".join(d.path for d in missing[:15])
                + "\n\nLes retirer du catalogue ?"):
            for d in missing:
                self.library.delete(d.id)
            self.library_page.refresh()

    def about(self) -> None:
        QMessageBox.about(self, "À propos",
                          f"<h3>{APP_NAME} {__version__}</h3><p>Gestion complète des PDF, entièrement hors ligne.</p>"
                          f"<p>{len(registry.all())} outils disponibles.<br>Moteurs : PyMuPDF, pikepdf, pyHanko, "
                          "pdf2docx ; LibreOffice et Tesseract (optionnels).</p>")

    # --- Glisser-déposer ---
    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        pdfs = [p for p in paths if Path(p).is_dir() or p.lower().endswith(".pdf")]
        if pdfs:
            self.import_paths(pdfs)
            self._select_nav("library")
