"""C. Convertir : PDF ⇄ Word, Excel, PowerPoint, images, HTML, texte."""
from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pymupdf

from .. import windows
from ..images import load_images
from ..pages import parse_pages
from ..pdfio import COPY, open_pdf, render_page, save_pdf
from ..tool import CONVERT, HTML_EXT, IMAGE_EXT, Param, ToolError, tool, unique_path
from .organize import PAGES_HELP
from ...i18n import tr

PAPER = {"A4": pymupdf.paper_size("a4"), "Lettre US": pymupdf.paper_size("letter"),
         "A3": pymupdf.paper_size("a3"), "A5": pymupdf.paper_size("a5")}


@tool("pdf_to_images", "PDF en JPG / PNG", CONVERT, "Exporte chaque page en image.",
      params=[
          Param("fmt", "Format", "choice", "PNG", choices=("PNG", "JPG")),
          Param("dpi", "Résolution (DPI)", "int", 150, minimum=36, maximum=600),
          Param("quality", "Qualité JPG", "int", 90, minimum=10, maximum=100, visible_when=("fmt", ("JPG",))),
          Param("pages", "Pages", "pages", "", help=PAGES_HELP),
      ])
def pdf_to_images(ctx, inputs, fmt, dpi, quality, pages):
    src = inputs[0]
    folder = ctx.output_subdir(src, "images")
    outputs = []
    with open_pdf(src, need=COPY) as doc:
        targets = parse_pages(pages, doc.page_count)
        for i, p in enumerate(targets):
            ctx.step(i, len(targets), tr("Page {v}", v=p + 1))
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
          Param("orientation", "Orientation", "choice", "Automatique", choices=("Automatique", "Portrait", "Paysage"),
                visible_when=("page_size", tuple(PAPER))),
          Param("margin", "Marge (pt)", "float", 0, minimum=0, maximum=200),
          Param("output_name", "Nom du PDF", default="images"),
      ])
def images_to_pdf(ctx, inputs, page_size, orientation, margin, output_name):
    out = pymupdf.open()
    for i, img_path in enumerate(inputs):
        ctx.step(i, len(inputs), tr("Ajout de {name}", name=img_path.name))
        for image in load_images(img_path, all_frames=True):
            iw, ih = image.width * 72 / image.dpi, image.height * 72 / image.dpi
            if page_size == "Taille de l'image":
                w, h = iw + 2 * margin, ih + 2 * margin
            else:
                w, h = PAPER[page_size]
                landscape = orientation == "Paysage" or (orientation == "Automatique" and iw > ih)
                if landscape:
                    w, h = max(w, h), min(w, h)
            page = out.new_page(width=w, height=h)
            page.insert_image(page.rect + (margin, margin, -margin, -margin), stream=image.data, keep_proportion=True)
    target = ctx.named_output(output_name, "images")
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
        sideways = [str(p + 1) for p in targets if _is_sideways(doc[p])]
    if sideways:
        ctx.warn(tr("Page(s) {join} : le texte couché ou à l'envers n'est pas repris dans Word. Redressez ces pages "
                    "avec « Faire pivoter des pages » puis recommencez.", join=', '.join(sideways)))
    target = ctx.output_path(src, "", ".docx")
    ctx.progress(0.05, tr("Analyse de la mise en page…"))
    import logging

    logging.getLogger().setLevel(max(logging.getLogger().level, logging.WARNING))  # pdf2docx est très bavard
    cv = Converter(str(src))
    try:
        cv.convert(str(target), pages=targets)
    except Exception as exc:
        raise ToolError(tr("Conversion Word impossible : {exc}", exc=exc)) from exc
    finally:
        cv.close()
    return [target]


def _is_sideways(page: pymupdf.Page) -> bool:
    """Vrai si la plupart des lignes ne se lisent pas horizontalement à l'écran."""
    dirs = [pymupdf.Point(line["dir"]) * pymupdf.Matrix(page.rotation_matrix.a, page.rotation_matrix.b, page.rotation_matrix.c,
                                                        page.rotation_matrix.d, 0, 0)
            for b in page.get_text("dict")["blocks"] for line in b.get("lines", ())]
    return sum(d.x < 0.9 for d in dirs) * 2 > len(dirs)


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
        for r, row in enumerate(rows, 1):
            for c, text in enumerate(row, 1):
                value, number_format = _cell(text)
                cell = ws.cell(r, c, value)
                if number_format:
                    cell.number_format = number_format
                elif value:
                    cell.data_type = "s"  # « =1+1 » ou « #N/A » écrits dans un PDF sont du texte, pas une formule
        if rows:
            for cell in ws[1]:
                cell.font = Font(bold=True)
        for col in ws.columns:
            width = max((len(str(c.value or "")) for c in col), default=8)
            ws.column_dimensions[col[0].column_letter].width = min(max(width + 2, 8), 60)
    wb.save(str(path))


# Nombres reconnus, au format français ou anglais. Tout le reste demeure du texte : un code « 00123 », un
# téléphone « 06 12 34 56 78 » ou une référence « 1e5 » perdraient leur sens en devenant des nombres.
_PLAIN = re.compile(r"-?(?:0|[1-9]\d*)(?:[.,]\d+)?")
_GROUPED = re.compile(r"-?[1-9]\d{0,2}(?:( )\d{3}(?: \d{3})*(?:[.,]\d+)?"
                      r"|(,)\d{3}(?:,\d{3})*\.\d+|(\.)\d{3}(?:\.\d{3})*,\d+)")


def _cell(value: str) -> tuple[str | int | float, str | None]:
    """(valeur, format Excel) : les nombres deviennent calculables en gardant leur présentation."""
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

    text = ILLEGAL_CHARACTERS_RE.sub("", value.replace("\n", " ")).strip()
    number = re.sub(r"[\u00a0\u202f\u2009]", " ", text).replace("\u2212", "-")
    grouped = _GROUPED.fullmatch(number)
    if grouped:
        number = number.replace(next(g for g in grouped.groups() if g), "")
    elif not _PLAIN.fullmatch(number):
        return text, None
    number = number.replace(",", ".")
    whole, _, decimals = number.partition(".")
    if len(whole.lstrip("-") + decimals) > 15:  # au-delà, Excel arrondirait
        return text, None
    number_format = ("#,##0" if grouped else "0") + (f".{'0' * len(decimals)}" if decimals else "")
    return (float(number) if decimals else int(number)), number_format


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
            ctx.step(i, len(targets), tr("Analyse de la page {v}", v=p + 1))
            for t_index, table in enumerate(_page_tables(doc[p]), 1):
                sheets.append((tr("Page {page} - T{table}", page=p + 1, table=t_index), table))
        if not sheets:
            for p in targets:
                lines = [[line] for line in doc[p].get_text().splitlines() if line.strip()]
                sheets.append((f"Page {p + 1}", lines))
    target = ctx.output_path(src, "", ".xlsx")
    write_xlsx(target, sheets)
    return [target]


@tool("pdf_to_powerpoint", "PDF en PowerPoint", CONVERT,
      "Crée une présentation .pptx avec une diapositive par page (rendu fidèle, sous forme d'image). "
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
        # PowerPoint n'accepte que des diapositives de 1 à 56 pouces.
        scale = min(56 * 72 / max(first.width, first.height), max(1.0, 72 / min(first.width, first.height)))
        prs.slide_width = Emu(int(first.width * scale * emu_per_pt))
        prs.slide_height = Emu(int(first.height * scale * emu_per_pt))
        blank = prs.slide_layouts[6]
        for i, p in enumerate(targets):
            ctx.step(i, len(targets), tr("Diapositive {v}", v=i + 1))
            img = Path(tmp) / f"p{p}.png"
            render_page(doc[p], dpi, alpha=False).save(str(img))
            slide = prs.slides.add_slide(blank)
            # Une page d'un autre format que la première est centrée, pas étirée.
            rect = doc[p].rect
            fit = min(prs.slide_width / rect.width, prs.slide_height / rect.height)
            w, h = int(rect.width * fit), int(rect.height * fit)
            slide.shapes.add_picture(str(img), (prs.slide_width - w) // 2, (prs.slide_height - h) // 2, w, h)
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
            ctx.step(i, len(targets), tr("Page {v}", v=p + 1))
            text = doc[p].get_text("text", sort=True) if layout else doc[p].get_text()
            chunks.append("===== " + tr("Page {page}", page=p + 1) + f" =====\n{text}")
    target = ctx.output_path(src, "", ".txt")
    target.write_text("\n".join(chunks), encoding="utf-8")
    return [target]


# --- Office → PDF (LibreOffice ou Microsoft Office installé localement : aucun envoi en ligne) ---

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
        app = windows.office_app_for(src.suffix)
        if not app:
            raise ToolError(
                tr("LibreOffice ou Microsoft Office est nécessaire pour convertir les fichiers Office en PDF hors "
                   "ligne. Installez LibreOffice gratuitement depuis libreoffice.org puis relancez l'opération.")
            )
        with tempfile.TemporaryDirectory() as tmp:
            produced = Path(tmp) / "sortie.pdf"
            source = src
            if src.suffix.lower() == ".csv":  # Excel devinerait mal l'encodage, le séparateur et les zéros de tête
                source = Path(tmp) / "source.xlsx"
                write_xlsx(source, [(src.stem, _read_csv(src))])
            windows.office_to_pdf(source, produced, app, timeout)
            target = unique_path(output_dir / f"{src.stem}.pdf")
            shutil.move(str(produced), target)
            return target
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
            raise ToolError(tr("La conversion de {name} a dépassé {timeout} s.", name=src.name, timeout=timeout)) from None
        produced = Path(tmp) / f"{src.stem}.pdf"
        if not produced.exists():
            raise ToolError(tr("Échec de conversion de {name} : {v}",
                               name=src.name, v=proc.stderr.strip() or proc.stdout.strip()))
        target = unique_path(output_dir / f"{src.stem}.pdf")
        shutil.move(str(produced), target)
        return target


def read_text(path: Path, declared: str | None = None) -> str:
    """Texte d'un fichier : encodage annoncé, sinon UTF-8, sinon celui de Windows en français."""
    data = path.read_bytes()
    boms = {b"\xef\xbb\xbf": "utf-8-sig", b"\xff\xfe": "utf-16", b"\xfe\xff": "utf-16"}
    marked = next((enc for bom, enc in boms.items() if data.startswith(bom)), None)
    for encoding in filter(None, (marked, declared, "utf-8", "cp1252")):
        try:
            return data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("cp1252", errors="replace")


def _read_csv(path: Path) -> list[list[str]]:
    import csv

    text = read_text(path)
    first = text.split("\n", 1)[0]
    return list(csv.reader(io.StringIO(text), delimiter=max(";,\t|", key=first.count)))


def _office_tool(tool_id, name, exts, label):
    @tool(tool_id, name, CONVERT, f"Convertit des fichiers {label} en PDF avec LibreOffice ou Microsoft Office, installé sur ce poste.",
          accepts=exts,
          missing=lambda: None if find_soffice() or windows.office_app_for(exts[0]) else "LibreOffice ou Microsoft Office")
    def convert(ctx, inputs):
        ctx.progress(0.1, tr("Conversion de {name}…", name=inputs[0].name))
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
    charset = re.search(rb"<meta[^>]+charset\s*=\s*[\"']?\s*([\w-]+)", src.read_bytes()[:4096], re.IGNORECASE)
    html = read_text(src, charset.group(1).decode("ascii", "replace") if charset else None)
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
    blank = 0
    try:
        while more:
            n += 1
            ctx.step(n, n + 10, tr("Mise en page {n}", n=n))
            device = writer.begin_page(mediabox)
            more, filled = story.place(where)
            story.draw(device)
            writer.end_page()
            blank = blank + 1 if pymupdf.Rect(filled).is_empty else 0
            if blank > 5:  # un élément plus grand que la page ne sera jamais placé
                raise ToolError(tr("Un élément de cette page HTML est trop grand pour le format choisi : réduisez "
                                   "les marges ou prenez un format plus grand."))
    except ToolError:
        writer.close()
        target.unlink(missing_ok=True)
        raise
    writer.close()
    return [target]
