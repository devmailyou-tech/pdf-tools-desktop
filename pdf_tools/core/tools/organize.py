"""A. Organiser : fusion, division, suppression, extraction, réorganisation, rotation, duplication."""
from __future__ import annotations

from pathlib import Path

import pymupdf

from ..pages import parse_pages
from ..pdfio import open_pdf, save_pdf
from ..tool import ORGANIZE, Param, ToolError, tool
from ...i18n import tr

PAGES_HELP = "Ex. : 1-3, 5, 8-  (vide = toutes ; « pair », « impair », « fin » acceptés)"

REQUIRED_PAGES_HELP = "Ex. : 1-3, 5, 8-  (« pair », « impair », « fin » acceptés)"


@tool("merge", "Fusionner des PDF", ORGANIZE,
      "Combine plusieurs PDF en un seul document, dans l'ordre de la liste.",
      input_mode="multi", min_inputs=2,
      params=[Param("output_name", "Nom du fichier fusionné", default="fusion")])
def merge(ctx, inputs, output_name):
    out = pymupdf.open()
    toc: list[list] = []
    for i, path in enumerate(inputs):
        ctx.step(i, len(inputs), tr("Ajout de {name}", name=path.name))
        with open_pdf(path) as src:
            offset = out.page_count
            toc += [[level, title, page + offset if page > 0 else -1] for level, title, page in src.get_toc()]
            out.insert_pdf(src)
    if toc:
        out.set_toc(toc)  # insert_pdf ne reprend pas les signets
    target = ctx.named_output(output_name, "fusion")
    save_pdf(out, target)
    out.close()
    return [target]


@tool("split", "Diviser un PDF", ORGANIZE,
      "Découpe un PDF en plusieurs fichiers : par plages, toutes les N pages ou page par page.",
      params=[
          Param("mode", "Mode", "choice", "Toutes les N pages",
                choices=("Toutes les N pages", "Par plages", "Chaque page")),
          Param("every", "N pages par fichier", "int", 1, minimum=1, visible_when=("mode", ("Toutes les N pages",))),
          Param("ranges", "Plages (un fichier par groupe, séparés par « | »)", default="1-2 | 3-",
                help="Ex. : 1-3 | 4-6 | 7-  produit 3 fichiers", visible_when=("mode", ("Par plages",))),
      ])
def split(ctx, inputs, mode, every, ranges):
    src_path = inputs[0]
    outputs: list[Path] = []
    with open_pdf(src_path) as src:
        n = src.page_count
        if mode == "Chaque page":
            groups = [[i] for i in range(n)]
        elif mode == "Toutes les N pages":
            groups = [list(range(i, min(i + every, n))) for i in range(0, n, every)]
        else:
            groups = [parse_pages(g, n) for g in ranges.split("|") if g.strip()]
            if not groups:
                raise ToolError(tr("Indiquez au moins une plage."))
        for gi, pages in enumerate(groups, 1):
            ctx.step(gi - 1, len(groups), tr("Création de la partie {gi}/{n}", gi=gi, n=len(groups)))
            part = pymupdf.open()
            for p in pages:
                part.insert_pdf(src, from_page=p, to_page=p)
            label = f"p{pages[0] + 1}" if len(pages) == 1 else f"p{pages[0] + 1}-{pages[-1] + 1}"
            target = ctx.output_path(src_path, f"partie{gi}_{label}")
            outputs.append(save_pdf(part, target))
            part.close()
    return outputs


def _select(ctx, path, pages_spec, *, keep: bool, suffix: str, allow_duplicates=False):
    with open_pdf(path) as doc:
        chosen = parse_pages(pages_spec, doc.page_count, allow_duplicates=allow_duplicates)
        if keep:
            keep_list = chosen
        else:
            removed = set(chosen)
            keep_list = [i for i in range(doc.page_count) if i not in removed]
            if not keep_list:
                raise ToolError(tr("Impossible de supprimer toutes les pages du document."))
        ctx.progress(0.5, tr("Réorganisation des pages"))
        doc.select(keep_list)
        target = ctx.output_path(path, suffix)
        return [save_pdf(doc, target)]


@tool("remove_pages", "Supprimer des pages", ORGANIZE, "Retire les pages indiquées.",
      params=[Param("pages", "Pages à supprimer", "pages", "", required=True, help=REQUIRED_PAGES_HELP)])
def remove_pages(ctx, inputs, pages):
    return _select(ctx, inputs[0], pages, keep=False, suffix="pages_supprimees")


@tool("extract_pages", "Extraire des pages", ORGANIZE,
      "Crée un nouveau PDF contenant uniquement les pages choisies (un seul fichier ou un fichier par page).",
      params=[
          Param("pages", "Pages à extraire", "pages", "", required=True, help=REQUIRED_PAGES_HELP),
          Param("separate", "Un fichier par page", "bool", False),
      ])
def extract_pages(ctx, inputs, pages, separate):
    if not separate:
        return _select(ctx, inputs[0], pages, keep=True, suffix="extrait")
    outputs = []
    with open_pdf(inputs[0]) as src:
        chosen = parse_pages(pages, src.page_count)
        for i, p in enumerate(chosen):
            ctx.step(i, len(chosen), tr("Page {v}", v=p + 1))
            one = pymupdf.open()
            one.insert_pdf(src, from_page=p, to_page=p)
            outputs.append(save_pdf(one, ctx.output_path(inputs[0], f"page{p + 1}")))
            one.close()
    return outputs


@tool("organize", "Réorganiser les pages", ORGANIZE,
      "Définit un nouvel ordre des pages. Les pages non citées sont retirées ; une page citée deux fois est dupliquée.",
      params=[
          Param("order", "Nouvel ordre", "pages", "", required=True, help="Ex. : 3, 1, 2, 4-  ou  fin-1 pour inverser"),
      ])
def organize(ctx, inputs, order):
    return _select(ctx, inputs[0], order, keep=True, suffix="reorganise", allow_duplicates=True)


@tool("reverse", "Inverser l'ordre des pages", ORGANIZE, "Place la dernière page en premier.")
def reverse(ctx, inputs):
    return _select(ctx, inputs[0], "fin-1", keep=True, suffix="inverse")


@tool("rotate", "Faire pivoter des pages", ORGANIZE, "Tourne les pages choisies de 90°, 180° ou 270°.",
      params=[
          Param("angle", "Angle (sens horaire)", "choice", "90", choices=("90", "180", "270")),
          Param("pages", "Pages", "pages", "", help=PAGES_HELP),
      ])
def rotate(ctx, inputs, angle, pages):
    with open_pdf(inputs[0]) as doc:
        for i in parse_pages(pages, doc.page_count):
            page = doc[i]
            page.set_rotation((page.rotation + int(angle)) % 360)
        return [save_pdf(doc, ctx.output_path(inputs[0], f"rotation{angle}"))]


@tool("duplicate_pages", "Dupliquer des pages", ORGANIZE,
      "Insère des copies des pages choisies juste après l'original.",
      params=[
          Param("pages", "Pages à dupliquer", "pages", "", required=True, help=REQUIRED_PAGES_HELP),
          Param("copies", "Nombre de copies", "int", 1, minimum=1, maximum=100),
      ])
def duplicate_pages(ctx, inputs, pages, copies):
    with open_pdf(inputs[0]) as doc:
        chosen = set(parse_pages(pages, doc.page_count))
        order = []
        for i in range(doc.page_count):
            order.append(i)
            if i in chosen:
                order.extend([i] * copies)
        doc.select(order)
        return [save_pdf(doc, ctx.output_path(inputs[0], "duplique"))]
