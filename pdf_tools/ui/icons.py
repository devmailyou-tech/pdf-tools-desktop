"""Icônes monochromes homogènes, dessinées à partir de la police d'icônes du système.

Windows 10/11 fournit « Segoe Fluent Icons » / « Segoe MDL2 Assets » ; ailleurs, on dessine un symbole
texte de repli. Aucune image n'est embarquée et les icônes prennent la couleur voulue (thème).
"""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPixmap

from .theme import ACCENT, INK

ICON_FONTS = ("Segoe Fluent Icons", "Segoe MDL2 Assets")
GLYPHS = {
    "library": ("\ue8f1", "▦"), "recent": ("\ue823", "◷"), "favorite": ("\ue734", "☆"),
    "viewer": ("\ue8a5", "▤"), "editor": ("\ue70f", "✎"), "tools": ("\ue90f", "⚙"), "history": ("\ue81c", "↺"),
    "select": ("\ue8ac", "I"), "text": ("\ue8d2", "T"), "image": ("\ueb9f", "▣"), "rect": ("\ue739", "▭"),
    "undo": ("\ue7a7", "↶"), "redo": ("\ue7a6", "↷"), "delete": ("\ue74d", "✕"), "open": ("\ue8e5", "↗"), "save": ("\ue74e", "⤓"),
    "save_as": ("\ue792", "⤓"), "add": ("\ue710", "+"), "bold": ("\ue8dd", "B"), "italic": ("\ue8db", "I"),
    "prev": ("\ue76b", "‹"), "next": ("\ue76c", "›"), "zoom_in": ("\ue8a3", "+"), "zoom_out": ("\ue71f", "−"),
    "rotate": ("\ue7ad", "⟳"), "copy": ("\ue8c8", "⧉"), "search": ("\ue721", "⌕"), "up": ("\ue70e", "˄"),
    "down": ("\ue70d", "˅"),
    "folder": ("\ue8f4", "▤"), "new": ("\ue7c3", "▢"), "rename": ("\ue8ac", "I"), "details": ("\ue946", "i"),
    "organize": ("\ue81e", "▤"), "convert": ("\ue8ab", "⇄"), "optimize": ("\ue945", "⚡"),
    "secure": ("\ue72e", "🔒"),
}
CATEGORY_ICON_NAMES = {"Organiser": "organize", "Modifier": "editor", "Convertir": "convert",
                       "Optimiser": "optimize", "Sécuriser": "secure", "OCR et extraction": "search"}


@lru_cache(maxsize=1)
def _icon_font() -> str | None:
    families = set(QFontDatabase.families())
    return next((f for f in ICON_FONTS if f in families), None)


def _draw(name: str, color: str, size: int) -> QPixmap:
    scale = 2  # dessiné en double résolution : net sur les écrans à haute densité
    pix = QPixmap(size * scale, size * scale)
    pix.setDevicePixelRatio(scale)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    area = QRectF(0, 0, size, size)
    if name == "mask":  # zone masquée : carré plein
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawRoundedRect(area.adjusted(size * .2, size * .2, -size * .2, -size * .2), 2, 2)
    else:
        glyph, fallback = GLYPHS[name]
        family = _icon_font()
        font = QFont(family) if family else QFont()
        font.setPixelSize(round(size * (0.8 if family else 0.9)))
        p.setFont(font)
        p.setPen(QColor(color))
        p.drawText(area, Qt.AlignCenter, glyph if family else fallback)
    p.end()
    return pix


def icon(name: str, color: str = INK, size: int = 18, *, selected: str | None = None,
         checked: str | None = None) -> QIcon:
    """Icône `name` ; `selected` : couleur à l'état sélectionné (listes), `checked` : à l'état coché."""
    ic = QIcon()
    ic.addPixmap(_draw(name, color, size), QIcon.Normal, QIcon.Off)
    ic.addPixmap(_draw(name, "#B4B8C2", size), QIcon.Disabled, QIcon.Off)
    if selected:
        ic.addPixmap(_draw(name, selected, size), QIcon.Selected, QIcon.Off)
    if checked:
        ic.addPixmap(_draw(name, checked, size), QIcon.Normal, QIcon.On)
    return ic


def badge(name: str, color: str, size: int = 34) -> QPixmap:
    """Pastille arrondie teintée avec l'icône au centre (cartes d'outils, catégories)."""
    scale = 2
    pix = QPixmap(size * scale, size * scale)
    pix.setDevicePixelRatio(scale)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    tint = QColor(color)
    tint.setAlpha(28)
    p.setPen(Qt.NoPen)
    p.setBrush(tint)
    p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.28, size * 0.28)
    inner = round(size * 0.58)
    offset = (size - inner) / 2
    p.drawPixmap(QRectF(offset, offset, inner, inner), _draw(name, color, inner), QRectF(0, 0, inner * 2, inner * 2))
    p.end()
    return pix


def tool_icon(name: str) -> QIcon:
    """Icône de barre d'outils : encre, accent quand le bouton est actif."""
    return icon(name, INK, 18, checked=ACCENT)


def page_icon(pixmap: QPixmap) -> QIcon:
    """Miniature de page sans la teinte bleue que Qt applique aux icônes sélectionnées."""
    ic = QIcon()
    ic.addPixmap(pixmap, QIcon.Normal)
    ic.addPixmap(pixmap, QIcon.Selected)
    return ic
