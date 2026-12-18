"""Éditeur intégré : applique au PDF les éléments posés à la souris (texte, images, rectangles)
et modifie le texte déjà présent dans les pages.

Toutes les coordonnées sont en points PDF dans le repère *visuel* de la page (ce que voit
l'utilisateur, origine en haut à gauche) ; la conversion vers le repère PDF non pivoté est faite ici.
Ce module n'utilise pas Qt : il est testable et utilisable en ligne de commande.
"""
from __future__ import annotations

import os
import secrets
import tempfile
from dataclasses import dataclass
from html import escape
from pathlib import Path

import pymupdf

from .fonts import FONT_FAMILIES, can_write, font_file, match_font, subset_font
from .images import load_image
from .pdfio import hex_to_rgb, open_pdf, save_pdf
from .tool import ToolError
from .tools.edit import visual_rect_to_page
from ..i18n import tr

LINE_HEIGHT = 1.2  # interligne, en multiple de la taille de police (identique à l'aperçu de l'éditeur)
ASCENT = 0.9       # position de la ligne de base sous le haut du texte, quand elle n'est pas imposée

Rect = tuple[float, float, float, float]


@dataclass(frozen=True)
class TextRun:
    """Portion de texte d'un même style."""
    text: str
    fontsize: float = 14.0
    family: str = "Sans serif"
    color: str = "#000000"
    bold: bool = False
    italic: bool = False


@dataclass(frozen=True)
class TextLine:
    """Ligne de texte déjà présente dans une page, modifiable dans l'éditeur."""
    rect: Rect
    baseline: float
    runs: tuple[TextRun, ...]
    strips: tuple[Rect, ...]  # fines bandes traversant les lettres : zones à effacer pour retirer la ligne
    incomplete: bool = False  # des signes illisibles (ligature sans équivalent texte) sont remplacés par « ? »

    @property
    def text(self) -> str:
        return "".join(r.text for r in self.runs)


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
    runs: tuple[TextRun, ...] | None = None        # styles mélangés : remplace `text` et les champs de style
    baselines: tuple[float, ...] | None = None     # ligne de base exacte de chaque ligne (sinon déduite de `y`)

    def styled_lines(self) -> list[list[TextRun]]:
        # `runs` et `text` peuvent venir d'un collage : les tabulations n'ont pas de dessin dans une police.
        runs = self.runs or (TextRun(self.text, self.fontsize, self.family, self.color, self.bold, self.italic),)
        lines: list[list[TextRun]] = [[]]
        for run in runs:
            for i, part in enumerate(run.text.replace("\t", "    ").replace("\r", "").split("\n")):
                if i:
                    lines.append([])
                if part:
                    lines[-1].append(TextRun(part, run.fontsize, run.family, run.color, run.bold, run.italic))
        return lines


@dataclass
class ImageEdit:
    page: int
    rect: Rect
    path: str


@dataclass
class RectEdit:
    page: int
    rect: Rect
    fill: str | None = "#FFFFFF"
    stroke: str | None = None
    width: float = 1.5


@dataclass
class RemoveText:
    """Retire réellement du PDF des lignes existantes (le fond et les images sont conservés)."""
    page: int
    lines: tuple[TextLine, ...]


Edit = TextEdit | ImageEdit | RectEdit | RemoveText


# --------------------------------------------------------------------------------------------------
# Texte existant
# --------------------------------------------------------------------------------------------------
def _has_redactions(page: pymupdf.Page) -> bool:
    return next(page.annots(types=[pymupdf.PDF_ANNOT_REDACT]), None) is not None


def text_lines(page: pymupdf.Page) -> list[TextLine]:
    """Lignes de texte modifiables de la page. Sont ignorés : le texte invisible (couche OCR d'un scan),
    vertical ou incliné, en grande partie illisible (police sans table de caractères) et celui des annotations."""
    if _has_redactions(page):
        return []  # retirer du texte appliquerait aussi ces caviardages en attente
    textpage = page.get_displaylist(annots=False).get_textpage(pymupdf.TEXT_PRESERVE_WHITESPACE)
    if not hasattr(textpage, "extractDICT"):
        textpage = pymupdf.TextPage(textpage)
    result = []
    for block in textpage.extractDICT()["blocks"]:
        for line in block.get("lines", ()):
            spans = [s for s in line["spans"] if s["text"]]
            text = "".join(s["text"] for s in spans)
            if (not text.strip() or text.count("\ufffd") * 4 > len(text) or line["dir"][0] < 0.999
                    or any(s.get("alpha", 255) == 0 for s in spans)):
                continue
            runs, strips = [], []
            for s in spans:
                family, bold, italic = match_font(s["font"], s["flags"])
                size = round(s["size"], 2)
                runs.append(TextRun(s["text"].replace("\xa0", " ").replace("\ufffd", "?"), size, family, f"#{s['color']:06x}", bold, italic))
                x0, _, x1, _ = s["bbox"]
                y = s["origin"][1]
                inset = min(0.5, (x1 - x0) / 4)
                strips.append((x0 + inset, y - 0.3 * size, x1 - inset, y - 0.2 * size))
            runs[-1] = TextRun(runs[-1].text.rstrip() or runs[-1].text, *_style(runs[-1]))
            main = max(spans, key=lambda s: len(s["text"]))
            result.append(TextLine(tuple(line["bbox"]), main["origin"][1], tuple(runs), tuple(strips),
                                   "\ufffd" in text))
    return result


def _style(run: TextRun) -> tuple:
    return run.fontsize, run.family, run.color, run.bold, run.italic


def _apply_remove(page: pymupdf.Page, e: RemoveText) -> None:
    if not e.lines:
        return
    if _has_redactions(page):
        raise ToolError(tr("La page {v} contient des caviardages non appliqués : son texte ne peut pas être modifié.",
                           v=page.number + 1))
    links = page.get_links()
    for line in e.lines:
        for strip in line.strips:
            page.add_redact_annot(visual_rect_to_page(page, pymupdf.Rect(strip)), fill=False, cross_out=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                          text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    # MuPDF supprime au passage les liens cliquables touchés : on les remet.
    kept = {tuple(link["from"]) for link in page.get_links()}
    for link in links:
        if tuple(link["from"]) not in kept:
            page.insert_link({k: v for k, v in link.items() if k not in ("xref", "id")})


def page_without_lines(doc: pymupdf.Document, index: int, lines: tuple[TextLine, ...]) -> pymupdf.Document:
    """Copie d'une seule page, sans ces lignes : sert de fond à l'aperçu (à fermer par l'appelant)."""
    copy = pymupdf.open()
    copy.insert_pdf(doc, from_page=index, to_page=index)
    _apply_remove(copy[0], RemoveText(0, lines))
    return copy


# --------------------------------------------------------------------------------------------------
# Écriture
# --------------------------------------------------------------------------------------------------
class _FontPool:
    """Polices incorporées pendant un enregistrement, réduites aux caractères employés dans tout le document."""

    def __init__(self, edits: list[Edit]) -> None:
        self.chars: dict[Path, set[str]] = {}
        for e in edits:
            for run in (r for line in e.styled_lines() for r in line) if isinstance(e, TextEdit) else ():
                path = font_file(run.family, run.bold, run.italic)
                if path:
                    self.chars.setdefault(path, set()).update(run.text)
        # Nom unique : celui d'un enregistrement précédent désignerait une police déjà réduite.
        self.token = secrets.token_hex(3)
        self.ready: dict[Path, tuple[str, bytes, pymupdf.Font]] = {}

    def get(self, path: Path) -> tuple[str, bytes, pymupdf.Font]:
        if path not in self.ready:
            data = subset_font(path, "".join(sorted(self.chars[path])))
            self.ready[path] = (f"E{self.token}{len(self.ready)}", data, pymupdf.Font(fontbuffer=data))
        return self.ready[path]


def _apply_text(page: pymupdf.Page, e: TextEdit, pool: _FontPool) -> None:
    lines = e.styled_lines()
    if not any(run.text.strip() for line in lines for run in line):
        return
    baselines = list(e.baselines or ())
    size = e.fontsize
    for i, line in enumerate(lines):
        size = max((r.fontsize for r in line), default=size)
        if i >= len(baselines):
            baselines.append(baselines[-1] + size * LINE_HEIGHT if baselines else e.y + size * ASCENT)
    if not all(can_write(font_file(r.family, r.bold, r.italic), r.text) for line in lines for r in line):
        _apply_html_text(page, e.x, baselines[0], lines)
        return
    for line, baseline in zip(lines, baselines):
        x = e.x
        for run in line:
            name, data, font = pool.get(font_file(run.family, run.bold, run.italic))
            page.insert_font(fontname=name, fontbuffer=data)
            page.insert_text(pymupdf.Point(x, baseline) * page.derotation_matrix, run.text, fontname=name,
                             fontsize=run.fontsize, color=hex_to_rgb(run.color), rotate=page.rotation, overlay=True)
            x += font.text_length(run.text, run.fontsize)


def _apply_html_text(page: pymupdf.Page, x: float, baseline: float, lines: list[list[TextRun]]) -> None:
    """Écritures complexes (arabe…) ou police absente : mise en forme et polices de repli de MuPDF."""
    def span(r: TextRun) -> str:
        return (f"<span style=\"font-family:{FONT_FAMILIES.get(r.family, 'sans-serif')}; font-size:{r.fontsize}px; "
                f"color:{r.color}; font-weight:{'bold' if r.bold else 'normal'}; "
                f"font-style:{'italic' if r.italic else 'normal'}\">{escape(r.text).replace('  ', ' &nbsp;')}</span>")

    html = "<br>".join("".join(map(span, line)) for line in lines)
    css = f"* {{ margin: 0; padding: 0; line-height: {LINE_HEIGHT}; }}"
    # Boîte plus grande que la page : pas de retour à la ligne imposé ni de texte refusé faute de place.
    width, height = page.rect.width + 5000, page.rect.height + 5000
    # MuPDF choisit lui-même la ligne de base : on la mesure sur une page d'essai pour compenser l'écart.
    with pymupdf.open() as scratch:
        trial = scratch.new_page(width=width, height=height)
        trial.insert_htmlbox(trial.rect, html, css=css, scale_low=1)
        origins = [s["origin"] for b in trial.get_text("dict")["blocks"] for ln in b.get("lines", ())
                   for s in ln["spans"]]
    dy = min((o[1] for o in origins), default=0)
    dx = min((o[0] for o in origins), default=0)
    box = pymupdf.Rect(x - dx, baseline - dy, x - dx + width, baseline - dy + height)
    page.insert_htmlbox(visual_rect_to_page(page, box), html, css=css, scale_low=1, rotate=page.rotation, overlay=True)


def _apply_image(page: pymupdf.Page, e: ImageEdit) -> None:
    path = Path(e.path)
    if not path.exists():
        raise ToolError(tr("Image introuvable : {name}", name=path.name))
    rect = visual_rect_to_page(page, pymupdf.Rect(e.rect))
    if rect.is_empty:
        return
    page.insert_image(rect, stream=load_image(path).data, keep_proportion=False, overlay=True,
                      rotate=-page.rotation % 360 if page.rotation else 0)


def _apply_rect(page: pymupdf.Page, e: RectEdit) -> None:
    rect = visual_rect_to_page(page, pymupdf.Rect(e.rect))
    if rect.is_empty:
        return
    page.draw_rect(rect, color=hex_to_rgb(e.stroke) if e.stroke else None,
                   fill=hex_to_rgb(e.fill) if e.fill else None,
                   width=e.width if e.stroke else 0, overlay=True)


_APPLY = {ImageEdit: _apply_image, RectEdit: _apply_rect, RemoveText: _apply_remove}


def apply_edits(src: Path | str, dst: Path | str, edits: list[Edit], password: str | None = None) -> Path:
    """Écrit dans `dst` une copie de `src` avec les modifications. `dst` peut être `src` lui-même :
    l'écriture passe par un fichier temporaire, remplacé seulement si tout a réussi."""
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open_pdf(src, password) as doc:
        # Les suppressions d'abord : elles ne doivent pas effacer le texte de remplacement.
        pool = _FontPool(edits)
        for e in sorted(edits, key=lambda e: not isinstance(e, RemoveText)):
            if not 0 <= e.page < doc.page_count:
                raise ToolError(tr("Page {v} inexistante dans {name}.", v=e.page + 1, name=src.name))
            page = doc[e.page]
            if not page.is_wrapped:
                page.wrap_contents()  # un contenu mal refermé décalerait les éléments ajoutés
            if isinstance(e, TextEdit):
                _apply_text(page, e, pool)
            else:
                _APPLY[type(e)](page, e)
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
        raise ToolError(tr("Impossible d'écrire {name} : le fichier est peut-être ouvert dans un autre programme "
                           "({v}).", name=dst.name, v=exc.strerror or exc)) from None
    return dst
