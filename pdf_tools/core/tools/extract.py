"""F. OCR et extraction : OCR, images, tableaux, recherche, métadonnées."""
from __future__ import annotations

import csv
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import pymupdf

from .. import windows
from ..fonts import font_file, subset_font
from ..pages import parse_pages
from ..pdfio import COPY, open_pdf, render_page, safe_dpi, save_pdf
from ..textdraw import is_rtl
from ..tool import EXTRACT, Param, ToolError, tool
from .convert import extract_tables, write_xlsx
from .organize import PAGES_HELP
from ...i18n import tr

OCR_LANGS = {"Français": "fra", "Anglais": "eng", "Français + Anglais": "fra+eng",
             "Arabe": "ara", "Français + Arabe": "fra+ara", "Espagnol": "spa", "Allemand": "deu"}


def tessdata_dir() -> str | None:
    """Localise les données Tesseract installées sur le poste (OCR 100 % local)."""
    env = os.environ.get("TESSDATA_PREFIX")
    if env and Path(env).exists():
        return env
    candidates = [r"C:\Program Files\Tesseract-OCR\tessdata", r"C:\Program Files (x86)\Tesseract-OCR\tessdata",
                  "/usr/share/tesseract-ocr/5/tessdata", "/usr/share/tesseract-ocr/4.00/tessdata",
                  "/usr/share/tessdata", "/opt/homebrew/share/tessdata", "/usr/local/share/tessdata"]
    exe = shutil.which("tesseract")
    if exe:
        candidates.insert(0, str(Path(exe).resolve().parent / "tessdata"))
    found = next((c for c in candidates if Path(c).is_dir()), None)
    if found or not exe:
        return found
    # Dernier recours : pymupdf interroge Tesseract via le shell. Évité tant que possible : sa sortie est
    # décodée en UTF-8 (échec sous Windows en français) et une console peut apparaître dans l'appli compilée.
    try:
        return pymupdf.get_tessdata() or None
    except Exception:
        return None


def _require_tesseract(lang: str) -> str:
    tessdata = tessdata_dir()
    if not tessdata:
        raise ToolError(tr("L'OCR nécessite Tesseract (gratuit, hors ligne). Installez-le puis relancez : Windows : "
                           "github.com/UB-Mannheim/tesseract ; macOS : brew install tesseract ; Linux : apt install "
                           "tesseract-ocr tesseract-ocr-fra."))
    missing = [code for code in lang.split("+") if not (Path(tessdata) / f"{code}.traineddata").exists()]
    if missing:
        raise ToolError(tr("Langue(s) OCR non installée(s) : {join} (dossier {tessdata}).",
                           join=', '.join(missing), tessdata=tessdata))
    return tessdata


@tool("ocr", "OCR : rendre un PDF scanné consultable", EXTRACT,
      "Reconnaît le texte des pages numérisées et ajoute une couche de texte invisible : "
      "le PDF devient consultable, sélectionnable et copiable. Traitement local, avec Tesseract s'il est installé, "
      "sinon avec la reconnaissance de texte de Windows.",
      missing=lambda: None if tessdata_dir() or sys.platform == "win32" else "Tesseract",
      params=[
          Param("language", "Langue du document", "choice", "Français", choices=tuple(OCR_LANGS)),
          Param("dpi", "Résolution d'analyse (DPI)", "int", 300, minimum=150, maximum=600),
          Param("skip_text_pages", "Ignorer les pages contenant déjà du texte", "bool", True),
          Param("pages", "Pages", "pages", "", help=PAGES_HELP),
      ])
def ocr(ctx, inputs, language, dpi, skip_text_pages, pages):
    lang = OCR_LANGS[language]
    src = inputs[0]
    if not tessdata_dir() and windows.ocr_languages():
        return _windows_ocr(ctx, src, language, dpi, skip_text_pages, pages)
    tessdata = _require_tesseract(lang)
    out = pymupdf.open()
    with open_pdf(src) as doc:
        targets = set(parse_pages(pages, doc.page_count))
        for i in range(doc.page_count):
            ctx.step(i, doc.page_count, tr("OCR page {v}/{page_count}", v=i + 1, page_count=doc.page_count))
            page = doc[i]
            if i not in targets or (skip_text_pages and page.get_text().strip()):
                out.insert_pdf(doc, from_page=i, to_page=i)
                continue
            pix = render_page(page, dpi)
            ocr_pdf = pymupdf.open("pdf", pix.pdfocr_tobytes(language=lang, tessdata=tessdata))
            # On conserve les dimensions d'origine de la page.
            new_page = out.new_page(width=page.rect.width, height=page.rect.height)
            new_page.show_pdf_page(new_page.rect, ocr_pdf, 0)
            ocr_pdf.close()
        target = ctx.output_path(src, "ocr")
        save_pdf(out, target)
        out.close()
    return [target]


_WINDOWS_LANGS = {"fra": "fr", "eng": "en", "ara": "ar", "spa": "es", "deu": "de"}


def _windows_language(language: str) -> str:
    """Langue du moteur de Windows, qui n'en traite qu'une à la fois : « Français + Anglais » s'analyse en
    français (même alphabet), mais « Français + Arabe » est hors de sa portée."""
    codes = [_WINDOWS_LANGS[c] for c in OCR_LANGS[language].split("+")]
    if "ar" in codes and len(codes) > 1:
        raise ToolError(tr("La reconnaissance de texte de Windows ne mélange pas français et arabe. Choisissez la "
                           "langue principale du document, ou installez Tesseract (github.com/UB-Mannheim/tesseract)."))
    for code in codes:
        tag = next((t for t in windows.ocr_languages() if t.lower().split("-")[0] == code), None)
        if tag:
            return tag
    raise ToolError(tr("La langue « {language} » n'est pas installée dans Windows. Ajoutez-la dans Paramètres > "
                       "Heure et langue > Langue (option « Reconnaissance optique de caractères »), ou installez "
                       "Tesseract.", language=language))


def _windows_ocr(ctx, src: Path, language: str, dpi: int, skip_text_pages: bool, pages: str) -> list[Path]:
    """Ajoute le texte reconnu par Windows, invisible, au-dessus des pages d'origine (qui restent intactes)."""
    tag = _windows_language(language)
    with open_pdf(src) as doc, tempfile.TemporaryDirectory() as tmp:
        targets = [i for i in parse_pages(pages, doc.page_count)
                   if not (skip_text_pages and doc[i].get_text().strip())]
        found: dict[int, tuple[float, list[dict]]] = {}
        for k, i in enumerate(targets):
            ctx.step(k, len(targets), tr("OCR page {v}/{page_count}", v=i + 1, page_count=doc.page_count))
            page = doc[i]
            limit = (windows.OCR_MAX_SIDE - 10) * 72 / max(page.rect.width, page.rect.height)
            used = max(1, int(min(safe_dpi(page, dpi), limit)))
            image = Path(tmp) / f"{i}.png"
            render_page(page, used, alpha=False).save(str(image))
            words = windows.ocr_image(image, tag)
            image.unlink()
            if words:
                found[i] = 72 / used, words
        if found:
            _write_hidden_words(doc, found)
        else:
            ctx.warn(tr("Aucun texte reconnu : pages déjà consultables, vides ou illisibles."))
        return [save_pdf(doc, ctx.output_path(src, "ocr"))]


def _write_hidden_words(doc: pymupdf.Document, found: dict[int, tuple[float, list[dict]]]) -> None:
    """`found` : page -> (points par pixel, mots situés en pixels dans le repère visuel)."""
    chars = {c for _, words in found.values() for w in words for c in w["t"]}
    data = subset_font(font_file("Sans serif"), "".join(sorted(chars | {" "})))
    font = pymupdf.Font(fontbuffer=data)
    for i, (scale, words) in found.items():
        page = doc[i]
        if not page.is_wrapped:
            page.wrap_contents()
        page.insert_font(fontname="OcrText", fontbuffer=data)
        for w in words:
            # Dans un PDF, les lettres se suivent de gauche à droite, même pour l'arabe.
            text = w["t"][::-1] if is_rtl(w["t"]) else w["t"]
            size = max(1.0, w["h"] * scale)
            start = pymupdf.Point(w["x"] * scale, (w["y"] + w["h"] * 0.82) * scale) * page.derotation_matrix
            stretch = w["w"] * scale / (font.text_length(text, size) or 1)
            # Étiré le long de la ligne : la sélection recouvre exactement le mot imprimé.
            matrix = pymupdf.Matrix(1, stretch) if page.rotation in (90, 270) else pymupdf.Matrix(stretch, 1)
            page.insert_text(start, text + " ", fontname="OcrText", fontsize=size, rotate=page.rotation,
                             render_mode=3, morph=(start, matrix))


@tool("extract_images", "Extraire les images", EXTRACT,
      "Enregistre toutes les images intégrées au PDF dans leur format d'origine.",
      params=[
          Param("min_size", "Taille minimale (pixels)", "int", 32, minimum=1,
                help="Ignore les petites images (puces, icônes)."),
          Param("pages", "Pages", "pages", "", help=PAGES_HELP),
      ])
def extract_images(ctx, inputs, min_size, pages):
    src = inputs[0]
    outputs, seen = [], set()
    with open_pdf(src, need=COPY) as doc:
        folder = ctx.output_subdir(src, "images_extraites")
        targets = parse_pages(pages, doc.page_count)
        for i, p in enumerate(targets):
            ctx.step(i, len(targets), tr("Page {v}", v=p + 1))
            for img in doc[p].get_images(full=True):
                xref = img[0]
                if xref in seen:
                    continue
                seen.add(xref)
                try:
                    info = doc.extract_image(xref)
                except Exception:
                    ctx.warn(tr("Image {xref} (page {v}) illisible : ignorée.", xref=xref, v=p + 1))
                    continue
                if not info or min(info["width"], info["height"]) < min_size:
                    continue
                if info.get("smask"):  # image avec transparence : on recompose en PNG
                    pix = pymupdf.Pixmap(doc, xref)
                    if pix.alpha:
                        pix = pymupdf.Pixmap(pix, 0)
                    if pix.colorspace is None or pix.colorspace.n > 3:  # le PNG ne connaît pas le CMJN
                        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                    try:
                        mask = pymupdf.Pixmap(doc, info["smask"])
                        if (mask.width, mask.height) != (pix.width, pix.height):
                            mask = pymupdf.Pixmap(mask, pix.width, pix.height, None)
                        pix = pymupdf.Pixmap(pix, mask)
                    except Exception:
                        ctx.warn(tr("Transparence de l'image {xref} (page {v}) non récupérée.", xref=xref, v=p + 1))
                    target = folder / f"page{p + 1:03d}_img{xref}.png"
                    pix.save(str(target))
                else:
                    target = folder / f"page{p + 1:03d}_img{xref}.{info['ext']}"
                    target.write_bytes(info["image"])
                outputs.append(target)
    if not outputs:
        shutil.rmtree(folder, ignore_errors=True)
        raise ToolError(tr("Aucune image trouvée dans les pages sélectionnées."))
    return outputs


@tool("extract_tables", "Extraire les tableaux", EXTRACT,
      "Détecte les tableaux et les exporte en Excel (une feuille par tableau) ou en CSV.",
      params=[
          Param("fmt", "Format", "choice", "Excel (.xlsx)", choices=("Excel (.xlsx)", "CSV")),
          Param("pages", "Pages", "pages", "", help=PAGES_HELP),
      ])
def extract_tables_tool(ctx, inputs, fmt, pages):
    src = inputs[0]
    with open_pdf(src, need=COPY) as doc:
        ctx.progress(0.2, tr("Détection des tableaux…"))
        tables = extract_tables(doc, parse_pages(pages, doc.page_count))
    if not tables:
        raise ToolError(tr("Aucun tableau détecté. Pour un document scanné, lancez d'abord l'OCR."))
    if fmt.startswith("Excel"):
        target = ctx.output_path(src, "tableaux", ".xlsx")
        write_xlsx(target, [(tr("Page {page} - T{table}", page=p, table=i), rows) for i, (p, rows) in enumerate(tables, 1)])
        return [target]
    folder = ctx.output_subdir(src, "tableaux")
    outputs = []
    for i, (p, rows) in enumerate(tables, 1):
        target = folder / f"page{p:03d}_tableau{i}.csv"
        with open(target, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f, delimiter=";").writerows(rows)
        outputs.append(target)
    return outputs


def search_document(doc: pymupdf.Document, query: str, *, case_sensitive: bool = False,
                    whole_word: bool = False) -> list[dict]:
    """Recherche plein texte ; renvoie page, rectangles et extrait de contexte."""
    hits = []
    for page in doc:
        rects = page.search_for(query)
        if not rects:
            continue
        lines = [[c for s in line["spans"] for c in s["chars"]] for block in page.get_text("rawdict")["blocks"]
                 for line in block.get("lines", ())] if case_sensitive or whole_word else []
        for r in rects:
            before, text, after = _hit_text(lines, r)
            # `text` n'est qu'une partie de la requête quand l'occurrence court sur deux lignes.
            if case_sensitive and text and " ".join(text.split()) not in " ".join(query.split()):
                continue
            if whole_word and (before.isalnum() or after.isalnum()):
                continue
            line_rect = pymupdf.Rect(page.rect.x0, r.y0 - 1, page.rect.x1, r.y1 + 1)
            context = " ".join(page.get_textbox(line_rect).split())
            hits.append({"page": page.number + 1, "rect": tuple(round(v, 1) for v in r), "context": context})
    return hits


def _hit_text(lines: list[list[dict]], rect: pymupdf.Rect) -> tuple[str, str, str]:
    """(caractère précédent, texte trouvé, caractère suivant) pour un résultat de recherche."""
    for chars in lines:
        inside = [k for k, c in enumerate(chars)
                  if pymupdf.Point((c["bbox"][0] + c["bbox"][2]) / 2, (c["bbox"][1] + c["bbox"][3]) / 2) in rect]
        if inside:
            first, last = inside[0], inside[-1]
            return (chars[first - 1]["c"] if first else "", "".join(c["c"] for c in chars[first:last + 1]),
                    chars[last + 1]["c"] if last + 1 < len(chars) else "")
    return "", "", ""


@tool("search_pdf", "Rechercher dans le PDF", EXTRACT,
      "Recherche un texte dans un ou plusieurs PDF et produit un rapport des occurrences (page et contexte).",
      input_mode="multi",
      params=[
          Param("query", "Texte recherché", required=True),
          Param("case_sensitive", "Respecter la casse", "bool", False),
          Param("whole_word", "Mot entier", "bool", False),
      ])
def search_pdf(ctx, inputs, query, case_sensitive, whole_word):
    lines = [tr("Recherche : « {query} »", query=query) + f"  —  {datetime.now():%d/%m/%Y %H:%M}", ""]
    total = 0
    for i, path in enumerate(inputs):
        ctx.step(i, len(inputs), tr("Recherche dans {name}", name=path.name))
        with open_pdf(path, need=None) as doc:
            hits = search_document(doc, query, case_sensitive=case_sensitive, whole_word=whole_word)
        total += len(hits)
        lines.append(tr("■ {name} : {n} occurrence(s)", name=path.name, n=len(hits)))
        lines += [f"    {tr('p.')}{h['page']:>4} │ {h['context']}" for h in hits]
        lines.append("")
    lines.insert(1, tr("Total : {total} occurrence(s) dans {n} fichier(s)", total=total, n=len(inputs)))
    target = ctx.output_path(inputs[0] if len(inputs) == 1 else Path("recherche"), "recherche", ".txt")
    target.write_text("\n".join(lines), encoding="utf-8")
    ctx.progress(1.0, tr("{total} occurrence(s)", total=total))
    return [target]


def document_info(path: Path) -> dict:
    with open_pdf(path, need=None) as doc:
        first = doc[0].rect if doc.page_count else pymupdf.Rect()
        return {
            "fichier": path.name,
            "chemin": str(path.resolve()),
            "taille_octets": path.stat().st_size,
            "pages": doc.page_count,
            "format_premiere_page_pt": [round(first.width, 1), round(first.height, 1)],
            "version_pdf": doc.metadata.get("format", ""),
            "chiffre": doc.is_encrypted,
            "metadonnees": {k: v for k, v in (doc.metadata or {}).items() if k not in ("format", "encryption")},
            "formulaire": bool(doc.is_form_pdf),
            "signets": len(doc.get_toc()),
            "pieces_jointes": doc.embfile_names(),
            "contient_du_texte": any(page.get_text().strip() for page in doc),
        }


@tool("extract_metadata", "Extraire les métadonnées", EXTRACT,
      "Exporte les informations du document (auteur, dates, pages, version…) en JSON.")
def extract_metadata(ctx, inputs):
    src = inputs[0]
    target = ctx.output_path(src, "infos", ".json")
    target.write_text(json.dumps(document_info(src), ensure_ascii=False, indent=2), encoding="utf-8")
    return [target]
