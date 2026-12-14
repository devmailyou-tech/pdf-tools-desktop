"""C. Convertir : PDF ⇄ Word, Excel, PowerPoint, images, HTML, texte."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pymupdf

from ..pages import parse_pages
from ..pdfio import COPY, check_image_size, open_pdf, render_page, save_pdf
from ..tool import CONVERT, HTML_EXT, IMAGE_EXT, Param, ToolError, tool, unique_path
from .organize import PAGES_HELP

PAPER = {"A4": pymupdf.paper_size("a4"), "Lettre US": pymupdf.paper_size("letter"),
         "A3": pymupdf.paper_size("a3"), "A5": pymupdf.paper_size("a5")}


@tool("pdf_to_images", "PDF en JPG / PNG", CONVERT, "Exporte chaque page en image.",
      params=[
          Param("fmt", "Format", "choice", "PNG", choices=("PNG", "JPG")),
          Param("dpi", "Résolution (DPI)", "int", 150, minimum=36, maximum=600),
          Param("quality", "Qualité JPG", "int", 90, minimum=10, maximum=100),
          Param("pages", "Pages", "pages", "", help=PAGES_HELP),
      ])
def pdf_to_images(ctx, inputs, fmt, dpi, quality, pages):
    src = inputs[0]
    folder = ctx.output_subdir(src, "images")
    outputs = []
    with open_pdf(src, need=COPY) as doc:
        targets = parse_pages(pages, doc.page_count)
        for i, p in enumerate(targets):
            ctx.step(i, len(targets), f"Page {p + 1}")
            pix = render_page(doc[p], dpi, alpha=False)
            target = folder / f"{src.stem}_page{p + 1:03d}.{fmt.lower()}"
            if fmt == "JPG":
                pix.save(str(target), jpg_quality=quality)
            else:
                pix.save(str(target))
            outputs.append(target)
    return outputs


@tool("images_to_pdf", "JPG / images en PDF", CONVERT,
      "Assemble une ou plusieurs images en un PDF (une image par page).",
      input_mode="multi", accepts=IMAGE_EXT,
      params=[
          Param("page_size", "Format de page", "choice", "Taille de l'image",
                choices=("Taille de l'image", *PAPER)),
          Param("orientation", "Orientation", "choice", "Automatique", choices=("Automatique", "Portrait", "Paysage")),
          Param("margin", "Marge (pt)", "float", 0, minimum=0, maximum=200),
          Param("output_name", "Nom du PDF", default="images"),
      ])
def images_to_pdf(ctx, inputs, page_size, orientation, margin, output_name):
    out = pymupdf.open()
    for i, img_path in enumerate(inputs):
        ctx.step(i, len(inputs), f"Ajout de {img_path.name}")
        check_image_size(img_path)
        try:
            pix = pymupdf.Pixmap(str(img_path))
        except Exception as exc:
            raise ToolError(f"Image illisible : {img_path.name} ({exc})") from exc
        iw, ih = pix.width * 72 / (pix.xres or 96), pix.height * 72 / (pix.yres or 96)
        if page_size == "Taille de l'image":
            w, h = iw + 2 * margin, ih + 2 * margin
        else:
            w, h = PAPER[page_size]
            landscape = orientation == "Paysage" or (orientation == "Automatique" and iw > ih)
            if landscape:
                w, h = max(w, h), min(w, h)
        page = out.new_page(width=w, height=h)
        if pix.alpha:
            pix = pymupdf.Pixmap(pix, 0)
        page.insert_image(page.rect + (margin, margin, -margin, -margin), pixmap=pix, keep_proportion=True)
    target = ctx.output_path(output_name or "images", "")
    save_pdf(out, target)
    out.close()
    return [target]


@tool("pdf_to_word", "PDF en Word", CONVERT,
      "Convertit le PDF en document Word (.docx) modifiable : texte, tableaux, images et mise en page.",
      params=[Param("pages", "Pages", "pages", "", help=PAGES_HELP)])
def pdf_to_word(ctx, inputs, pages):
    from pdf2docx import Converter

    src = inputs[0]
    with open_pdf(src, need=COPY) as doc:
        targets = parse_pages(pages, doc.page_count)
    target = ctx.output_path(src, "", ".docx")
    ctx.progress(0.05, "Analyse de la mise en page…")
    import logging

    logging.getLogger().setLevel(max(logging.getLogger().level, logging.WARNING))  # pdf2docx est très bavard
    cv = Converter(str(src))
    try:
        cv.convert(str(target), pages=targets)
    except Exception as exc:
        raise ToolError(f"Conversion Word impossible : {exc}") from exc
    finally:
        cv.close()
    return [target]


def _page_tables(page: pymupdf.Page) -> list[list[list[str]]]:
    try:
        found = page.find_tables()
    except Exception:
        return []
    tables = []
    for t in found.tables:
        rows = [[("" if c is None else str(c).strip()) for c in row] for row in t.extract()]
        rows = [r for r in rows if any(r)]
        if not rows:
            continue
        # Supprime les colonnes entièrement vides (artefacts de détection des bordures).
        keep = [i for i in range(max(map(len, rows))) if any(i < len(r) and r[i] for r in rows)]
        rows = [[r[i] if i < len(r) else "" for i in keep] for r in rows]
        tables.append(_merge_complementary_columns(rows))
    return tables


def _merge_complementary_columns(rows: list[list[str]]) -> list[list[str]]:
    """Tableaux sans bordures : un en-tête aligné à gauche et des nombres alignés à droite sont souvent
    détectés comme deux colonnes qui ne sont jamais remplies sur la même ligne. On les fusionne."""
    if not rows:
        return rows
    col = 0
    while col < len(rows[0]) - 1:
        left = [r[col] for r in rows]
        right = [r[col + 1] for r in rows]
        complementary = not any(a and b for a, b in zip(left, right))
        if complementary and any(left) and any(right):
            for r in rows:
                r[col] = r[col] or r[col + 1]
                del r[col + 1]
        else:
            col += 1
    return rows


def extract_tables(doc: pymupdf.Document, pages: list[int]) -> list[tuple[int, list[list[str]]]]:
    """Liste de (numéro de page 1-based, lignes) pour chaque tableau détecté."""
    result = []
    for p in pages:
        for table in _page_tables(doc[p]):
            result.append((p + 1, table))
    return result


def write_xlsx(path: Path, sheets: list[tuple[str, list[list[str]]]]) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    wb.remove(wb.active)
    used: set[str] = set()
    for title, rows in sheets:
        name = title[:31]
        k = 2
        while name in used:
            name = f"{title[:27]} ({k})"
            k += 1
        used.add(name)
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append([_cell(v) for v in row])
        if rows:
            for cell in ws[1]:
                cell.font = Font(bold=True)
        for col in ws.columns:
            width = max((len(str(c.value or "")) for c in col), default=8)
            ws.column_dimensions[col[0].column_letter].width = min(max(width + 2, 8), 60)
    wb.save(str(path))


def _cell(value: str):
    """Convertit les nombres (format français ou anglais) pour qu'Excel puisse calculer."""
    v = value.replace("\n", " ").strip()
    candidate = v.replace("\u00a0", "").replace(" ", "")
    for attempt in (candidate, candidate.replace(",", ".")):
        try:
            if attempt and attempt.count(".") <= 1:
                return int(attempt) if attempt.lstrip("-").isdigit() else float(attempt)
        except ValueError:
            continue
    return v


@tool("pdf_to_excel", "PDF en Excel", CONVERT,
      "Détecte les tableaux du PDF et les exporte dans un classeur Excel (une feuille par tableau). "
      "Si aucun tableau n'est détecté, le texte est exporté ligne par ligne.",
      params=[Param("pages", "Pages", "pages", "", help=PAGES_HELP)])
def pdf_to_excel(ctx, inputs, pages):
    src = inputs[0]
    sheets = []
    with open_pdf(src, need=COPY) as doc:
        targets = parse_pages(pages, doc.page_count)
        for i, p in enumerate(targets):
            ctx.step(i, len(targets), f"Analyse de la page {p + 1}")
            for t_index, table in enumerate(_page_tables(doc[p]), 1):
                sheets.append((f"Page {p + 1} - T{t_index}", table))
        if not sheets:
            for p in targets:
                lines = [[line] for line in doc[p].get_text().splitlines() if line.strip()]
                sheets.append((f"Page {p + 1}", lines))
    target = ctx.output_path(src, "", ".xlsx")
    write_xlsx(target, sheets)
    return [target]


@tool("pdf_to_powerpoint", "PDF en PowerPoint", CONVERT,
      "Crée une présentation .pptx avec une diapositive par page (rendu fidèle). "
      "Le texte de la page est ajouté dans les notes de la diapositive.",
      params=[
          Param("dpi", "Résolution des diapositives", "int", 150, minimum=72, maximum=300),
          Param("pages", "Pages", "pages", "", help=PAGES_HELP),
      ])
def pdf_to_powerpoint(ctx, inputs, dpi, pages):
    from pptx import Presentation
    from pptx.util import Emu

    src = inputs[0]
    prs = Presentation()
    with open_pdf(src, need=COPY) as doc, tempfile.TemporaryDirectory() as tmp:
        targets = parse_pages(pages, doc.page_count)
        first = doc[targets[0]].rect
        emu_per_pt = 12700
        prs.slide_width, prs.slide_height = Emu(int(first.width * emu_per_pt)), Emu(int(first.height * emu_per_pt))
        blank = prs.slide_layouts[6]
        for i, p in enumerate(targets):
            ctx.step(i, len(targets), f"Diapositive {i + 1}")
            img = Path(tmp) / f"p{p}.png"
            render_page(doc[p], dpi, alpha=False).save(str(img))
            slide = prs.slides.add_slide(blank)
            slide.shapes.add_picture(str(img), 0, 0, prs.slide_width, prs.slide_height)
            text = doc[p].get_text().strip()
            if text:
                slide.notes_slide.notes_text_frame.text = text
    target = ctx.output_path(src, "", ".pptx")
    prs.save(str(target))
    return [target]


@tool("pdf_to_txt", "PDF en texte (TXT)", CONVERT, "Extrait tout le texte dans un fichier .txt (UTF-8).",
      params=[
          Param("pages", "Pages", "pages", "", help=PAGES_HELP),
          Param("layout", "Conserver la disposition", "bool", False,
                help="Respecte approximativement les colonnes et l'alignement."),
      ])
def pdf_to_txt(ctx, inputs, pages, layout):
    src = inputs[0]
    chunks = []
    with open_pdf(src, need=COPY) as doc:
        targets = parse_pages(pages, doc.page_count)
        for i, p in enumerate(targets):
            ctx.step(i, len(targets), f"Page {p + 1}")
            text = doc[p].get_text("text", sort=True) if layout else doc[p].get_text()
            chunks.append(f"===== Page {p + 1} =====\n{text}")
    target = ctx.output_path(src, "", ".txt")
    target.write_text("\n".join(chunks), encoding="utf-8")
    return [target]


# --- Office → PDF (via LibreOffice, installé localement : aucun envoi en ligne) -------------

def find_soffice() -> str | None:
    found = shutil.which("soffice") or shutil.which("libreoffice")
    if found:
        return found
    candidates = [
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    ]
    return next((c for c in candidates if os.path.exists(c)), None)


def office_to_pdf_file(src: Path, output_dir: Path, timeout: int = 180) -> Path:
    soffice = find_soffice()
    if not soffice:
        raise ToolError(
            "LibreOffice est nécessaire pour convertir les fichiers Office en PDF hors ligne. "
            "Installez-le gratuitement depuis libreoffice.org puis relancez l'opération."
        )
    with tempfile.TemporaryDirectory() as tmp:
        profile = Path(tmp) / "profile"
        # Profil LibreOffice neuf et jetable : sécurité des macros au niveau par défaut « élevé »
        # (les macros non signées d'un document ne s'exécutent pas), indépendamment des réglages du poste.
        # Chemin absolu : un nom commençant par « - » ne peut pas être pris pour une option.
        cmd = [soffice, f"-env:UserInstallation={profile.as_uri()}", "--headless", "--norestore",
               "--nolockcheck", "--convert-to", "pdf", "--outdir", tmp, str(Path(src).resolve())]
        try:
            # errors="replace" : les messages de LibreOffice ne sont pas toujours en UTF-8 sous Windows ;
            # CREATE_NO_WINDOW : pas de console qui clignote dans l'application compilée.
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=timeout, check=False,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            raise ToolError(f"La conversion de {src.name} a dépassé {timeout} s.") from None
        produced = Path(tmp) / f"{src.stem}.pdf"
        if not produced.exists():
            raise ToolError(f"Échec de conversion de {src.name} : {proc.stderr.strip() or proc.stdout.strip()}")
        target = unique_path(output_dir / f"{src.stem}.pdf")
        shutil.move(str(produced), target)
        return target


def _office_tool(tool_id, name, exts, label):
    @tool(tool_id, name, CONVERT, f"Convertit des fichiers {label} en PDF (nécessite LibreOffice installé).",
          accepts=exts)
    def convert(ctx, inputs):
        ctx.progress(0.1, f"Conversion de {inputs[0].name}…")
        return [office_to_pdf_file(inputs[0], ctx.output_dir)]
    return convert


_office_tool("word_to_pdf", "Word en PDF", (".doc", ".docx", ".odt", ".rtf", ".txt"), "Word / texte")
_office_tool("excel_to_pdf", "Excel en PDF", (".xls", ".xlsx", ".ods", ".csv"), "Excel")
_office_tool("powerpoint_to_pdf", "PowerPoint en PDF", (".ppt", ".pptx", ".odp"), "PowerPoint")


@tool("html_to_pdf", "HTML en PDF", CONVERT,
      "Convertit une page HTML locale (avec ses images et CSS simples) en PDF paginé.",
      accepts=HTML_EXT,
      params=[
          Param("paper", "Format", "choice", "A4", choices=tuple(PAPER)),
          Param("landscape", "Paysage", "bool", False),
          Param("margin", "Marge (mm)", "float", 15, minimum=0, maximum=60),
      ])
def html_to_pdf(ctx, inputs, paper, landscape, margin):
    src = inputs[0]
    html = src.read_text(encoding="utf-8", errors="replace")
    w, h = PAPER[paper]
    if landscape:
        w, h = h, w
    mediabox = pymupdf.Rect(0, 0, w, h)
    m = margin * 72 / 25.4
    where = mediabox + (m, m, -m, -m)
    target = ctx.output_path(src, "")
    story = pymupdf.Story(html=html, archive=pymupdf.Archive(str(src.parent)))
    writer = pymupdf.DocumentWriter(str(target))
    more, n = True, 0
    while more:
        n += 1
        ctx.progress(min(0.9, n / 50), f"Mise en page {n}")
        device = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(device)
        writer.end_page()
    writer.close()
    return [target]
