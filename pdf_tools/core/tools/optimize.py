"""D. Optimiser : compression, optimisation des images, réduction de résolution, nettoyage."""
from __future__ import annotations

import pymupdf

from ..pdfio import open_pdf
from ..tool import OPTIMIZE, Param, ToolError, tool
from ...i18n import number, tr

LEVELS = {
    # niveau : (seuil DPI, DPI cible, qualité JPEG)
    "Faible (qualité maximale)": (300, 200, 90),
    "Recommandée": (200, 150, 75),
    "Extrême (taille minimale)": (120, 96, 55),
}


def _save_optimized(doc: pymupdf.Document, target) -> None:
    doc.save(str(target), garbage=4, deflate=True, deflate_images=True, deflate_fonts=True,
             clean=True, use_objstms=1)


def _report(ctx, before: int, after_path) -> None:
    after = after_path.stat().st_size
    change = 100 * (after / before - 1) if before else 0
    ctx.progress(1.0, f"{_size(before)} → {_size(after)} ({change:+.0f} %)".replace("-", "−"))


def _size(octets: int) -> str:
    ko = octets / 1024
    if ko >= 1024:
        return tr("{size} Mo", size=number(ko / 1024))
    return tr("{size} Ko", size=number(ko, 0 if ko >= 10 else 1))


@tool("compress", "Compresser le PDF", OPTIMIZE,
      "Réduit la taille du fichier : recompression des images, sous-ensembles de polices, nettoyage des objets.",
      params=[
          Param("level", "Niveau de compression", "choice", "Recommandée", choices=tuple(LEVELS)),
          Param("grayscale", "Convertir les images en niveaux de gris", "bool", False),
      ])
def compress(ctx, inputs, level, grayscale):
    src = inputs[0]
    threshold, target_dpi, quality = LEVELS[level]
    before = src.stat().st_size
    with open_pdf(src) as doc:
        ctx.progress(0.2, tr("Recompression des images…"))
        doc.rewrite_images(dpi_threshold=threshold, dpi_target=target_dpi, quality=quality,
                           set_to_gray=grayscale)
        ctx.progress(0.6, tr("Optimisation des polices…"))
        try:
            doc.subset_fonts()
        except Exception:
            pass  # certaines polices ne peuvent pas être réduites ; ce n'est pas bloquant
        target = ctx.output_path(src, "compresse")
        _save_optimized(doc, target)
    if target.stat().st_size >= before:
        # Le fichier était déjà optimisé : on garde l'original plutôt qu'un fichier plus gros.
        target.write_bytes(src.read_bytes())
        ctx.progress(1.0, tr("Le document était déjà optimisé ; aucune réduction possible."))
    else:
        _report(ctx, before, target)
    return [target]


@tool("optimize_images", "Optimiser / réduire la résolution des images", OPTIMIZE,
      "Rééchantillonne les images au-delà d'une résolution donnée et ajuste la qualité JPEG.",
      params=[
          Param("dpi", "Résolution cible (DPI)", "int", 150, minimum=36, maximum=600),
          Param("quality", "Qualité JPEG", "int", 80, minimum=10, maximum=100),
          Param("grayscale", "Niveaux de gris", "bool", False),
      ])
def optimize_images(ctx, inputs, dpi, quality, grayscale):
    src = inputs[0]
    before = src.stat().st_size
    with open_pdf(src) as doc:
        ctx.progress(0.3, tr("Traitement des images…"))
        doc.rewrite_images(dpi_threshold=dpi + 1, dpi_target=dpi, quality=quality, set_to_gray=grayscale)
        target = ctx.output_path(src, f"images_{dpi}dpi")
        _save_optimized(doc, target)
    _report(ctx, before, target)
    return [target]


@tool("clean_pdf", "Supprimer les objets inutilisés", OPTIMIZE,
      "Nettoie la structure : objets orphelins, doublons, flux non compressés. Le contenu visible est inchangé.",
      params=[
          Param("remove_annotations", "Supprimer aussi les annotations", "bool", False),
          Param("remove_links", "Supprimer aussi les liens", "bool", False),
          Param("remove_attachments", "Supprimer les pièces jointes", "bool", False),
      ])
def clean_pdf(ctx, inputs, remove_annotations, remove_links, remove_attachments):
    src = inputs[0]
    before = src.stat().st_size
    with open_pdf(src) as doc:
        for page in doc:
            if remove_annotations:
                for annot in list(page.annots()):
                    page.delete_annot(annot)
            if remove_links:
                for link in page.get_links():
                    page.delete_link(link)
        if remove_attachments:
            for name in doc.embfile_names():
                doc.embfile_del(name)
        target = ctx.output_path(src, "nettoye")
        _save_optimized(doc, target)
    _report(ctx, before, target)
    return [target]


@tool("linearize", "Optimiser pour l'affichage web", OPTIMIZE,
      "Linéarise le PDF (« Fast Web View ») : la première page s'affiche avant la fin du téléchargement.")
def linearize(ctx, inputs):
    import pikepdf

    src = inputs[0]
    target = ctx.output_path(src, "web")
    from ..pdfio import open_pike

    with open_pike(src) as pdf:
        if pdf.is_encrypted:
            raise ToolError(tr("{name} est protégé : déverrouillez-le d'abord.", name=src.name))
        pdf.save(target, linearize=True, compress_streams=True,
                 object_stream_mode=pikepdf.ObjectStreamMode.generate)
    return [target]
