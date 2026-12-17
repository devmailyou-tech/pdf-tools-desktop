"""Fenêtre principale : navigation, menus, glisser-déposer, liaison des pages."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMainWindow,
    QMessageBox,
    QProgressDialog, QPushButton, QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .. import APP_NAME, __version__
from ..config import default_output_dir
from . import dialogs
from ..core import registry
from ..services.library import Library
from .editor import EditorPage
from .external_editor import choose_editor, set_builtin_handler
from .icons import icon
from .library_page import LibraryPage
from .responsive import ElidedLabel
from .tool_dialog import ToolDialog
from .tools_page import ToolsPage
from .viewer import ViewerPage
from .workers import FunctionWorker

NAV = [("library", "Bibliothèque", "library"), ("recent", "Récents", "recent"),
       ("favorites", "Favoris", "favorite"), ("viewer", "Lecteur", "viewer"), ("editor", "Éditeur", "editor"),
       ("tools", "Outils PDF", "tools"), ("history", "Historique", "history")]


COLLAPSE_WIDTH = 1040              # en dessous, la barre latérale se réduit aux icônes
SIDEBAR_WIDTH, SIDEBAR_COLLAPSED = 224, 72


class HistoryPage(QWidget):
    def __init__(self, library: Library) -> None:
        super().__init__()
        self.library = library
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        head = QHBoxLayout()
        title = ElidedLabel("Historique des opérations")
        title.setObjectName("PageTitle")
        self.clear_btn = clear = QPushButton("Effacer l'historique")
        clear.clicked.connect(self._clear)
        self.empty = QLabel("<b>Aucune opération pour l'instant</b><br>Chaque outil lancé apparaîtra ici, avec ses "
                            "fichiers et sa durée. Un double-clic ouvrira le dossier du résultat.")
        self.empty.setObjectName("EmptyState")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        head.addWidget(title, 1)
        head.addWidget(clear)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Date", "Outil", "Statut", "Entrées", "Résultats", "Durée"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.cellDoubleClicked.connect(self._open_output)
        layout.addLayout(head)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.empty, 1)
        self.refresh()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.table.setColumnHidden(5, self.width() < 820)  # durée, puis fichiers d'entrée
        self.table.setColumnHidden(3, self.width() < 680)

    def refresh(self) -> None:
        ops = self.library.repo.operations()
        self.table.setRowCount(len(ops))
        self.table.setVisible(bool(ops))
        self.empty.setVisible(not ops)
        self.clear_btn.setEnabled(bool(ops))
        for r, op in enumerate(ops):
            status = {"ok": "✓ Réussi", "erreur": "✗ Erreur", "annulé": "⚠ Annulé",
                      "avertissement": "✓ Réussi (avertissements)"}.get(op["status"], op["status"])
            values = [op["created_at"], op["tool_name"], status,
                      ", ".join(Path(p).name for p in op["inputs"]),
                      ", ".join(Path(p).name for p in op["outputs"]) or op["message"],
                      f"{op['duration_ms'] / 1000:.1f} s"]
            for c, v in enumerate(values):
                item = QTableWidgetItem(v)
                if c == 2:
                    item.setForeground(QColor({"ok": "#15803D", "erreur": "#C72823"}.get(op["status"], "#B45309")))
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
        area = self.screen().availableGeometry()
        self.resize(min(1320, area.width() - 40), min(840, area.height() - 60))
        self.setMinimumSize(560, 440)
        self.setAcceptDrops(True)

        # --- Barre latérale ---
        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        self.sidebar = sidebar
        sl = QVBoxLayout(sidebar)
        sl.setContentsMargins(0, 0, 0, 12)
        brand = QHBoxLayout()
        brand.setContentsMargins(17, 20, 16, 18)
        brand.setSpacing(10)
        logo = QLabel("PDF")
        logo.setObjectName("Logo")
        logo.setAlignment(Qt.AlignCenter)
        logo.setFixedSize(38, 38)
        self.brand_names = QWidget()
        names = QVBoxLayout(self.brand_names)
        names.setContentsMargins(0, 0, 0, 0)
        names.setSpacing(0)
        app_title = QLabel("PDF Tools")
        app_title.setObjectName("AppTitle")
        subtitle = QLabel(f"Desktop · v{__version__}")
        subtitle.setObjectName("AppSubtitle")
        names.addWidget(app_title)
        names.addWidget(subtitle)
        brand.addWidget(logo)
        brand.addWidget(self.brand_names)
        brand.addStretch()
        open_btn = QPushButton("Ouvrir un PDF")
        open_btn.setIcon(icon("add", "#FFFFFF", 16))
        open_btn.setObjectName("SidebarAction")
        open_btn.setCursor(Qt.PointingHandCursor)
        open_btn.setToolTip("Ouvrir un PDF (Ctrl+O)")
        open_btn.clicked.connect(self.open_file)
        self.open_btn = open_btn
        self.nav = QListWidget()
        self.nav.setCursor(Qt.PointingHandCursor)
        self.nav.setIconSize(QSize(18, 18))
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for _, label, icon_name in NAV:
            self.nav.addItem(QListWidgetItem(icon(icon_name, "#AEB4C2", selected="#FFFFFF"), label))
        footer = QLabel("100 % hors ligne · vos fichiers\nne quittent jamais votre ordinateur")
        footer.setObjectName("SidebarFooter")
        self.footer = footer
        sl.addLayout(brand)
        sl.addWidget(open_btn)
        sl.addSpacing(10)
        sl.addWidget(self.nav, 1)
        sl.addWidget(footer)

        # --- Pages ---
        self.library_page = LibraryPage(library)
        self.viewer_page = ViewerPage()
        self.editor_page = EditorPage()
        self.tools_page = ToolsPage()
        self.history_page = HistoryPage(library)
        self.stack = QStackedWidget()
        for w in (self.library_page, self.viewer_page, self.editor_page, self.tools_page, self.history_page):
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
        self.viewer_page.edit_requested.connect(self.edit_in_editor)
        self.library_page.edit_requested.connect(self.edit_in_editor)
        self.editor_page.open_requested.connect(self.edit_file)
        self.editor_page.about_to_write.connect(self._before_editor_write)
        self.editor_page.saved.connect(self._editor_saved)
        set_builtin_handler(self.edit_in_editor)
        self._reopen_in_viewer: str | None = None

        self._build_menus()
        self.statusBar().showMessage(f"{library.repo.count()} document(s) dans la bibliothèque")
        self.nav.setCurrentRow(0)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._collapse_sidebar(self.width() < COLLAPSE_WIDTH)

    def _collapse_sidebar(self, collapsed: bool) -> None:
        self.sidebar.setFixedWidth(SIDEBAR_COLLAPSED if collapsed else SIDEBAR_WIDTH)
        self.brand_names.setVisible(not collapsed)
        self.footer.setVisible(not collapsed)
        self.open_btn.setText("" if collapsed else "Ouvrir un PDF")
        for row, (_, label, _icon) in enumerate(NAV):
            item = self.nav.item(row)
            item.setText("" if collapsed else label)
            item.setToolTip(label if collapsed else "")
            item.setData(Qt.AccessibleTextRole, label)

    # --- Menus ---
    def _build_menus(self) -> None:
        file_menu = self.menuBar().addMenu("&Fichier")
        for text, shortcut, slot in (
            ("Ouvrir un PDF…", QKeySequence.Open, self.open_file),
            ("Importer des PDF…", "Ctrl+I", self.import_files),
            ("Importer un dossier…", "Ctrl+Shift+I", self.import_folder),
            ("Créer un PDF vierge…", QKeySequence.New, self.create_pdf),
            ("Modifier un PDF…", "Ctrl+E", self.edit_file),
            (None, None, None),
            ("Exporter le catalogue…", None, self.export_catalog),
            ("Importer un catalogue…", None, self.import_catalog),
            ("Vérifier les fichiers introuvables", None, self.check_missing),
            (None, None, None),
            ("Choisir l'éditeur PDF…", None, lambda: choose_editor(self.library.repo, self)),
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
        elif key == "editor":
            self.stack.setCurrentWidget(self.editor_page)
        elif key == "tools":
            self.stack.setCurrentWidget(self.tools_page)
        elif key == "history":
            self.history_page.refresh()
            self.stack.setCurrentWidget(self.history_page)

    def _select_nav(self, key: str) -> None:
        self.nav.setCurrentRow([k for k, *_ in NAV].index(key))

    def _context_files(self) -> list[str]:
        """Fichiers proposés par défaut à un outil : sélection de la bibliothèque ou document affiché."""
        if self.stack.currentWidget() is self.viewer_page and self.viewer_page.current_path():
            return [str(self.viewer_page.current_path())]
        if self.stack.currentWidget() is self.editor_page and self.editor_page.path:
            return [str(self.editor_page.path)]
        return [d.path for d in self.library_page.selected_docs()]

    # --- Ouverture / outils ---
    def open_in_viewer(self, path: str) -> None:
        if self.viewer_page.open(path):
            self._select_nav("viewer")

    # --- Éditeur intégré ---
    def edit_in_editor(self, path) -> bool:
        if self.editor_page.load(path):
            self._select_nav("editor")
            return True
        return False

    def edit_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Modifier un PDF", "", "PDF (*.pdf)")
        if path:
            self.edit_in_editor(path)

    def _before_editor_write(self, path: str) -> None:
        # Le lecteur garde le fichier ouvert : on le libère pour que Windows autorise son remplacement.
        self._reopen_in_viewer = path if self.viewer_page.release(path) else None

    def _editor_saved(self, path: str) -> None:
        self._import_outputs([path])
        if self._reopen_in_viewer:
            self.viewer_page.open(path)
            self._reopen_in_viewer = None
        self.statusBar().showMessage(f"Enregistré : {path}", 6000)

    def closeEvent(self, event) -> None:
        if not self.editor_page.confirm_discard():
            event.ignore()
            return
        set_builtin_handler(None)
        self.editor_page.close_document()
        super().closeEvent(event)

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
        dialog.open_requested.connect(self.open_in_viewer)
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
