"""Polices de l'éditeur : reconnaître celle d'un texte existant et n'incorporer que les caractères utilisés.

Sous Windows, on réutilise les polices installées : un texte en Calibri reste en Calibri après modification.
Ailleurs (ou si une police manque), on se rabat sur les trois familles intégrées à MuPDF.
"""
from __future__ import annotations

import io
import logging
import os
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import pymupdf

# Familles toujours proposées -> familles CSS de MuPDF (repli quand les fichiers ci-dessous sont absents).
FONT_FAMILIES = {"Sans serif": "sans-serif", "Serif": "serif", "Machine à écrire": "monospace"}

# Famille -> fichiers (normal, gras, italique, gras italique) du dossier de polices de Windows.
_FILES = {
    "Sans serif": ("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf"),
    "Serif": ("times.ttf", "timesbd.ttf", "timesi.ttf", "timesbi.ttf"),
    "Machine à écrire": ("cour.ttf", "courbd.ttf", "couri.ttf", "courbi.ttf"),
    "Arial Narrow": ("ARIALN.TTF", "ARIALNB.TTF", "ARIALNI.TTF", "ARIALNBI.TTF"),
    "Bookman Old Style": ("BOOKOS.TTF", "BOOKOSB.TTF", "BOOKOSI.TTF", "BOOKOSBI.TTF"),
    "Calibri": ("calibri.ttf", "calibrib.ttf", "calibrii.ttf", "calibriz.ttf"),
    "Cambria": ("cambria.ttc", "cambriab.ttf", "cambriai.ttf", "cambriaz.ttf"),
    "Candara": ("Candara.ttf", "Candarab.ttf", "Candarai.ttf", "Candaraz.ttf"),
    "Century Gothic": ("GOTHIC.TTF", "GOTHICB.TTF", "GOTHICI.TTF", "GOTHICBI.TTF"),
    "Comic Sans MS": ("comic.ttf", "comicbd.ttf", "comici.ttf", "comicz.ttf"),
    "Consolas": ("consola.ttf", "consolab.ttf", "consolai.ttf", "consolaz.ttf"),
    "Constantia": ("constan.ttf", "constanb.ttf", "constani.ttf", "constanz.ttf"),
    "Corbel": ("corbel.ttf", "corbelb.ttf", "corbeli.ttf", "corbelz.ttf"),
    "Georgia": ("georgia.ttf", "georgiab.ttf", "georgiai.ttf", "georgiaz.ttf"),
    "Palatino Linotype": ("pala.ttf", "palab.ttf", "palai.ttf", "palabi.ttf"),
    "Segoe UI": ("segoeui.ttf", "segoeuib.ttf", "segoeuii.ttf", "segoeuiz.ttf"),
    "Trebuchet MS": ("trebuc.ttf", "trebucbd.ttf", "trebucit.ttf", "trebucbi.ttf"),
    "Verdana": ("verdana.ttf", "verdanab.ttf", "verdanai.ttf", "verdanaz.ttf"),
}
# Noms rencontrés dans les PDF (sans espaces ni ponctuation) qui correspondent à une famille ci-dessus.
_ALIASES = {
    "arial": "Sans serif", "helvetica": "Sans serif", "nimbussans": "Sans serif", "liberationsans": "Sans serif",
    "timesnewroman": "Serif", "times": "Serif", "nimbusroman": "Serif", "liberationserif": "Serif",
    "couriernew": "Machine à écrire", "courier": "Machine à écrire", "nimbusmono": "Machine à écrire",
    "liberationmono": "Machine à écrire", "carlito": "Calibri", "caladea": "Cambria",
    "bookmanoldstyle": "Bookman Old Style", "palatino": "Palatino Linotype", "trebuchet": "Trebuchet MS",
}
_FLAG_ITALIC, _FLAG_SERIF, _FLAG_MONO, _FLAG_BOLD = 2, 4, 8, 16


def _fonts_dir() -> Path:
    return Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"


def _squash(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


@lru_cache(maxsize=None)
def font_file(family: str, bold: bool = False, italic: bool = False) -> Path | None:
    """Fichier de police installé pour cette famille et ce style, ou None."""
    files = _FILES.get(family)
    if not files:
        return None
    path = _fonts_dir() / files[int(bold) + 2 * int(italic)]
    return path if path.is_file() else None


@lru_cache(maxsize=1)
def available_families() -> tuple[str, ...]:
    """Familles proposées : les trois de base, puis celles installées avec leurs quatre styles."""
    extra = [f for f in _FILES if f not in FONT_FAMILIES
             and all(font_file(f, b, i) for b in (False, True) for i in (False, True))]
    return (*FONT_FAMILIES, *sorted(extra))


def match_font(name: str, flags: int = 0) -> tuple[str, bool, bool]:
    """(famille, gras, italique) la plus proche d'une police de PDF, ex. « ABCDEF+Calibri-Bold »."""
    squashed = _squash(re.sub(r"^[A-Z]{6}\+", "", name))
    bold = bool(flags & _FLAG_BOLD) or any(w in squashed for w in ("bold", "black", "heavy"))
    italic = bool(flags & _FLAG_ITALIC) or "italic" in squashed or "oblique" in squashed
    known = {**_ALIASES, **{_squash(f): f for f in available_families()}}
    best = max((k for k in known if squashed.startswith(k)), key=len, default=None)
    family = known[best] if best else None
    if family not in available_families():
        family = ("Machine à écrire" if flags & _FLAG_MONO else "Serif" if flags & _FLAG_SERIF else "Sans serif")
    return family, bold, italic


def _is_simple(char: str) -> bool:
    """Vrai si le caractère s'écrit de gauche à droite sans mise en forme contextuelle (latin, grec, cyrillique)."""
    return ord(char) < 0x590 or 0x1E00 <= ord(char) < 0x2C00 or unicodedata.category(char) == "Sc"


@lru_cache(maxsize=64)
def _probe(path: Path) -> pymupdf.Font:
    return pymupdf.Font(fontfile=str(path))


def can_write(path: Path | None, text: str) -> bool:
    return path is not None and all(_is_simple(c) and _probe(path).has_glyph(ord(c)) for c in text)


def subset_font(path: Path, text: str) -> bytes:
    """Police réduite aux caractères de `text`.

    Au-delà du gain de place (quelques Ko au lieu de ~1 Mo), cela garantit que chaque signe n'a qu'une
    signification : sinon les espaces ressortent en « insécables » à la copie et la recherche échoue.
    """
    from fontTools import subset
    from fontTools.ttLib import TTFont

    logging.getLogger("fontTools.subset").setLevel(logging.ERROR)
    options = subset.Options()
    options.layout_features = []
    options.hinting = False
    options.notdef_outline = True
    options.name_IDs = [1, 2, 4, 6]
    with TTFont(str(path), fontNumber=0, lazy=True) as font:
        subsetter = subset.Subsetter(options)
        subsetter.populate(text=text or " ")
        subsetter.subset(font)
        buffer = io.BytesIO()
        font.save(buffer)
    return buffer.getvalue()
