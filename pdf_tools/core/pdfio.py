"""Ouverture/enregistrement des PDF : messages clairs, réparation, permissions, limites de ressources."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

import pymupdf

from .tool import ToolError
from ..i18n import tr

pymupdf.TOOLS.mupdf_display_errors(False)

# Garde-fous contre l'épuisement de la mémoire (PDF ou images piégés, pages géantes).
MAX_RENDER_PIXELS = 120_000_000      # ≈ 120 Mpx par rendu de page (~360 Mo en RVB)
MAX_IMAGE_PIXELS = 200_000_000       # images importées

# Permissions PDF exigées par les outils
MODIFY = "modify"   # produire une version modifiée du document
COPY = "copy"       # extraire le contenu (texte, images, conversions)


@contextmanager
def open_pdf(path: Path | str, password: str | None = None, *, need: str | None = MODIFY):
    """Ouvre un PDF pour un outil.

    - refuse les fichiers protégés par mot de passe d'ouverture (message explicite) ;
    - reconstruit la structure des fichiers endommagés réparables ;
    - respecte les restrictions du propriétaire (modification/copie) : on ne les contourne pas.
    """
    name = Path(path).name
    try:
        doc = pymupdf.open(str(path))
    except Exception as exc:  # fichier corrompu, vide ou illisible
        raise ToolError(tr("Impossible d'ouvrir {name} : le fichier est vide, endommagé ou n'est pas un PDF.",
                           name=name)) from exc
    try:
        if not doc.is_pdf:
            raise ToolError(tr("{name} n'est pas un PDF valide.", name=name))
        if doc.needs_pass:
            if not password or not doc.authenticate(password):
                raise ToolError(tr("{name} est protégé par mot de passe. Utilisez d'abord l'outil « Déverrouiller le "
                                   "PDF ».", name=name))
        _check_permissions(doc, need, name)
        if doc.is_repaired:
            # Reconstruit une table des objets cohérente à partir de ce que MuPDF a pu récupérer.
            try:
                rebuilt = pymupdf.open("pdf", doc.tobytes(garbage=3))
            except Exception as exc:
                raise ToolError(tr("{name} est trop endommagé pour être réparé.", name=name)) from exc
            doc.close()
            doc = rebuilt
            if doc.page_count == 0:
                raise ToolError(tr("{name} est endommagé : aucune page n'a pu être récupérée.", name=name))
        yield doc
    finally:
        doc.close()


def _check_permissions(doc: pymupdf.Document, need: str | None, name: str) -> None:
    perms = doc.permissions
    if need == MODIFY and not perms & pymupdf.PDF_PERM_MODIFY:
        raise ToolError(tr("{name} est protégé contre la modification par son propriétaire. Utilisez « Déverrouiller "
                           "le PDF » avec le mot de passe propriétaire.", name=name))
    if need == COPY and not perms & pymupdf.PDF_PERM_COPY:
        raise ToolError(tr("{name} interdit l'extraction de son contenu (restriction du propriétaire). Utilisez « "
                           "Déverrouiller le PDF » avec le mot de passe propriétaire.", name=name))


@contextmanager
def open_pike(path: Path | str, password: str = ""):
    """Ouverture via pikepdf avec erreurs traduites."""
    import pikepdf

    name = Path(path).name
    try:
        pdf = pikepdf.open(path, password=password or "")
    except pikepdf.PasswordError:
        raise ToolError(tr("Mot de passe incorrect.") if password else
                        tr("{name} est protégé par mot de passe.", name=name)) from None
    except Exception as exc:
        raise ToolError(tr("Impossible d'ouvrir {name} : le fichier est vide, endommagé ou n'est pas un PDF.",
                           name=name)) from exc
    try:
        yield pdf
    finally:
        pdf.close()


def save_pdf(doc: pymupdf.Document, path: Path, *, compact: bool = True) -> Path:
    if doc.page_count == 0:
        raise ToolError(tr("Le document résultant ne contient aucune page."))
    if compact:
        doc.save(str(path), garbage=3, deflate=True)
    else:
        doc.save(str(path))
    return path


def safe_dpi(page: pymupdf.Page, dpi: float, max_pixels: int = MAX_RENDER_PIXELS) -> float:
    """Réduit la résolution demandée si le rendu dépasserait `max_pixels` (pages géantes)."""
    w, h = page.rect.width * dpi / 72, page.rect.height * dpi / 72
    if w * h <= max_pixels:
        return dpi
    return max(1.0, dpi * (max_pixels / (w * h)) ** 0.5)


def render_page(page: pymupdf.Page, dpi: float, **kwargs) -> pymupdf.Pixmap:
    return page.get_pixmap(dpi=int(safe_dpi(page, dpi)), **kwargs)


def check_image_size(path: Path) -> None:
    """Rejette les images démesurées (« bombes de décompression ») sans les décoder."""
    from PIL import Image

    try:
        with Image.open(path) as im:
            w, h = im.size
    except Image.DecompressionBombError:
        raise ToolError(tr("{name} est trop grande (image démesurée refusée par sécurité).", name=Path(path).name)) from None
    except Exception as exc:
        raise ToolError(tr("Image illisible : {name}", name=Path(path).name)) from exc
    if w * h > MAX_IMAGE_PIXELS:
        raise ToolError(tr("{name} est trop grande ({w}×{h} px, maximum {v} Mpx).",
                           name=Path(path).name, w=w, h=h, v=MAX_IMAGE_PIXELS // 1_000_000))


def hex_to_rgb(value: str | None, default=(0, 0, 0)) -> tuple[float, float, float]:
    """« #RRGGBB » -> (r, g, b) entre 0 et 1."""
    if not value:
        return default
    v = value.strip().lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    try:
        return tuple(int(v[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        raise ToolError(tr("Couleur invalide : {value}", value=value)) from None
