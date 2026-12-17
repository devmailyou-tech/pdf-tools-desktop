"""Écriture de texte sur une page par les outils (texte, numéros, signature, filigrane…).

Les polices de base du PDF ne connaissent que le latin occidental : « € », « œ », « ’ », le cyrillique ou
l'arabe y deviennent des points. `TextPen` les garde tant qu'elles suffisent (aucune police à incorporer),
et passe sinon à une police du système réduite aux signes utiles, ou à la mise en forme de MuPDF.
"""
from __future__ import annotations

import secrets
import unicodedata
from html import escape

import pymupdf

from .fonts import FONT_FAMILIES, can_write, font_file, subset_font

LINE_HEIGHT = 1.2
ASCENT = 0.8
# Police de base -> (famille, gras)
_FAMILIES = {"helv": ("Sans serif", False), "hebo": ("Sans serif", True), "tiro": ("Serif", False),
             "tibo": ("Serif", True), "cour": ("Machine à écrire", False), "cobo": ("Machine à écrire", True)}


def is_rtl(text: str) -> bool:
    """Vrai si la première lettre s'écrit de droite à gauche (arabe, hébreu…)."""
    kinds = (unicodedata.bidirectional(c) for c in text)
    return next((k in ("R", "AL") for k in kinds if k in ("L", "R", "AL")), False)


def _lines(text: str) -> list[str]:
    return text.replace("\t", "    ").splitlines() or [""]


class TextPen:
    """Écrit dans un même style sur une ou plusieurs pages d'un document.

    `sample` contient tous les caractères qui seront écrits : la police n'est incorporée qu'une fois.
    """

    def __init__(self, sample: str, fontsize: float, fontname: str = "helv", color=(0, 0, 0),
                 opacity: float = 1.0) -> None:
        self.fontsize, self.fontname, self.color, self.opacity = fontsize, fontname, color, opacity
        self.family, self.bold = _FAMILIES[fontname]
        self._buffer: bytes | None = None
        sample = "".join(sorted(set("".join(_lines(sample)))))
        path = font_file(self.family, self.bold)
        if all(ord(c) < 256 for c in sample):
            self.mode = "base"
            self._font = None
        elif can_write(path, sample):
            self.mode = "font"
            self._buffer = subset_font(path, sample)
            self._font = pymupdf.Font(fontbuffer=self._buffer)
            self.fontname = f"T{secrets.token_hex(4)}"  # nom unique : une autre police réduite peut déjà exister
        else:
            self.mode = "html"

    # ---------------------------------------------------------------- mesure
    def _width(self, line: str) -> float:
        if self._font:
            return self._font.text_length(line, self.fontsize)
        return pymupdf.get_text_length(line, fontname=self.fontname, fontsize=self.fontsize)

    def _html(self, text: str) -> tuple[str, str]:
        r, g, b = (round(255 * c) for c in self.color)
        body = "<br>".join(escape(line).replace("  ", " &nbsp;") for line in _lines(text))
        css = (f"* {{ margin: 0; padding: 0; line-height: {LINE_HEIGHT}; font-family: {FONT_FAMILIES[self.family]}; "
               f"font-size: {self.fontsize}px; font-weight: {'bold' if self.bold else 'normal'}; "
               f"color: rgb({r},{g},{b}); }}")
        return f'<p dir="{"rtl" if is_rtl(text) else "ltr"}">{body}</p>', css

    def _html_bounds(self, text: str) -> pymupdf.Rect:
        """Emplacement réel du texte mis en forme par MuPDF dans une très grande boîte."""
        html, css = self._html(text)
        with pymupdf.open() as scratch:
            page = scratch.new_page(width=6000, height=6000)
            page.insert_htmlbox(page.rect, html, css=css, scale_low=1)
            box = pymupdf.Rect()
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", ()):
                    box |= pymupdf.Rect(line["bbox"])
        return box

    def size(self, text: str) -> tuple[float, float]:
        lines = _lines(text)
        height = self.fontsize * LINE_HEIGHT * len(lines)
        if self.mode == "html":
            return self._html_bounds(text).width, height
        return max(map(self._width, lines)), height

    # ---------------------------------------------------------------- écriture
    def write(self, page: pymupdf.Page, top_left: pymupdf.Point, text: str) -> None:
        """Écrit `text` dont la boîte commence à `top_left` (repère visuel de la page)."""
        if self.mode == "html":
            html, css = self._html(text)
            bounds = self._html_bounds(text)
            box = pymupdf.Rect(0, 0, 6000, 6000) + (top_left.x - bounds.x0, top_left.y - bounds.y0) * 2
            box = box * page.derotation_matrix
            box.normalize()
            page.insert_htmlbox(box, html, css=css, scale_low=1, rotate=page.rotation, opacity=self.opacity,
                                overlay=True)
            return
        if self._buffer:
            page.insert_font(fontname=self.fontname, fontbuffer=self._buffer)
        for i, line in enumerate(_lines(text)):
            baseline = pymupdf.Point(top_left.x, top_left.y + self.fontsize * (ASCENT + LINE_HEIGHT * i))
            page.insert_text(baseline * page.derotation_matrix, line, fontsize=self.fontsize, fontname=self.fontname,
                             color=self.color, fill_opacity=self.opacity, stroke_opacity=self.opacity,
                             rotate=page.rotation, overlay=True)
