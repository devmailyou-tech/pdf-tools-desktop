"""Langue de l'interface : français (langue source), anglais et arabe.

Les textes sont écrits en français dans le code et passés à `tr` au moment de l'affichage :
    tr("Fichier introuvable : {path}", path=path)
Les traductions sont dans `locales/<code>.json` (texte français -> texte traduit). Un texte sans traduction
reste en français. Les valeurs internes (choix des outils, réglages, noms de catégories) ne sont jamais
traduites elles-mêmes : seul leur affichage l'est.
"""
from __future__ import annotations

import json
from pathlib import Path

LANGUAGES = {"fr": "Français", "en": "English", "ar": "العربية"}
RIGHT_TO_LEFT = {"ar"}
DECIMAL_POINT = {"fr": ",", "en": ".", "ar": ","}
DEFAULT = "fr"
LOCALES = Path(__file__).with_name("locales")

_current = DEFAULT
_catalog: dict[str, str] = {}


def tr(text: str, /, **values) -> str:
    """Texte traduit dans la langue courante ; `values` remplit ses champs {nom}."""
    translated = _catalog.get(text) or text
    if not values:
        return translated
    try:
        return translated.format(**values)
    except (KeyError, IndexError, ValueError):  # traduction défectueuse : le texte d'origine reste lisible
        return text.format(**values)


def number(value: float, decimals: int = 1) -> str:
    """« 1,5 » en français, « 1.5 » en anglais."""
    return f"{value:.{decimals}f}".replace(".", DECIMAL_POINT.get(_current, "."))


def load_catalog(code: str) -> dict[str, str]:
    if code == DEFAULT:
        return {}
    return json.loads((LOCALES / f"{code}.json").read_text(encoding="utf-8"))


def set_language(code: str) -> str:
    """Change la langue (code inconnu : français). Renvoie le code retenu."""
    global _current, _catalog
    code = code if code in LANGUAGES else DEFAULT
    try:
        catalog = load_catalog(code)
    except (OSError, ValueError):
        code, catalog = DEFAULT, {}
    _current, _catalog = code, catalog
    return code


def language() -> str:
    return _current


def is_right_to_left() -> bool:
    return _current in RIGHT_TO_LEFT


def _setting_file() -> Path:
    from .config import app_data_dir
    return app_data_dir() / "language"


def saved_language() -> str | None:
    """Langue choisie par l'utilisateur, ou None s'il n'en a jamais choisi."""
    try:
        code = _setting_file().read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return code if code in LANGUAGES else None


def save_language(code: str) -> None:
    _setting_file().write_text(code, encoding="utf-8")


def preferred_language(system_locale: str = "") -> str:
    """Langue enregistrée, sinon celle du système si elle est proposée, sinon le français."""
    system = system_locale.split("_")[0].split("-")[0].lower()
    return saved_language() or (system if system in LANGUAGES else DEFAULT)
