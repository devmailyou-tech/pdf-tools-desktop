"""E. Sécuriser : mot de passe, déverrouillage, caviardage, signatures, métadonnées."""
from __future__ import annotations

import itertools
import json
import re
from datetime import datetime
from pathlib import Path

import pikepdf
import pymupdf

from ..images import load_image
from ..pages import parse_pages
from ..pdfio import open_pdf, open_pike, save_pdf
from ..textdraw import TextPen
from ..tool import SECURITY, Param, ToolError, tool
from .edit import CUSTOM_POSITION, POSITIONS, anchor_point, place_image
from .organize import PAGES_HELP
from ...i18n import tr


@tool("protect", "Protéger par mot de passe", SECURITY,
      "Chiffre le PDF (AES-256) avec un mot de passe d'ouverture et des restrictions d'usage.",
      params=[
          Param("user_password", "Mot de passe d'ouverture", "password", "", required=True,
                help="8 caractères minimum conseillés."),
          Param("owner_password", "Mot de passe propriétaire (optionnel)", "password", "",
                help="Permet de lever les restrictions. S'il est vide, un mot de passe aléatoire est utilisé : "
                     "les restrictions ne pourront alors plus être levées."),
          Param("allow_print", "Autoriser l'impression", "bool", True),
          Param("allow_copy", "Autoriser la copie du texte", "bool", False),
          Param("allow_modify", "Autoriser la modification", "bool", False),
          Param("allow_annotate", "Autoriser les annotations / formulaires", "bool", True),
      ])
def protect(ctx, inputs, user_password, owner_password, allow_print, allow_copy, allow_modify, allow_annotate):
    import secrets

    src = inputs[0]
    if owner_password and owner_password == user_password:
        raise ToolError(tr("Le mot de passe propriétaire doit être différent du mot de passe d'ouverture : sinon "
                           "toute personne pouvant ouvrir le document pourrait lever les restrictions."))
    if len(user_password) < 6:
        ctx.warn(tr("Mot de passe d'ouverture court (moins de 6 caractères) : il peut être deviné facilement."))
    # Sans mot de passe propriétaire, on en génère un aléatoire (jamais stocké) : sinon le mot de passe
    # d'ouverture donnerait aussi les droits propriétaire et les restrictions seraient sans effet.
    owner = owner_password or secrets.token_urlsafe(32)
    target = ctx.output_path(src, "protege")
    permissions = pikepdf.Permissions(
        print_lowres=allow_print, print_highres=allow_print,
        extract=allow_copy, accessibility=True,
        modify_other=allow_modify, modify_assembly=allow_modify,
        modify_annotation=allow_annotate, modify_form=allow_annotate,
    )
    with open_pike(src) as pdf:
        if pdf.is_encrypted:
            raise ToolError(tr("{name} est déjà protégé : déverrouillez-le d'abord.", name=src.name))
        pdf.save(target, encryption=pikepdf.Encryption(
            owner=owner, user=user_password, R=6, allow=permissions, metadata=True))
    return [target]


def _has_restrictions(allow) -> bool:
    return not all(getattr(allow, name) for name in (
        "extract", "modify_other", "modify_assembly", "modify_annotation", "modify_form", "print_highres"))


@tool("unlock", "Déverrouiller le PDF", SECURITY,
      "Retire le mot de passe et les restrictions d'un PDF dont vous êtes autorisé à lever la protection. "
      "Lever des restrictions d'usage exige le mot de passe propriétaire.",
      params=[Param("password", "Mot de passe", "password", "",
                    help="Mot de passe d'ouverture, ou mot de passe propriétaire pour lever aussi les restrictions.")])
def unlock(ctx, inputs, password):
    src = inputs[0]
    target = ctx.output_path(src, "deverrouille")
    with open_pike(src, password) as pdf:
        if not pdf.is_encrypted:
            ctx.warn(tr("Le document n'était pas protégé."))
        elif not pdf.owner_password_matched and _has_restrictions(pdf.allow):
            raise ToolError(tr("Ce document comporte des restrictions définies par son propriétaire (copie, "
                               "modification ou impression). Saisissez le mot de passe propriétaire pour les lever."))
        pdf.save(target)
    return [target]


@tool("remove_metadata", "Supprimer les métadonnées", SECURITY,
      "Efface auteur, titre, logiciel, dates, métadonnées XMP et, au choix, les pièces jointes et commentaires.",
      params=[
          Param("remove_attachments", "Supprimer les pièces jointes", "bool", True),
          Param("remove_annotations", "Supprimer les commentaires/annotations", "bool", False),
          Param("remove_javascript", "Supprimer le JavaScript", "bool", True),
      ])
def remove_metadata(ctx, inputs, remove_attachments, remove_annotations, remove_javascript):
    src = inputs[0]
    with open_pdf(src) as doc:
        doc.set_metadata({})
        doc.del_xml_metadata()
        doc.scrub(attached_files=remove_attachments, clean_pages=True, embedded_files=remove_attachments,
                  hidden_text=False, javascript=remove_javascript, metadata=True,
                  redactions=False, redact_images=0, remove_links=False, reset_fields=False,
                  reset_responses=remove_annotations, thumbnails=True, xml_metadata=True)
        if remove_annotations:
            for page in doc:
                for annot in list(page.annots()):
                    page.delete_annot(annot)
        target = ctx.output_path(src, "sans_metadonnees")
        doc.save(str(target), garbage=4, deflate=True, no_new_id=False)
    strip_document_info(target)
    return [target]


def strip_document_info(path: Path) -> None:
    """Supprime toute trace de dictionnaire Info, XMP et données privées d'applications (PieceInfo)."""
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        if "/Info" in pdf.trailer:
            del pdf.trailer["/Info"]
        for key in ("/Metadata", "/Info", "/PieceInfo"):
            if key in pdf.Root:
                del pdf.Root[key]
        for page in pdf.pages:
            for key in ("/PieceInfo", "/Metadata"):
                if key in page.obj:
                    del page.obj[key]
        pdf.remove_unreferenced_resources()
        pdf.save(path, fix_metadata_version=False, compress_streams=True)


@tool("edit_metadata", "Modifier les métadonnées", SECURITY,
      "Met à jour le titre, l'auteur, le sujet et les mots-clés du document.",
      params=[
          Param("title", "Titre", default=""),
          Param("author", "Auteur", default=""),
          Param("subject", "Sujet", default=""),
          Param("keywords", "Mots-clés", default=""),
          Param("keep_empty", "Conserver les valeurs existantes si un champ est vide", "bool", True),
      ])
def edit_metadata(ctx, inputs, title, author, subject, keywords, keep_empty):
    src = inputs[0]
    with open_pdf(src) as doc:
        meta = dict(doc.metadata or {})
        for key, value in (("title", title), ("author", author), ("subject", subject), ("keywords", keywords)):
            if value or not keep_empty:
                meta[key] = value
        meta["producer"] = "PDF Tools Desktop"
        meta["modDate"] = pymupdf.get_pdf_now()
        doc.set_metadata(meta)
        return [save_pdf(doc, ctx.output_path(src, "metadonnees"))]


REDACT_PATTERNS = {
    "Adresses e-mail": r"[\w.+-]+@[\w-]+\.[\w.-]+",
    "Numéros de téléphone": r"(?:\+\d{1,3}[\s.]?)?(?:\(?\d{1,4}\)?[\s.-]?){3,5}\d{2,4}",
    "IBAN": r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){2,7}(?:\s?[A-Z0-9]{1,4})?\b",
    "Cartes bancaires": r"\b(?:\d{4}[\s-]?){3}\d{4}\b",
    "Dates": r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b",
}


def _regex_rects(page: pymupdf.Page, pattern: re.Pattern) -> list[pymupdf.Rect]:
    """Rectangles couvrant les correspondances d'une expression régulière, ligne par ligne."""
    rects = []
    words = page.get_text("words")  # x0, y0, x1, y1, mot, bloc, ligne, n°
    lines: dict[tuple[int, int], list] = {}
    for w in words:
        lines.setdefault((w[5], w[6]), []).append(w)
    for line_words in lines.values():
        text, spans = "", []
        for w in line_words:
            if text:
                text += " "
            spans.append((len(text), len(text) + len(w[4]), pymupdf.Rect(w[:4])))
            text += w[4]
        for match in pattern.finditer(text):
            r = pymupdf.Rect()
            for start, end, rect in spans:
                if start < match.end() and end > match.start():
                    r |= rect
            if not r.is_empty:
                rects.append(r)
    return rects


@tool("redact", "Caviarder (masquer définitivement)", SECURITY,
      "Supprime définitivement le texte recherché (et ce qui se trouve dessous) et le recouvre d'un bloc. "
      "Contrairement à un simple rectangle noir, les données sont réellement effacées du fichier.",
      params=[
          Param("terms", "Termes à masquer (un par ligne)", "text", ""),
          Param("patterns", "Détection automatique", "choice", "Aucune",
                choices=("Aucune", *REDACT_PATTERNS, "Toutes les données sensibles")),
          Param("regex", "Expression régulière personnalisée (optionnel)", default=""),
          Param("case_sensitive", "Respecter la casse", "bool", False),
          Param("replacement", "Texte de remplacement (optionnel)", default=""),
          Param("fill", "Couleur du bloc", "choice", "Noir", choices=("Noir", "Blanc")),
          Param("pages", "Pages", "pages", "", help=PAGES_HELP),
      ])
def redact(ctx, inputs, terms, patterns, regex, case_sensitive, replacement, fill, pages):
    src = inputs[0]
    term_list = [t.strip() for t in (terms or "").splitlines() if t.strip()]
    regexes = []
    if patterns == "Toutes les données sensibles":
        regexes = [re.compile(p) for p in REDACT_PATTERNS.values()]
    elif patterns in REDACT_PATTERNS:
        regexes = [re.compile(REDACT_PATTERNS[patterns])]
    if regex:
        try:
            regexes.append(re.compile(regex, 0 if case_sensitive else re.IGNORECASE))
        except re.error as exc:
            raise ToolError(tr("Expression régulière invalide : {exc}", exc=exc)) from None
    if not term_list and not regexes:
        raise ToolError(tr("Indiquez au moins un terme, un motif ou une expression régulière."))

    color = (0, 0, 0) if fill == "Noir" else (1, 1, 1)
    pen = TextPen(replacement, 10, color=tuple(1 - c for c in color)) if replacement else None
    count = 0
    with open_pdf(src) as doc:
        targets = parse_pages(pages, doc.page_count)
        for i, p in enumerate(targets):
            ctx.step(i, len(targets), tr("Page {v}", v=p + 1))
            page = doc[p]
            rects: list[pymupdf.Rect] = []
            for term in term_list:
                if case_sensitive:
                    rects += [r for r in page.search_for(term) if term in page.get_textbox(r + (-1, -1, 1, 1))]
                else:
                    rects += page.search_for(term)
            for rx in regexes:
                rects += _regex_rects(page, rx)
            for r in rects:
                page.add_redact_annot(r, fill=color)
            if rects:
                page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS)
                for r in rects if pen else ():
                    _write_centered(page, r, replacement, pen)
                count += len(rects)
        count += _scrub_hidden_places(doc, term_list, regexes, case_sensitive, ctx)
        if not count:
            raise ToolError(tr("Aucune occurrence trouvée : rien n'a été caviardé."))
        # Les métadonnées peuvent contenir les données masquées : on les retire systématiquement.
        doc.set_metadata({})
        doc.del_xml_metadata()
        target = ctx.output_path(src, "caviarde")
        doc.save(str(target), garbage=4, deflate=True, clean=True)
    strip_document_info(target)
    ctx.progress(1.0, tr("{count} zone(s) caviardée(s)", count=count))
    return [target]


def _write_centered(page: pymupdf.Page, rect: pymupdf.Rect, text: str, pen: TextPen) -> None:
    """Texte de remplacement, centré dans le bloc et réduit pour ne pas en déborder."""
    box = pymupdf.Rect(rect) * page.rotation_matrix  # la recherche travaille dans le repère non pivoté
    box.normalize()
    pen.fontsize = 10
    w, h = pen.size(text)
    pen.fontsize = 10 * min(0.95 * box.width / max(w, 1), 0.95 * box.height / h, 1.4)
    w, h = pen.size(text)
    pen.write(page, pymupdf.Point(box.x0 + (box.width - w) / 2, box.y0 + (box.height - h) / 2), text)


def _matcher(terms: list[str], regexes: list[re.Pattern], case_sensitive: bool):
    def matches(text: str | None) -> bool:
        if not text:
            return False
        hay = text if case_sensitive else text.lower()
        if any((t if case_sensitive else t.lower()) in hay for t in terms):
            return True
        return any(rx.search(text) for rx in regexes)
    return matches


def _mask(text: str, terms: list[str], regexes: list[re.Pattern], case_sensitive: bool) -> str:
    for t in terms:
        text = re.sub(re.escape(t), "█" * len(t), text, flags=0 if case_sensitive else re.IGNORECASE)
    for rx in regexes:
        text = rx.sub(lambda m: "█" * len(m.group(0)), text)
    return text


def _scrub_hidden_places(doc, terms, regexes, case_sensitive, ctx) -> int:
    """Le texte d'une page n'est pas le seul endroit où une donnée peut subsister :
    commentaires, champs de formulaire, signets et pièces jointes sont aussi traités."""
    matches = _matcher(terms, regexes, case_sensitive)
    found = 0
    for page in doc:
        for annot in list(page.annots()):
            info = annot.info
            if any(matches(info.get(k)) for k in ("content", "title", "subject")):
                page.delete_annot(annot)
                found += 1
        for widget in list(page.widgets()):
            if matches(str(widget.field_value or "")) or matches(widget.field_name):
                page.delete_widget(widget)
                found += 1
    toc = doc.get_toc(simple=False)
    if any(matches(entry[1]) for entry in toc):
        for entry in toc:
            entry[1] = _mask(entry[1], terms, regexes, case_sensitive)
        doc.set_toc(toc)
        found += 1
    for name in doc.embfile_names():
        try:
            data = doc.embfile_get(name).decode("utf-8", "ignore")
        except Exception:
            data = ""
        if matches(data) or matches(name):
            doc.embfile_del(name)
            ctx.warn(tr("Pièce jointe « {name} » supprimée : elle contenait une donnée caviardée.", name=name))
            found += 1
    return found


@tool("sign_visual", "Signer (signature visuelle)", SECURITY,
      "Appose une signature manuscrite (image) et/ou un texte « Signé par … le … » sur une page.",
      params=[
          Param("image", "Image de la signature (PNG transparent conseillé)", "file", "",
                file_filter="Images (*.png *.jpg *.jpeg)"),
          Param("signer", "Nom du signataire", default=""),
          Param("add_date", "Ajouter la date", "bool", True),
          Param("page", "Page (0 = dernière)", "int", 0, minimum=0),
          Param("position", "Position", "choice", "Bas droite", choices=POSITIONS),
          Param("width", "Largeur (pt)", "float", 150, minimum=20),
          Param("x", "X personnalisé (pt)", "float", 50, minimum=0, visible_when=CUSTOM_POSITION),
          Param("y", "Y personnalisé (pt)", "float", 50, minimum=0, visible_when=CUSTOM_POSITION),
      ])
def sign_visual(ctx, inputs, image, signer, add_date, page, position, width, x, y):
    if not image and not signer:
        raise ToolError(tr("Indiquez une image de signature et/ou le nom du signataire."))
    src = inputs[0]
    with open_pdf(src) as doc:
        if page > doc.page_count:
            raise ToolError(tr("Le document n'a que {page_count} pages.", page_count=doc.page_count))
        p = doc[(page or doc.page_count) - 1]
        label_lines = []
        if signer:
            label_lines.append(tr("Signé par {name}", name=signer))
        if add_date:
            now = datetime.now()
            label_lines.append(tr("le {date} à {time}", date=f"{now:%d/%m/%Y}", time=f"{now:%H:%M}"))
        label = "\n".join(label_lines)
        label_h = 11 * 1.2 * len(label_lines)
        img_h = 0.0
        if image:
            picture = load_image(image)
            img_h = width * picture.ratio
        top_left = anchor_point(p.rect, position, width, img_h + label_h, 36, x, y)
        if image:
            place_image(p, picture, "Personnalisée", width, top_left.x, top_left.y)
        if label:
            TextPen(label, 9, color=(0.15, 0.15, 0.4)).write(
                p, pymupdf.Point(top_left.x, top_left.y + img_h), label)
        return [save_pdf(doc, ctx.output_path(src, "signe"))]


@tool("sign_digital", "Signature numérique (certificat)", SECURITY,
      "Signe cryptographiquement le PDF (PAdES) avec votre certificat .p12/.pfx. "
      "Toute modification ultérieure du document invalidera la signature.",
      params=[
          Param("certificate", "Certificat (.p12 / .pfx)", "file", "", required=True,
                file_filter="Certificats (*.p12 *.pfx)"),
          Param("passphrase", "Mot de passe du certificat", "password", ""),
          Param("reason", "Motif", default="Approbation du document"),
          Param("location", "Lieu", default=""),
          Param("field_name", "Nom du champ de signature", default="Signature1"),
      ])
def sign_digital(ctx, inputs, certificate, passphrase, reason, location, field_name):
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import signers

    src = inputs[0]
    with open_pdf(src, need=None) as doc:
        if doc.is_encrypted or (doc.permissions != -4 and not doc.permissions & pymupdf.PDF_PERM_ANNOTATE):
            raise ToolError(tr("Ce document est chiffré ou restreint : déverrouillez-le avant de le signer."))
        if doc.is_repaired:
            raise ToolError(tr("Ce document est endommagé : réparez-le (par ex. avec « Supprimer les objets "
                               "inutilisés ») avant de le signer."))
        # Un champ déjà signé ne peut pas resservir : « Signature1 » devient « Signature2 », etc.
        signed = {w.field_name for p in doc for w in p.widgets(types=[pymupdf.PDF_WIDGET_TYPE_SIGNATURE]) if w.is_signed}
    field_name = field_name.strip() or "Signature1"
    if field_name in signed:
        base = field_name.rstrip("0123456789")
        field_name = next(n for k in itertools.count(2) if (n := f"{base}{k}") not in signed)
    try:
        signer = signers.SimpleSigner.load_pkcs12(pfx_file=certificate,
                                                  passphrase=passphrase.encode() if passphrase else None)
    except Exception as exc:
        raise ToolError(tr("Certificat illisible ou mot de passe incorrect : {exc}", exc=exc)) from None
    if signer is None:
        raise ToolError(tr("Certificat illisible ou mot de passe incorrect."))
    target = ctx.output_path(src, "signe_numerique")
    ctx.progress(0.3, tr("Calcul de la signature…"))
    try:
        with open(src, "rb") as inf:
            writer = IncrementalPdfFileWriter(inf, strict=False)
            meta = signers.PdfSignatureMetadata(field_name=field_name,
                                                reason=reason or None, location=location or None)
            with open(target, "wb") as outf:
                signers.sign_pdf(writer, meta, signer=signer, output=outf)
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise ToolError(tr("Échec de la signature : {exc}", exc=exc)) from None
    return [target]


def verify_signatures(path: Path) -> list[dict]:
    import logging

    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.diff_analysis import ModificationLevel
    from pyhanko.sign.validation.status import SignatureCoverageLevel
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext

    logging.getLogger("pyhanko").setLevel(logging.CRITICAL)
    logging.getLogger("pyhanko_certvalidator").setLevel(logging.CRITICAL)
    results = []
    f = None  # refermé ci-dessous en cas d'erreur, sinon par le « with f » qui suit
    try:
        f = open(path, "rb")
        reader = PdfFileReader(f, strict=False)
        signatures = list(reader.embedded_signatures)
    except Exception as exc:
        if f:
            f.close()  # sinon le fichier reste verrouillé sous Windows
        raise ToolError(tr("Impossible d'analyser {name} : fichier endommagé ou chiffré ({exc}).",
                           name=Path(path).name, exc=exc)) from exc
    with f:
        for sig in signatures:
            try:
                status = validate_pdf_signature(sig, ValidationContext(allow_fetching=False))
                cert = status.signing_cert
                cryptographic_ok = bool(status.intact and status.valid)
                # Une signature mathématiquement valide ne suffit pas : il faut vérifier ce qui a été
                # ajouté au fichier APRÈS la signature (mises à jour incrémentales).
                level = status.modification_level
                covers_all = status.coverage == SignatureCoverageLevel.ENTIRE_FILE
                harmless = level in (ModificationLevel.NONE, ModificationLevel.LTA_UPDATES)
                unmodified = covers_all or (harmless and status.docmdp_ok is not False)
                if covers_all:
                    modif = tr("aucune")
                elif harmless:
                    modif = tr("aucune modification du contenu (mises à jour techniques uniquement)")
                elif level == ModificationLevel.FORM_FILLING:
                    modif = tr("remplissage de formulaire après signature")
                elif level == ModificationLevel.ANNOTATIONS:
                    modif = tr("annotations ajoutées après signature")
                else:
                    modif = tr("CONTENU MODIFIÉ APRÈS SIGNATURE")
                results.append({
                    "champ": sig.field_name,
                    "signataire": cert.subject.human_friendly if cert else "?",
                    "emetteur": cert.issuer.human_friendly if cert else "?",
                    "date_signature": str(status.signer_reported_dt or ""),
                    "signature_cryptographique_ok": cryptographic_ok,
                    "modifications_apres_signature": modif,
                    "integrite_ok": cryptographic_ok and unmodified,
                    "couvre_tout_le_document": str(status.coverage.name),
                    "certificat_de_confiance": bool(status.trusted),
                    "resume": status.summary(),
                })
            except Exception as exc:
                results.append({"champ": sig.field_name, "integrite_ok": False, "erreur": str(exc)})
    return results


@tool("verify_signature", "Vérifier les signatures", SECURITY,
      "Contrôle l'intégrité des signatures numériques et produit un rapport (.txt et .json). "
      "La chaîne de confiance est vérifiée hors ligne (aucune révocation en ligne).")
def verify_signature(ctx, inputs):
    src = inputs[0]
    results = verify_signatures(src)
    lines = [tr("Rapport de vérification : {name}", name=src.name),
             tr("Date : {date}", date=f"{datetime.now():%d/%m/%Y %H:%M}"), ""]
    if not results:
        lines.append(tr("Aucune signature numérique trouvée dans ce document."))
    for r in results:
        lines.append(tr("• Champ : {field}", field=r.get("champ")))
        if "erreur" in r:
            lines.append("  " + tr("✗ Erreur de validation : {message}", message=r["erreur"]))
            continue
        integrity = (tr("✓ document non modifié depuis la signature") if r["integrite_ok"]
                     else tr("✗ SIGNATURE INVALIDE OU DOCUMENT MODIFIÉ"))
        signature = tr("✓ cryptographiquement valide") if r["signature_cryptographique_ok"] else tr("✗ invalide")
        trust = (tr("✓ certificat reconnu") if r["certificat_de_confiance"]
                 else tr("⚠ certificat non reconnu (auto-signé ou autorité inconnue)"))
        lines += ["  " + line for line in (
            tr("Signataire : {value}", value=r["signataire"]),
            tr("Émetteur : {value}", value=r["emetteur"]),
            tr("Date : {date}", date=r["date_signature"]),
            tr("Intégrité : {value}", value=integrity),
            tr("Signature : {value}", value=signature),
            tr("Modifié après signature : {value}", value=r["modifications_apres_signature"]),
            tr("Couverture : {value}", value=r["couvre_tout_le_document"]),
            tr("Confiance : {value}", value=trust),
        )] + [""]
    report = ctx.output_path(src, "verification", ".txt")
    report.write_text("\n".join(lines), encoding="utf-8")
    json_path = report.with_suffix(".json")
    json_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    ok = sum(1 for r in results if r.get("integrite_ok"))
    ctx.progress(1.0, tr("{n} signature(s), {ok} intègre(s)", n=len(results), ok=ok))
    return [report, json_path]
