"""Catalogue des outils, regroupés par catégorie, avec recherche."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QGridLayout, QLabel, QLineEdit, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from ..core import registry
from ..core.tool import Tool
from .theme import CATEGORY_COLORS, CATEGORY_ICONS


class ToolCard(QToolButton):
    def __init__(self, tool: Tool) -> None:
        super().__init__()
        self.tool = tool
        self.setObjectName("ToolCard")
        color = CATEGORY_COLORS.get(tool.category, "#E5322D")
        icon = CATEGORY_ICONS.get(tool.category, "•")
        desc = tool.description if len(tool.description) < 95 else tool.description[:92].rsplit(" ", 1)[0] + "…"
        self.setText("")
        label = QLabel(f"<div style='font-size:15pt; color:{color}'>{icon}</div>"
                       f"<div style='font-weight:700; font-size:10.5pt'>{tool.name}</div>"
                       f"<div style='color:#6B7280; font-size:8.5pt'>{desc}</div>", self)
        label.setWordWrap(True)
        label.setAttribute(Qt.WA_TransparentForMouseEvents)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.addWidget(label)
        layout.addStretch()
        self.setToolTip(tool.description)
        self.setMinimumSize(QSize(210, 118))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)


class ToolsPage(QWidget):
    tool_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        title = QLabel("Tous les outils PDF")
        title.setObjectName("PageTitle")
        subtitle = QLabel("Tous les traitements sont effectués sur votre ordinateur : aucun document n'est "
                          "envoyé sur Internet.")
        subtitle.setObjectName("Muted")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Rechercher un outil (ex. : fusionner, Word, mot de passe, OCR…)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addWidget(self.search)

        host = QWidget()
        self.grid_layout = QVBoxLayout(host)
        self.grid_layout.setContentsMargins(0, 0, 8, 0)
        self.sections: list[tuple[QLabel, list[ToolCard], QWidget]] = []
        for category, tools in registry.by_category().items():
            if not tools:
                continue
            header = QLabel(f"{CATEGORY_ICONS.get(category, '')}  {category}  ({len(tools)})")
            header.setObjectName("SectionTitle")
            header.setStyleSheet(f"color:{CATEGORY_COLORS.get(category)}; font-size:12pt; margin-top:14px")
            grid_host = QWidget()
            grid = QGridLayout(grid_host)
            grid.setContentsMargins(0, 4, 0, 4)
            grid.setSpacing(10)
            cards = []
            for t in tools:
                card = ToolCard(t)
                card.clicked.connect(lambda _=False, tid=t.id: self.tool_requested.emit(tid))
                cards.append(card)
            self.grid_layout.addWidget(header)
            self.grid_layout.addWidget(grid_host)
            self.sections.append((header, cards, grid_host))
        self.grid_layout.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidget(host)
        layout.addWidget(scroll, 1)
        self._columns = 0
        self._filter("")

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        cols = max(1, (self.width() - 60) // 240)
        if cols != self._columns:
            self._columns = cols
            self._filter(self.search.text())

    def _filter(self, text: str) -> None:
        q = text.strip().lower()
        cols = self._columns or 4
        for header, cards, grid_host in self.sections:
            grid = grid_host.layout()
            while grid.count():
                grid.takeAt(0)
            visible = [c for c in cards if not q or q in f"{c.tool.name} {c.tool.description} {c.tool.id}".lower()]
            for c in cards:
                c.setVisible(c in visible)
            for i, c in enumerate(visible):
                grid.addWidget(c, i // cols, i % cols)
            for col in range(cols):
                grid.setColumnStretch(col, 1)
            header.setVisible(bool(visible))
            grid_host.setVisible(bool(visible))
