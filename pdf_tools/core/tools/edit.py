"""B. Modifier : texte, image, filigrane, numérotation, annotations, recadrage.

Toutes les positions sont exprimées dans le repère *visuel* de la page (ce que voit
l'utilisateur), puis converties dans le repère PDF non pivoté ; ainsi les pages tournées
sont gérées correctement.
"""
from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path

import pymupdf

from ..images import PreparedImage, load_image
from ..pages import parse_pages
from ..pdfio import hex_to_rgb, open_pdf, save_pdf
from ..textdraw import TextPen
from ..tool import EDIT, IMAGE_EXT, Param, ToolError, tool
from .organize import PAGES_HELP
from ...i18n import tr

POSITIONS = ("Haut gauche", "Haut centre", "Haut droite",
             "Centre",
             "Bas gauche", "Bas centre", "Bas droite",
             "Personnalisée (X, Y)")
CUSTOM_POSITION = ("position", POSITIONS[-1:])  # X et Y ne servent que dans ce cas
FONTS = {"Helvetica": "helv", "Helvetica gras": "hebo", "Times": "tiro", "Times gras": "tibo",
         "Courier": "cour", "Courier gras": "cobo"}
MM = 72 / 25.4  # 1 mm en points


def anchor_point(rect: pymupdf.Rect, position: str, w: float, h: float, margin: float,
                 x: float = 0, y: float = 0) -> pymupdf.Point:
    """Coin supérieur gauche (visuel) d'une boîte w×h placée à `position`."""
    if position.startswith("Personnalisée"):
        return pymupdf.Point(x, y)
    if position == "Centre":
        return pymupdf.Point((rect.width - w) / 2, (rect.height - h) / 2)
    vert, horiz = position.split(" ", 1)
    px = {"gauche": margin, "centre": (rect.width - w) / 2, "droite": rect.width - w - margin}[horiz]
    py = margin if vert == "Haut" else rect.height - h - margin
    return pymupdf.Point(px, py)


@tool("add_text", "Ajouter du texte", EDIT, "Écrit un texte (plusieurs lignes possibles) sur les pages choisies.",
      params=[
          Param("text", "Texte", "text", "", required=True),
          Param("pages", "Pages", "pages", "1", help=PAGES_HELP),
          Param("position", "Position", "choice", "Haut gauche", choices=POSITIONS),
          Param("x", "X personnalisé (pt depuis la gauche)", "float", 50, minimum=0, visible_when=CUSTOM_POSITION),
          Param("y", "Y personnalisé (pt depuis le haut)", "float", 50, minimum=0, visible_when=CUSTOM_POSITION),
          Param("font", "Police", "choice", "Helvetica", choices=tuple(FONTS)),
          Param("fontsize", "Taille", "float", 14, minimum=4, maximum=400),
          Param("color", "Couleur", "color", "#000000"),
          Param("opacity", "Opacité", "float", 1.0, minimum=0.05, maximum=1.0),
      ])
def add_text(ctx, inputs, text, pages, position, x, y, font, fontsize, color, opacity):
    pen = TextPen(text, fontsize, FONTS[font], hex_to_rgb(color), opacity)
    w, h = pen.size(text)
    with open_pdf(inputs[0]) as doc:
        for page_index in parse_pages(pages, doc.page_count):
            page = doc[page_index]
            pen.write(page, anchor_point(page.rect, position, w, h, 36, x, y), text)
        return [save_pdf(doc, ctx.output_path(inputs[0], "texte"))]


def draw_overlay(page: pymupdf.Page, painter) -> None:
    """Dessine sur un calque de la taille *visuelle* de la page puis le superpose,
    en compensant la rotation : `painter(overlay_page)` travaille comme sur une page droite."""
    overlay = pymupdf.open()
    op = overlay.new_page(width=page.rect.width, height=page.rect.height)
    painter(op)
    page.show_pdf_page(visual_rect_to_page(page, page.rect), overlay, 0, overlay=True, rotate=page.rotation)
    overlay.close()


def visual_rect_to_page(page: pymupdf.Page, rect: pymupdf.Rect) -> pymupdf.Rect:
    r = rect * page.derotation_matrix
    r.normalize()
    return r


def place_image(page: pymupdf.Page, image: PreparedImage, position: str, width: float, x: float, y: float,
                margin: float = 36) -> None:
    h = width * image.ratio
    pt = anchor_point(page.rect, position, width, h, margin, x, y)
    rect = visual_rect_to_page(page, pymupdf.Rect(pt, pt.x + width, pt.y + h))
    page.insert_image(rect, stream=image.data, rotate=-page.rotation % 360 if page.rotation else 0, overlay=True)


@tool("add_image", "Ajouter une image", EDIT, "Insère une image (logo, tampon…) sur les pages choisies.",
      params=[
          Param("image", "Image", "file", "", required=True, file_filter="Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff)"),
          Param("pages", "Pages", "pages", "1", help=PAGES_HELP),
          Param("position", "Position", "choice", "Haut droite", choices=POSITIONS),
          Param("width", "Largeur (pt)", "float", 120, minimum=5),
          Param("x", "X personnalisé (pt)", "float", 50, minimum=0, visible_when=CUSTOM_POSITION),
          Param("y", "Y personnalisé (pt)", "float", 50, minimum=0, visible_when=CUSTOM_POSITION),
          Param("opacity", "Opacité", "float", 1.0, minimum=0.05, maximum=1.0),
      ])
def add_image(ctx, inputs, image, pages, position, width, x, y, opacity):
    if Path(image).suffix.lower() not in IMAGE_EXT:
        raise ToolError(tr("Le fichier choisi n'est pas une image prise en charge."))
    picture = load_image(image, opacity=opacity)
    with open_pdf(inputs[0]) as doc:
        targets = parse_pages(pages, doc.page_count)
        for i, page_index in enumerate(targets):
            ctx.step(i, len(targets), tr("Page {v}", v=page_index + 1))
            place_image(doc[page_index], picture, position, width, x, y)
        return [save_pdf(doc, ctx.output_path(inputs[0], "image"))]


@tool("watermark", "Filigrane", EDIT, "Ajoute un texte en filigrane (ex. « CONFIDENTIEL ») ou une image en filigrane.",
      params=[
          Param("text", "Texte du filigrane", default="CONFIDENTIEL"),
          Param("image", "…ou image de filigrane (optionnel)", "file", "", file_filter="Images (*.png *.jpg *.jpeg *.webp)"),
          Param("pages", "Pages", "pages", "", help=PAGES_HELP),
          Param("fontsize", "Taille", "float", 60, minimum=8, maximum=400),
          Param("angle", "Inclinaison (°)", "float", 45, minimum=-180, maximum=180),
          Param("color", "Couleur", "color", "#C0392B"),
          Param("opacity", "Opacité", "float", 0.25, minimum=0.05, maximum=1.0),
      ])
def watermark(ctx, inputs, text, image, pages, fontsize, angle, color, opacity):
    if not text and not image:
        raise ToolError(tr("Indiquez un texte ou une image de filigrane."))
    picture = load_image(image, opacity=opacity) if image else None
    with open_pdf(inputs[0]) as doc:
        targets = parse_pages(pages, doc.page_count)
        for i, page_index in enumerate(targets):
            ctx.step(i, len(targets), tr("Page {v}", v=page_index + 1))
            page = doc[page_index]
            if picture:
                place_image(page, picture, "Centre", min(page.rect.width * 0.6, page.rect.height * 0.8 / picture.ratio), 0, 0)
            else:
                draw_overlay(page, lambda op: _draw_watermark(op, text, fontsize, angle,
                                                              hex_to_rgb(color), opacity))
        return [save_pdf(doc, ctx.output_path(inputs[0], "filigrane"))]


def _draw_watermark(op: pymupdf.Page, text: str, fontsize: float, angle: float, color, opacity: float) -> None:
    """Texte centré et incliné, réduit s'il le faut pour tenir entièrement dans la page."""
    pen = TextPen(text, fontsize, "hebo", color, opacity)
    w, h = pen.size(text)
    cos, sin = abs(math.cos(math.radians(angle))), abs(math.sin(math.radians(angle)))
    scale = min(1.0, 0.94 * op.rect.width / (w * cos + h * sin), 0.94 * op.rect.height / (w * sin + h * cos))
    center = pymupdf.Point(op.rect.width / 2, op.rect.height / 2)
    if pen.mode == "html":  # écritures à mettre en forme (arabe…) : posées à plat puis inclinées
        with pymupdf.open() as flat:
            page = flat.new_page(width=w, height=h * 1.3)
            pen.write(page, pymupdf.Point(0, 0), text)
            hh = h * 1.3
            half = pymupdf.Point((w * cos + hh * sin) * scale / 2, (w * sin + hh * cos) * scale / 2)
            op.show_pdf_page(pymupdf.Rect(center - half, center + half), flat, 0, rotate=angle)
        return
    font = pymupdf.Font("hebo")
    size = fontsize * scale
    writer = pymupdf.TextWriter(op.rect, opacity=opacity, color=color)
    writer.append(center - (font.text_length(text, fontsize=size) / 2, -size * 0.35), text, font=font, fontsize=size)
    writer.write_text(op, morph=(center, pymupdf.Matrix(angle)))


@tool("page_numbers", "Numéroter les pages", EDIT, "Ajoute des numéros de page personnalisables.",
      params=[
          Param("template", "Format", default="Page {n} / {total}",
                help="Variables : {n} numéro, {total} nombre de pages, {date}"),
          Param("position", "Position", "choice", "Bas centre", choices=POSITIONS[:-1]),
          Param("start", "Premier numéro", "int", 1),
          Param("pages", "Pages numérotées", "pages", "", help=PAGES_HELP),
          Param("fontsize", "Taille", "float", 10, minimum=4, maximum=72),
          Param("color", "Couleur", "color", "#333333"),
          Param("margin", "Marge (pt)", "float", 24, minimum=0),
      ])
def page_numbers(ctx, inputs, template, position, start, pages, fontsize, color, margin):
    today = datetime.now().strftime("%d/%m/%Y")
    with open_pdf(inputs[0]) as doc:
        targets = parse_pages(pages, doc.page_count)
        total = len(targets) + start - 1
        try:
            labels = [template.format(n=start + k, total=total, date=today) for k in range(len(targets))]
        except (KeyError, IndexError, ValueError, AttributeError) as exc:
            raise ToolError(tr("Format de numérotation invalide : {exc}. Variables possibles : {{n}}, {{total}}, "
                               "{{date}}.", exc=exc)) from None
        pen = TextPen("".join(labels), fontsize, color=hex_to_rgb(color))
        for k, (page_index, label) in enumerate(zip(targets, labels)):
            ctx.step(k, len(targets), tr("Page {v}", v=page_index + 1))
            page = doc[page_index]
            pen.write(page, anchor_point(page.rect, position, *pen.size(label), margin), label)
        return [save_pdf(doc, ctx.output_path(inputs[0], "numerote"))]


ANNOT_STYLES = ("Surligner", "Souligner", "Barrer", "Vaguelette")


@tool("highlight", "Surligner / annoter du texte", EDIT,
      "Recherche un texte et le surligne, le souligne ou le barre partout où il apparaît.",
      params=[
          Param("query", "Texte à rechercher", required=True),
          Param("style", "Style", "choice", "Surligner", choices=ANNOT_STYLES),
          Param("color", "Couleur", "color", "#FFE500"),
          Param("comment", "Commentaire associé (optionnel)", "text", ""),
          Param("pages", "Pages", "pages", "", help=PAGES_HELP),
      ])
def highlight(ctx, inputs, query, style, color, comment, pages):
    count = 0
    with open_pdf(inputs[0]) as doc:
        for page_index in parse_pages(pages, doc.page_count):
            page = doc[page_index]
            quads = page.search_for(query, quads=True)
            if not quads:
                continue
            adder = {"Surligner": page.add_highlight_annot, "Souligner": page.add_underline_annot,
                     "Barrer": page.add_strikeout_annot, "Vaguelette": page.add_squiggly_annot}[style]
            annot = adder(quads)
            annot.set_colors(stroke=hex_to_rgb(color))
            if comment:
                annot.set_info(content=comment, title="PDF Tools Desktop")
            annot.update()
            count += len(quads)
        if not count:
            raise ToolError(tr("« {query} » n'a pas été trouvé dans le document.", query=query))
        ctx.progress(1, tr("{count} occurrence(s) annotée(s)", count=count))
        return [save_pdf(doc, ctx.output_path(inputs[0], "annote"))]


@tool("add_note", "Ajouter un commentaire", EDIT, "Ajoute une note (post-it) ou une zone de texte libre.",
      params=[
          Param("text", "Commentaire", "text", "", required=True),
          Param("page", "Page", "int", 1, minimum=1),
          Param("kind", "Type", "choice", "Note (icône)", choices=("Note (icône)", "Zone de texte visible")),
          Param("position", "Position", "choice", "Haut droite", choices=POSITIONS),
          Param("x", "X personnalisé (pt)", "float", 50, minimum=0, visible_when=CUSTOM_POSITION),
          Param("y", "Y personnalisé (pt)", "float", 50, minimum=0, visible_when=CUSTOM_POSITION),
          Param("author", "Auteur", default=""),
      ])
def add_note(ctx, inputs, text, page, kind, position, x, y, author):
    with open_pdf(inputs[0]) as doc:
        if page > doc.page_count:
            raise ToolError(tr("Le document n'a que {page_count} pages.", page_count=doc.page_count))
        p = doc[page - 1]
        if kind.startswith("Note"):
            pt = anchor_point(p.rect, position, 24, 24, 24, x, y) * p.derotation_matrix
            annot = p.add_text_annot(pt, text)
        else:
            w, h = 200, 20 + 14 * (1 + len(text) // 30)
            pt = anchor_point(p.rect, position, w, h, 24, x, y)
            rect = visual_rect_to_page(p, pymupdf.Rect(pt, pt.x + w, pt.y + h))
            annot = p.add_freetext_annot(rect, text, fontsize=11, rotate=p.rotation,
                                         fill_color=(1, 1, 0.8), border_width=0.5)
        annot.set_info(title=author or "PDF Tools Desktop")
        annot.update()
        return [save_pdf(doc, ctx.output_path(inputs[0], "commente"))]


@tool("crop", "Recadrer", EDIT, "Rogne les marges des pages (valeurs en millimètres).",
      params=[
          Param("top", "Haut (mm)", "float", 10, minimum=0),
          Param("bottom", "Bas (mm)", "float", 10, minimum=0),
          Param("left", "Gauche (mm)", "float", 10, minimum=0),
          Param("right", "Droite (mm)", "float", 10, minimum=0),
          Param("pages", "Pages", "pages", "", help=PAGES_HELP),
      ])
def crop(ctx, inputs, top, bottom, left, right, pages):
    with open_pdf(inputs[0]) as doc:
        for page_index in parse_pages(pages, doc.page_count):
            page = doc[page_index]
            r = page.rect
            visual = pymupdf.Rect(r.x0 + left * MM, r.y0 + top * MM, r.x1 - right * MM, r.y1 - bottom * MM)
            if visual.is_empty or visual.width < 10 or visual.height < 10:
                raise ToolError(tr("Les marges sont trop grandes pour la page {v}.", v=page_index + 1))
            unrotated = visual_rect_to_page(page, visual)
            # La page peut déjà être recadrée : on repart du coin de son cadre actuel.
            page.set_cropbox(unrotated + (page.cropbox.x0, page.cropbox.y0) * 2)
        return [save_pdf(doc, ctx.output_path(inputs[0], "recadre"))]
