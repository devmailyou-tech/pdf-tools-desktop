"""Éditeur intégré : applique au PDF les éléments posés à la souris (texte, images, rectangles).

Toutes les coordonnées sont en points PDF dans le repère *visuel* de la page (ce que voit
l'utilisateur, origine en haut à gauche) ; la conversion vers le repère PDF non pivoté est faite ici.
Ce module n'utilise pas Qt : il est testable et utilisable en ligne de commande.
"""
from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from html import escape
from pathlib import Path

import pymupdf

from .pdfio import check_image_size, hex_to_rgb, open_pdf, save_pdf
from .tool import ToolError
from .tools.edit import visual_rect_to_page

# Familles proposées dans l'éditeur -> familles CSS de MuPDF (Helvetica, Times, Courier,
# avec repli automatique sur des polices Noto pour l'arabe, le cyrillique, le grec…).
FONT_FAMILIES = {"Sans serif": "sans-serif", "Serif": "serif", "Machine à écrire": "monospace"}
LINE_HEIGHT = 1.2  # interligne, en multiple de la taille de police (identique à l'aperçu de l'éditeur)


@dataclass
class TextEdit:
    page: int
    x: float
    y: float
    text: str
    fontsize: float = 14.0
    family: str = "Sans serif"
    color: str = "#000000"
    bold: bool = False
    italic: bool = False


@dataclass
class ImageEdit:
    page: int
    rect: tuple[float, float, float, float]
    path: str


@dataclass
class RectEdit:
    page: int
    rect: tuple[float, float, float, float]
    fill: str | None = "#FFFFFF"
    stroke: str | None = None
    width: float = 1.5


Edit = TextEdit | ImageEdit | RectEdit


def _text_css(e: TextEdit) -> str:
    family = FONT_FAMILIES.get(e.family, "sans-serif")
    return (f"* {{ margin: 0; padding: 0; font-family: {family}; font-size: {e.fontsize}px; "
            f"line-height: {LINE_HEIGHT}; color: {e.color}; "
            f"font-weight: {'bold' if e.bold else 'normal'}; font-style: {'italic' if e.italic else 'normal'}; }}")


def _apply_text(page: pymupdf.Page, e: TextEdit) -> None:
    if not e.text.strip():
        return
    visual = page.rect
    # Boîte jusqu'au bord de la page : pas de retour à la ligne imposé, et jamais de réduction (scale_low=1).
    box = pymupdf.Rect(e.x, e.y, max(visual.width, e.x + 1), max(visual.height, e.y + 1))
    html = "<br>".join(escape(line).replace("  ", " &nbsp;") for line in e.text.splitlines())
    page.insert_htmlbox(visual_rect_to_page(page, box), html, css=_text_css(e), scale_low=1,
                        rotate=page.rotation, overlay=True)


def _apply_image(page: pymupdf.Page, e: ImageEdit) -> None:
    path = Path(e.path)
    if not path.exists():
        raise ToolError(f"Image introuvable : {path.name}")
    check_image_size(path)
    rect = visual_rect_to_page(page, pymupdf.Rect(e.rect))
    if rect.is_empty:
        return
    page.insert_image(rect, filename=str(path), keep_proportion=False, overlay=True,
                      rotate=-page.rotation % 360 if page.rotation else 0)


def _apply_rect(page: pymupdf.Page, e: RectEdit) -> None:
    rect = visual_rect_to_page(page, pymupdf.Rect(e.rect))
    if rect.is_empty:
        return
    page.draw_rect(rect, color=hex_to_rgb(e.stroke) if e.stroke else None,
                   fill=hex_to_rgb(e.fill) if e.fill else None,
                   width=e.width if e.stroke else 0, overlay=True)


_APPLY = {TextEdit: _apply_text, ImageEdit: _apply_image, RectEdit: _apply_rect}


def apply_edits(src: Path | str, dst: Path | str, edits: list[Edit], password: str | None = None) -> Path:
    """Écrit dans `dst` une copie de `src` avec les éléments ajoutés. `dst` peut être `src` lui-même :
    l'écriture passe par un fichier temporaire, remplacé seulement si tout a réussi."""
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open_pdf(src, password) as doc:
        for e in edits:
            if not 0 <= e.page < doc.page_count:
                raise ToolError(f"Page {e.page + 1} inexistante dans {src.name}.")
            _APPLY[type(e)](doc[e.page], e)
        fd, tmp = tempfile.mkstemp(suffix=".pdf", dir=dst.parent)
        os.close(fd)
        try:
            save_pdf(doc, Path(tmp))
        except Exception:
            Path(tmp).unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, dst)
    except OSError as exc:
        Path(tmp).unlink(missing_ok=True)
        raise ToolError(f"Impossible d'écrire {dst.name} : le fichier est peut-être ouvert dans un autre "
                        f"programme ({exc.strerror or exc}).") from None
    return dst
