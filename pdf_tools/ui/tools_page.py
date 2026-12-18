"""Catalogue des outils, regroupés par catégorie, avec recherche et filtres."""
from __future__ import annotations

import unicodedata

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QSizePolicy, QToolButton,
    QVBoxLayout, QWidget,
)

from ..core import registry
from ..core.tool import Tool
from .icons import tool_badge
from .responsive import FlowLayout
from .theme import CATEGORY_COLORS
from ..i18n import tr

# Mots que l'on tape spontanément et qui ne figurent pas dans le nom ni la description de l'outil.
SYNONYMS = {
    "merge": "assembler joindre combiner", "split": "séparer découper couper", "remove_pages": "effacer enlever",
    "compress": "alléger réduire taille poids", "protect": "verrouiller chiffrer mot de passe cadenas",
    "unlock": "débloquer enlever mot de passe", "redact": "censurer anonymiser noircir cacher",
    "ocr": "scanner reconnaissance numérisé", "watermark": "tampon confidentiel", "crop": "rogner couper marges",
    "pdf_to_images": "photo jpeg", "images_to_pdf": "photo jpeg png scan", "sign_visual": "signature manuscrite",
    "pdf_to_word": "docx", "pdf_to_excel": "xlsx tableur", "pdf_to_powerpoint": "pptx diaporama",
    "page_numbers": "pagination numéro", "add_note": "annotation post-it", "rotate": "tourner",
}


def fold(text: str) -> str:
    """« Découper » -> « decouper » : recherche sans tenir compte des accents ni des majuscules."""
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))


class ToolCard(QToolButton):
    def __init__(self, tool: Tool) -> None:
        super().__init__()
        self.tool = tool
        # Mots du nom, de la description et de la catégorie dans la langue affichée et en français.
        words = (tool.name, tool.description, tool.category, SYNONYMS.get(tool.id, ""))
        self.keywords = fold(" ".join((tool.id, *words, *(tr(w) for w in words if w))))
        self.setObjectName("ToolCard")
        self.setAccessibleName(tr(tool.name))
        pastille = QLabel(self)
        pastille.setPixmap(tool_badge(tool.id, tool.category, 38))
        name = QLabel(tr(tool.name), self)
        name.setStyleSheet("background:transparent; font-weight:700; font-size:10.5pt")
        name.setWordWrap(True)
        description = tr(tool.description)
        desc = description if len(description) < 80 else description[:77].rsplit(" ", 1)[0] + "…"
        missing = tool.missing()
        text = QLabel(tr("Nécessite {program}", program=tr(missing)) if missing else desc, self)
        text.setStyleSheet(f"background:transparent; color:{'#B45309' if missing else '#6B7280'}; font-size:8.5pt")
        text.setWordWrap(True)
        pastille.setStyleSheet("background:transparent")
        for w in (pastille, name, text):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(name)
        texts.addWidget(text)
        texts.addStretch()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 13, 12, 10)
        layout.setSpacing(12)
        layout.addWidget(pastille, 0, Qt.AlignTop)
        layout.addLayout(texts, 1)
        self.setToolTip(description)
        self.setMinimumSize(QSize(230, 98))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)


class ToolsPage(QWidget):
    tool_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        title = QLabel(tr("Tous les outils PDF"))
        title.setObjectName("PageTitle")
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Que voulez-vous faire ? Ex. : fusionner, Word, mot de passe…"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _text: self._filter())
        self.search.returnPressed.connect(self._open_first)
        layout.addWidget(title)
        layout.addWidget(self.search)

        groups = {c: tools for c, tools in registry.by_category().items() if tools}
        chips = QWidget()
        flow = FlowLayout(chips, spacing=6)
        self.chips = QButtonGroup(self)
        for category in ("", *groups):
            chip = QPushButton(tr(category or "Tous"))
            chip.setObjectName("Chip")
            chip.setCheckable(True)
            chip.setChecked(not category)
            chip.setProperty("category", category)
            self.chips.addButton(chip)
            flow.addWidget(chip)
        self.chips.buttonClicked.connect(lambda _chip: self._filter())
        layout.addWidget(chips)

        host = QWidget()
        self.grid_layout = QVBoxLayout(host)
        self.grid_layout.setContentsMargins(0, 0, 8, 0)
        self.sections: list[tuple[QLabel, list[ToolCard], QWidget]] = []
        for category, tools in groups.items():
            header = QLabel(tr(category))
            header.setObjectName("SectionTitle")
            header.setProperty("category", category)
            header.setStyleSheet(f"color:{CATEGORY_COLORS.get(category)}; font-size:12pt")
            grid_host = QWidget()
            grid = QGridLayout(grid_host)
            grid.setContentsMargins(0, 2, 0, 8)
            grid.setSpacing(10)
            cards = []
            for t in tools:
                card = ToolCard(t)
                card.clicked.connect(lambda _=False, tid=t.id: self.tool_requested.emit(tid))
                cards.append(card)
            self.grid_layout.addWidget(header)
            self.grid_layout.addWidget(grid_host)
            self.sections.append((header, cards, grid_host))
        self.empty = QLabel()
        self.empty.setObjectName("EmptyState")
        self.empty.setTextFormat(Qt.PlainText)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setMinimumHeight(160)
        self.grid_layout.addWidget(self.empty)
        self.grid_layout.addStretch()
        self.scroll = QScrollArea()
        self.scroll.setObjectName("ToolsScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        host.setObjectName("ToolsHost")
        self.scroll.setWidget(host)
        layout.addWidget(self.scroll, 1)
        self._columns = 0
        self._filter()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        cols = max(1, (self.width() - 60) // 260)
        if cols != self._columns:
            self._columns = cols
            self._filter()

    def visible_cards(self) -> list[ToolCard]:
        return [c for _, cards, _ in self.sections for c in cards if not c.isHidden()]

    def _open_first(self) -> None:
        """Entrée dans la recherche : ouvre l'outil s'il n'en reste qu'un."""
        cards = self.visible_cards()
        if len(cards) == 1:
            self.tool_requested.emit(cards[0].tool.id)

    def _filter(self) -> None:
        words = fold(self.search.text()).split()
        category = self.chips.checkedButton().property("category")
        cols = self._columns or 3
        for header, cards, grid_host in self.sections:
            grid = grid_host.layout()
            while grid.count():
                grid.takeAt(0)
            visible = [c for c in cards if category in ("", c.tool.category) and all(w in c.keywords for w in words)]
            for c in cards:
                c.setVisible(c in visible)
            for i, c in enumerate(visible):
                grid.addWidget(c, i // cols, i % cols)
            for col in range(max(cols, grid.columnCount())):  # largeur égale, même sur une rangée incomplète
                grid.setColumnStretch(col, int(col < cols))
            header.setVisible(bool(visible))
            grid_host.setVisible(bool(visible))
        found = bool(self.visible_cards())
        self.empty.setVisible(not found)
        if not found:
            query = self.search.text().strip()
            message = (tr("Aucun outil ne correspond à « {query} » dans « {category} ».", query=query,
                          category=tr(category)) if category
                       else tr("Aucun outil ne correspond à « {query} ».", query=query))
            self.empty.setText(message + "\n" + tr("Essayez un autre mot, ou choisissez « Tous »."))
        self.scroll.verticalScrollBar().setValue(0)
