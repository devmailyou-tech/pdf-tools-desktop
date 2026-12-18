"""Bibliothèque : catalogue des documents (CRUD), recherche, filtres, tags, catégories."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QEvent, QModelIndex, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView, QBoxLayout, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QInputDialog,
    QLabel, QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSplitter,
    QTableView, QVBoxLayout, QWidget, QCheckBox,
)

from . import dialogs
from .external_editor import BUILTIN, editor_label, editor_mode, open_in_editor
from .icons import icon
from .responsive import ElidedLabel, group, set_compact
from ..core import ToolError, registry
from ..data.repository import Document
from ..services.library import Library
from ..i18n import number, tr

COLUMNS = [("", "fav"), ("Nom", "name"), ("Pages", "pages"), ("Taille", "size"), ("Catégorie", "category"),
           ("Tags", "tags"), ("Ouvert le", "opened"), ("Dossier", "folder")]
MODES = {"library": ("Bibliothèque", {}), "recent": ("Fichiers récents", {"recent_only": True}),
         "favorites": ("Favoris", {"favorites_only": True})}


# Colonnes masquées quand le tableau est plus étroit que la largeur indiquée (points logiques).
COLUMN_MIN_WIDTH = {7: 860, 6: 720, 5: 600, 4: 500, 3: 400, 2: 340}
COMPACT_WIDTH, NARROW_WIDTH = 900, 820   # boutons réduits aux icônes ; panneau de détails replié


def human_size(n: int) -> str:
    for unit in ("o", "Ko", "Mo", "Go"):
        if n < 1024 or unit == "Go":
            return tr("{size} " + unit, size=number(n, 0 if unit == "o" else 1))
        n /= 1024
    return str(n)


class DocumentModel(QAbstractTableModel):
    def __init__(self) -> None:
        super().__init__()
        self.docs: list[Document] = []

    def set_documents(self, docs: list[Document]) -> None:
        self.beginResetModel()
        self.docs = docs
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.docs)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return tr(COLUMNS[section][0]) if COLUMNS[section][0] else ""
        return None

    def data(self, index, role=Qt.DisplayRole):
        d = self.docs[index.row()]
        key = COLUMNS[index.column()][1]
        missing = not Path(d.path).exists()
        if role == Qt.DisplayRole:
            return {
                "fav": "★" if d.is_favorite else "",
                "name": ("🔒 " if d.is_encrypted else "") + d.name + ("  (introuvable)" if missing else ""),
                "pages": d.page_count,
                "size": human_size(d.size),
                "category": d.category or "",
                "tags": ", ".join(d.tags),
                "opened": (d.last_opened_at or "")[:16],
                "folder": str(Path(d.path).parent),
            }[key]
        if role == Qt.ForegroundRole:
            if key == "fav":
                from PySide6.QtGui import QColor
                return QColor("#F59E0B")
            if missing:
                from PySide6.QtGui import QColor
                return QColor("#B91C1C")
        if role == Qt.ToolTipRole:
            return d.path
        if role == Qt.TextAlignmentRole and key in ("pages", "size", "fav"):
            return int(Qt.AlignCenter)
        return None

    def doc(self, row: int) -> Document:
        return self.docs[row]


class DetailsPanel(QWidget):
    """Lecture et mise à jour des informations d'un document (Read/Update du CRUD)."""
    changed = Signal()

    def __init__(self, library: Library) -> None:
        super().__init__()
        self.library = library
        self.doc: Document | None = None
        self.setObjectName("Panel")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setMinimumWidth(260)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        scroll = QScrollArea()  # fenêtre peu haute : le panneau défile au lieu d'être écrasé
        scroll.setObjectName("DetailsScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        scroll.setWidget(body)
        outer.addWidget(scroll)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(12, 8, 12, 12)
        layout.setSpacing(10)
        self.title = QLabel(tr("Aucun document sélectionné"))
        self.title.setTextFormat(Qt.PlainText)
        self.title.setObjectName("SectionTitle")
        self.title.setWordWrap(True)
        self.info = QLabel()
        self.info.setObjectName("Muted")
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.WrapAllRows)
        form.setVerticalSpacing(6)
        self.favorite = QCheckBox(tr("Favori"))
        self.category = QComboBox()
        self.tags = QLineEdit()
        self.tags.setPlaceholderText(tr("séparés par des virgules"))
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText(tr("Notes personnelles…"))
        self.notes.setMinimumHeight(70)
        self.notes.setMaximumHeight(180)
        form.addRow(self.favorite)
        form.addRow(tr("Catégorie"), self.category)
        form.addRow(tr("Tags"), self.tags)
        form.addRow(tr("Notes"), self.notes)
        self.save_btn = QPushButton(tr("Enregistrer"))
        self.save_btn.setObjectName("Primary")
        self.save_btn.clicked.connect(self.save)
        layout.addWidget(self.title)
        layout.addWidget(self.info)
        layout.addLayout(form)
        layout.addStretch()
        footer = QHBoxLayout()  # hors de la zone défilante : toujours visible
        footer.setContentsMargins(12, 4, 12, 8)
        footer.addWidget(self.save_btn)
        outer.addLayout(footer)
        self.set_document(None)

    def reload_categories(self) -> None:
        current = self.category.currentData()
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItem(tr("— Aucune —"), None)
        for c in self.library.repo.categories():
            self.category.addItem(c["name"], c["id"])
        self.category.addItem(tr("＋ Nouvelle catégorie…"), "new")
        idx = self.category.findData(current)
        self.category.setCurrentIndex(max(0, idx))
        self.category.blockSignals(False)

    def set_document(self, doc: Document | None) -> None:
        self.doc = doc
        enabled = doc is not None
        for w in (self.favorite, self.category, self.tags, self.notes, self.save_btn):
            w.setEnabled(enabled)
        self.reload_categories()
        if not doc:
            self.title.setText(tr("Aucun document sélectionné"))
            self.info.setText(tr("Sélectionnez un document pour voir et modifier ses informations."))
            self.tags.clear()
            self.notes.clear()
            self.favorite.setChecked(False)
            return
        from html import escape as e
        self.title.setText(doc.name)
        exists = Path(doc.path).exists()
        # Un chemin n'a pas d'espaces : on autorise la coupure après chaque séparateur.
        breakable = e(doc.path).replace("\\", "\\&#8203;").replace("/", "/&#8203;")
        # Titre/auteur proviennent du PDF (contenu non fiable) : échappement obligatoire.
        self.info.setText(
            tr("{pages} page(s) · {size}", pages=doc.page_count, size=human_size(doc.size))
            + (" · " + tr("protégé") if doc.is_encrypted else "") + "<br>"
            + tr("Titre : {title}", title=e(doc.title) or "—") + "<br>"
            + tr("Auteur : {author}", author=e(doc.author) or "—") + "<br>"
            + tr("Ajouté : {date}", date=doc.created_at[:16]) + "<br>"
            + tr("Modifié : {date}", date=doc.updated_at[:16]) + "<br>"
            + f"<span style='color:{'#6B7280' if exists else '#B91C1C'}'>{breakable}</span>")
        self.favorite.setChecked(doc.is_favorite)
        self.category.setCurrentIndex(max(0, self.category.findData(doc.category_id)))
        self.tags.setText(", ".join(doc.tags))
        self.notes.setPlainText(doc.notes)

    def save(self) -> None:
        if not self.doc:
            return
        cat = self.category.currentData()
        if cat == "new":
            name, ok = QInputDialog.getText(self, tr("Nouvelle catégorie"), tr("Nom :"))
            if not ok or not name.strip():
                return
            cat = self.library.repo.add_category(name)
        self.library.update_details(self.doc.id, notes=self.notes.toPlainText(), category_id=cat,
                                    tags=[t for t in self.tags.text().split(",")], favorite=self.favorite.isChecked())
        self.set_document(self.library.repo.get(self.doc.id))
        self.changed.emit()


class LibraryPage(QWidget):
    open_requested = Signal(str)
    tool_requested = Signal(str, list)   # tool_id, chemins
    import_requested = Signal()
    import_folder_requested = Signal()
    create_requested = Signal()
    edit_requested = Signal(str)        # ouvrir dans l'éditeur intégré
    status = Signal(str)

    def __init__(self, library: Library) -> None:
        super().__init__()
        self.library = library
        self.mode = "library"

        self.title = ElidedLabel()
        self.title.setObjectName("PageTitle")
        self.count = QLabel()
        self.count.setObjectName("Muted")

        self.compact_buttons, self.action_buttons = [], []

        def button(text: str, icon_name: str, slot, tip: str = "", primary: bool = False) -> QPushButton:
            b = QPushButton(text)
            b.setIcon(icon(icon_name, "#FFFFFF" if primary else "#4B5263", 16))
            b.setToolTip(tip)
            if primary:
                b.setObjectName("Primary")
            else:
                self.compact_buttons.append(b)
            b.clicked.connect(slot)
            return b

        imports = group(
            button(tr("Importer des PDF"), "add", self.import_requested.emit, tr("Importer des PDF (Ctrl+I)"),
                   primary=True),
            button(tr("Dossier"), "folder", self.import_folder_requested.emit, tr("Importer tous les PDF d'un dossier")),
            button(tr("Nouveau"), "new", self.create_requested.emit, tr("Créer un PDF vierge (Ctrl+N)")), spacing=6)
        self.action_buttons = [
            button(tr("Ouvrir"), "viewer", self.open_selected, tr("Ouvrir dans le lecteur")),
            button(tr("Modifier"), "editor", self.edit_builtin, tr("Modifier le texte et les images dans l'éditeur")),
            button(tr("Renommer"), "rename", self.rename_selected, tr("Renommer (F2)")),
            button(tr("Copier"), "copy", self.copy_selected, tr("Copier vers un dossier")),
            button(tr("Supprimer"), "delete", self.delete_selected, tr("Supprimer (Suppr)")),
            button(tr("Favori"), "favorite", self.toggle_favorite, tr("Ajouter aux favoris ou en retirer"))]
        self.tools_btn = QPushButton(tr("Outils"))
        self.tools_btn.setObjectName("WithMenu")
        self.tools_btn.setMenu(self._tools_menu())
        actions = QHBoxLayout()
        actions.addWidget(group(*self.action_buttons, self.tools_btn, spacing=6))
        actions.addStretch()
        actions.addWidget(self.count)

        self.filters = QBoxLayout(QBoxLayout.LeftToRight)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Rechercher par nom, titre, auteur, tag, notes ou contenu du PDF…"))
        self.search.setClearButtonEnabled(True)
        self._search_timer = QTimer(self, singleShot=True, interval=250)
        self._search_timer.timeout.connect(self.refresh)
        self.search.textChanged.connect(lambda _: self._search_timer.start())
        self.category_filter = QComboBox()
        self.tag_filter = QComboBox()
        self.sort = QComboBox()
        for label, key in (("Trier : nom", "name"), ("Trier : récemment ouverts", "recent"),
                           ("Trier : date d'ajout", "added"), ("Trier : taille", "size"),
                           ("Trier : nombre de pages", "pages")):
            self.sort.addItem(tr(label), key)
        for combo in (self.category_filter, self.tag_filter, self.sort):
            combo.currentIndexChanged.connect(lambda _: self.refresh())
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(6)
        self.details_btn = QPushButton()
        self.details_btn.setIcon(icon("details", "#4B5263", 16))
        self.details_btn.setCheckable(True)
        self.details_btn.setChecked(True)
        self.details_btn.setToolTip(tr("Afficher ou masquer les détails du document"))
        self.details_btn.setAccessibleName(tr("Détails"))
        self.details_btn.toggled.connect(lambda on: self.details.setVisible(on))
        combos = QHBoxLayout()
        for w in (self.category_filter, self.tag_filter, self.sort):
            combos.addWidget(w, 1)
        combos.addWidget(self.details_btn)
        self.filters.addWidget(self.search, 2)
        self.filters.addLayout(combos, 3)

        self.model = DocumentModel()
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setSectionResizeMode(7, QHeaderView.Stretch)
        header.setMinimumSectionSize(28)
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.verticalHeader().setDefaultSectionSize(36)
        for col, width in ((0, 30), (1, 290), (2, 55), (3, 75), (4, 100), (5, 130), (6, 120)):
            self.table.setColumnWidth(col, width)
        self.table.viewport().installEventFilter(self)
        self.table.doubleClicked.connect(lambda _: self.open_selected())
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._on_selection())

        self.empty_hint = QLabel(tr("Votre bibliothèque est vide.\n\nGlissez-déposez des PDF ici ou cliquez sur « "
                                    "Importer des PDF ».\nLes fichiers restent à leur emplacement : seul le "
                                    "catalogue est enregistré."))
        self.empty_hint.setObjectName("DropHint")
        self.empty_hint.setAlignment(Qt.AlignCenter)
        self.empty_hint.setWordWrap(True)

        self.details = DetailsPanel(library)
        self.details.changed.connect(self.refresh)

        center = QWidget()
        cl = QVBoxLayout(center)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.addWidget(self.table)
        cl.addWidget(self.empty_hint)
        splitter = QSplitter()
        splitter.addWidget(center)
        splitter.addWidget(self.details)
        splitter.setStretchFactor(0, 1)
        splitter.setSizes([900, 300])
        splitter.splitterMoved.connect(lambda *_: self._fit_columns())
        self._narrow: bool | None = None

        head = QHBoxLayout()
        head.addWidget(self.title, 1)
        head.addWidget(imports)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        layout.addLayout(head)
        layout.addLayout(actions)
        layout.addLayout(self.filters)
        layout.addWidget(splitter, 1)

        for seq, slot in ((QKeySequence.Delete, self.delete_selected), ("F2", self.rename_selected),
                          (QKeySequence.Find, self.search.setFocus)):
            act = QAction(self)
            act.setShortcut(QKeySequence(seq))
            act.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            act.triggered.connect(slot)
            self.addAction(act)
        self.set_mode("library")

    # --- Adaptation à la largeur ---
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        width = self.width()
        set_compact(self.compact_buttons, width < COMPACT_WIDTH)
        self.filters.setDirection(QBoxLayout.TopToBottom if width < NARROW_WIDTH else QBoxLayout.LeftToRight)
        if self._narrow != (width < NARROW_WIDTH):  # au passage du seuil seulement : le choix de l'utilisateur prime
            self._narrow = width < NARROW_WIDTH
            self.details_btn.setChecked(not self._narrow)
        self._fit_columns()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.table.viewport() and event.type() == QEvent.Resize:
            self._fit_columns()
        return super().eventFilter(watched, event)

    def _fit_columns(self) -> None:
        """Masque les colonnes secondaires faute de place et donne l'espace restant au nom."""
        width = self.table.viewport().width()
        for col, minimum in COLUMN_MIN_WIDTH.items():
            self.table.setColumnHidden(col, width < minimum)
        others = sum(self.table.columnWidth(c) for c in range(len(COLUMNS)) if c not in (1, 7)
                     and not self.table.isColumnHidden(c))
        folder = 0 if self.table.isColumnHidden(7) else max(150, (width - others) // 3)
        self.table.setColumnWidth(1, max(120, width - others - folder))

    # --- Données ---
    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.title.setText(tr(MODES[mode][0]))
        self.reload_filters()
        self.refresh()

    def reload_filters(self) -> None:
        for combo, items, label in (
            (self.category_filter, [(c["name"], c["id"]) for c in self.library.repo.categories()],
             tr("Toutes catégories")),
            (self.tag_filter, [(f"#{name} ({n})", name) for name, n in self.library.repo.tags()],
             tr("Tous les tags")),
        ):
            current = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(label, None)
            for text, data in items:
                combo.addItem(text, data)
            combo.setCurrentIndex(max(0, combo.findData(current)))
            combo.blockSignals(False)

    def refresh(self) -> None:
        selected = {d.id for d in self.selected_docs()}
        opts = dict(MODES[self.mode][1])
        docs = self.library.repo.list(search=self.search.text().strip(), tag=self.tag_filter.currentData(),
                                      category_id=self.category_filter.currentData(),
                                      sort=self.sort.currentData() or "name", **opts)
        self.model.set_documents(docs)
        total = self.library.repo.count()
        self.count.setText(tr("{n} document(s)", n=len(docs)) if len(docs) == total
                           else tr("{n} document(s) sur {total}", n=len(docs), total=total))
        empty = total == 0
        self.table.setVisible(not empty)
        self.empty_hint.setVisible(empty)
        for row, d in enumerate(docs):
            if d.id in selected:
                self.table.selectRow(row)
        self._on_selection()

    def selected_docs(self) -> list[Document]:
        if not self.table.selectionModel():
            return []
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        return [self.model.doc(r) for r in rows if r < len(self.model.docs)]

    def _on_selection(self) -> None:
        docs = self.selected_docs()
        for b in self.action_buttons:
            b.setEnabled(bool(docs))
        self.tools_btn.setEnabled(bool(docs))
        self.details.set_document(docs[0] if len(docs) == 1 else None)

    # --- Actions CRUD ---
    def open_selected(self) -> None:
        for d in self.selected_docs()[:10]:
            try:
                doc = self.library.open(d.id)
            except ToolError as exc:
                self._missing_file(d, str(exc))
                continue
            self.open_requested.emit(doc.path)
        self.refresh()

    def _missing_file(self, doc: Document, message: str) -> None:
        box = QMessageBox(QMessageBox.Warning, tr("Fichier introuvable"), message, parent=self)
        locate = box.addButton(tr("Localiser…"), QMessageBox.AcceptRole)
        remove = box.addButton(tr("Retirer du catalogue"), QMessageBox.DestructiveRole)
        box.addButton(tr("Annuler"), QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is locate:
            path, _ = QFileDialog.getOpenFileName(self, tr("Localiser {name}", name=doc.name), "", tr("PDF (*.pdf)"))
            if path:
                self.library.relocate(doc.id, path)
        elif box.clickedButton() is remove:
            self.library.delete(doc.id)
        self.refresh()

    def rename_selected(self) -> None:
        docs = self.selected_docs()
        if len(docs) != 1:
            return
        d = docs[0]
        name, ok = QInputDialog.getText(self, tr("Renommer"), tr("Nouveau nom du fichier :"), text=Path(d.name).stem)
        if ok and name.strip():
            try:
                self.library.rename(d.id, name)
                self.status.emit(tr("Renommé en « {name} ».", name=name))
            except (ToolError, OSError) as exc:
                dialogs.warning(self, tr("Renommer"), str(exc))
            self.refresh()

    def copy_selected(self) -> None:
        docs = self.selected_docs()
        if not docs:
            return
        dest = QFileDialog.getExistingDirectory(self, tr("Copier vers… (Annuler = même dossier)"))
        for d in docs:
            try:
                self.library.copy(d.id, dest or None)
            except (ToolError, OSError) as exc:
                dialogs.warning(self, tr("Copier"), f"{d.name} : {exc}")
        self.status.emit(tr("{n} document(s) copié(s).", n=len(docs)))
        self.refresh()

    def delete_selected(self) -> None:
        docs = self.selected_docs()
        if not docs:
            return
        box = QMessageBox(QMessageBox.Question, tr("Supprimer"),
                          tr("Supprimer {n} document(s) ?\n\n", n=len(docs)) + "\n".join(d.name for d in docs[:8]),
                          parent=self)
        catalog = box.addButton(tr("Retirer du catalogue"), QMessageBox.AcceptRole)
        trash = box.addButton(tr("Mettre le fichier à la corbeille"), QMessageBox.DestructiveRole)
        box.addButton(tr("Annuler"), QMessageBox.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked not in (catalog, trash):
            return
        errors = []
        for d in docs:
            try:
                self.library.delete(d.id, delete_file=clicked is trash)
            except Exception as exc:
                errors.append(f"{d.name} : {exc}")
        if errors:
            dialogs.warning(self, tr("Supprimer"), "\n".join(errors))
        self.status.emit(tr("{v} document(s) supprimé(s).", v=len(docs) - len(errors)))
        self.reload_filters()
        self.refresh()

    def toggle_favorite(self) -> None:
        docs = self.selected_docs()
        if not docs:
            return
        value = not all(d.is_favorite for d in docs)
        for d in docs:
            self.library.repo.set_favorite(d.id, value)
        self.refresh()

    # --- Menus ---
    def _tools_menu(self) -> QMenu:
        menu = QMenu(self)
        for category, tools in registry.by_category().items():
            sub = menu.addMenu(tr(category))
            for t in tools:
                if ".pdf" in t.accepts:
                    sub.addAction(tr(t.name), lambda tid=t.id: self.tool_requested.emit(
                        tid, [d.path for d in self.selected_docs()]))
        return menu

    def edit_builtin(self) -> None:
        docs = self.selected_docs()
        if not docs:
            return
        if not Path(docs[0].path).exists():
            dialogs.warning(self, tr("Éditeur"), tr("Le fichier sélectionné est introuvable sur le disque."))
            return
        self.edit_requested.emit(docs[0].path)

    def edit_selected(self) -> None:
        docs = [d for d in self.selected_docs() if Path(d.path).exists()]
        if not docs:
            dialogs.warning(self, tr("Éditeur PDF"), tr("Le fichier sélectionné est introuvable sur le disque."))
            return
        failed = open_in_editor([Path(d.path) for d in docs], self.library.repo)
        if failed:
            dialogs.warning(self, tr("Éditeur PDF"), tr("Impossible d'ouvrir dans l'éditeur :\n") + "\n".join(failed)
                            + tr("\n\nVérifiez l'éditeur choisi (menu Fichier > Choisir l'éditeur PDF…)."))

    def _context_menu(self, pos) -> None:
        if not self.selected_docs():
            return
        menu = QMenu(self)
        menu.addAction(tr("Ouvrir"), self.open_selected)
        menu.addAction(tr("Ouvrir avec l'application par défaut"), lambda: [
            QDesktopServices.openUrl(QUrl.fromLocalFile(d.path)) for d in self.selected_docs()])
        menu.addAction(tr("✎ Modifier dans l'éditeur intégré"), self.edit_builtin)
        if editor_mode(self.library.repo) != BUILTIN:
            menu.addAction(tr("Modifier avec : {editor}", editor=editor_label(self.library.repo)), self.edit_selected)
        menu.addAction(tr("Afficher dans le dossier"), lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(Path(self.selected_docs()[0].path).parent))))
        menu.addSeparator()
        menu.addAction(tr("Renommer (F2)"), self.rename_selected)
        menu.addAction(tr("Copier…"), self.copy_selected)
        menu.addAction(tr("Favori ★"), self.toggle_favorite)
        menu.addAction(tr("Actualiser les informations"), self._refresh_selected)
        menu.addSeparator()
        tools = self._tools_menu()
        tools.setTitle(tr("Outils"))
        menu.addMenu(tools)
        menu.addSeparator()
        menu.addAction(tr("Supprimer… (Suppr)"), self.delete_selected)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _refresh_selected(self) -> None:
        for d in self.selected_docs():
            try:
                self.library.refresh(d.id)
            except ToolError as exc:
                dialogs.warning(self, tr("Actualiser"), str(exc))
        self.refresh()
