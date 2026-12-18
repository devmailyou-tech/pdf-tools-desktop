"""Textes à traduire de l'application, et contrôle des fichiers de traduction.

    python packaging/i18n_keys.py            liste les textes sans traduction, par langue
    python packaging/i18n_keys.py --json     écrit les textes manquants (valeur vide) dans locales/<code>.json

Sources : chaque appel `tr("…")` du code, et les textes déclarés dans les outils (noms, descriptions,
catégories, libellés, aides, choix) ou dans les constantes d'interface traduites à l'affichage.
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "pdf_tools"
sys.path.insert(0, str(ROOT))


def code_keys() -> list[str]:
    keys = []
    for path in sorted(PACKAGE.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "tr" and node.args
                    and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                keys.append(node.args[0].value)
    return keys


def declared_keys() -> list[str]:
    """Textes conservés en français dans le code et traduits au moment de l'affichage."""
    from pdf_tools.core import registry
    from pdf_tools.core.fonts import FONT_FAMILIES
    from pdf_tools.core.tool import CATEGORIES
    from pdf_tools.ui import editor, library_page, main_window, viewer

    keys = [*CATEGORIES, "Tous", "LibreOffice ou Microsoft Office", *FONT_FAMILIES]
    for tool in registry.all():
        keys += [tool.name, tool.description]
        for p in tool.params:
            keys += [p.label, p.help, *p.choices, p.file_filter]
    keys += [label for _, label, _ in main_window.NAV] + list(main_window.STATUSES.values())
    keys += ["Date", "Outil", "Statut", "Entrées", "Résultats", "Durée"]
    keys += ["Ouvrir un PDF…", "Importer des PDF…", "Importer un dossier…", "Créer un PDF vierge…",
             "Modifier un PDF…", "Exporter le catalogue…", "Importer un catalogue…",
             "Vérifier les fichiers introuvables", "Choisir l'éditeur PDF…", "Quitter"]
    keys += [label for label, _ in library_page.COLUMNS if label] + [m[0] for m in library_page.MODES.values()]
    keys += ["Trier : nom", "Trier : récemment ouverts", "Trier : date d'ajout", "Trier : taille",
             "Trier : nombre de pages"]
    keys += ["{size} " + unit for unit in ("o", "Ko", "Mo", "Go")]
    keys += [z for z in viewer.ZOOMS if not z[0].isdigit()]
    keys += [text for _, label, tip in editor.TOOLS for text in (label, tip)]
    return keys


def all_keys() -> list[str]:
    seen = dict.fromkeys(k for k in code_keys() + declared_keys() if k and any(c.isalpha() for c in k))
    return list(seen)


def check(code: str) -> tuple[list[str], list[str], list[str]]:
    """(manquants, inutilisés, champs {…} différents) pour une langue."""
    import string

    catalog = json.loads((PACKAGE / "locales" / f"{code}.json").read_text(encoding="utf-8"))
    keys = all_keys()
    missing = [k for k in keys if not catalog.get(k)]
    unused = [k for k in catalog if k not in keys]

    def fields(text):
        return sorted(f for _, f, _, _ in string.Formatter().parse(text) if f)

    bad = [k for k, v in catalog.items() if v and fields(k) != fields(v)]
    return missing, unused, bad


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    from pdf_tools.i18n import DEFAULT, LANGUAGES

    for lang in (c for c in LANGUAGES if c != DEFAULT):
        path = PACKAGE / "locales" / f"{lang}.json"
        if "--json" in sys.argv:
            catalog = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            merged = {k: catalog.get(k, "") for k in all_keys()}
            path.parent.mkdir(exist_ok=True)
            path.write_text(json.dumps(merged, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        missing, unused, bad = check(lang)
        print(f"{lang} : {len(missing)} manquant(s), {len(unused)} inutilisé(s), {len(bad)} champ(s) différent(s)")
        for k in missing[:20] + bad:
            print("   ", repr(k))
