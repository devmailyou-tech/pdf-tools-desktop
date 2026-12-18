"""Interface en ligne de commande : automatisation et traitements par lots.

Exemples :
    pdf-tools-cli list
    pdf-tools-cli info compress
    pdf-tools-cli run merge a.pdf b.pdf -o sortie --param output_name=dossier
    pdf-tools-cli run compress *.pdf -o compresses --param level=Recommandée
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .core import ToolError, registry
from .i18n import DEFAULT, saved_language, set_language, tr


def _parse_value(raw: str):
    low = raw.lower()
    if low in ("true", "oui", "yes"):
        return True
    if low in ("false", "non", "no"):
        return False
    return raw


def main(argv: list[str] | None = None) -> int:
    if argv is None:  # lancé depuis la ligne de commande : langue choisie dans l'application
        set_language(saved_language() or DEFAULT)
    parser = argparse.ArgumentParser(prog="pdf-tools-cli", description=tr("PDF Tools Desktop — ligne de commande"))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help=tr("liste les outils disponibles"))
    info = sub.add_parser("info", help=tr("détaille les paramètres d'un outil"))
    info.add_argument("tool")
    run = sub.add_parser("run", help=tr("exécute un outil"))
    run.add_argument("tool")
    run.add_argument("files", nargs="*", type=Path)
    run.add_argument("-o", "--output", type=Path, default=Path.cwd())
    run.add_argument("-p", "--param", action="append", default=[], metavar="NOM=VALEUR")
    args = parser.parse_args(argv)

    try:
        if args.command == "list":
            for category, tools in registry.by_category().items():
                print(f"\n{tr(category)}")
                for t in tools:
                    print(f"  {t.id:<20} {tr(t.name)}")
            return 0
        tool = registry.get(args.tool)
        if args.command == "info":
            print(f"{tr(tool.name)} ({tool.id}) — {tr(tool.category)}\n{tr(tool.description)}\n")
            mode = tr("plusieurs fichiers traités ensemble") if tool.input_mode == "multi" else tr("traitement par lots")
            print(tr("Entrées : {formats} ({mode})", formats=", ".join(tool.accepts), mode=mode))
            for p in tool.params:  # les valeurs des choix restent celles à taper : elles ne sont pas traduites
                extra = " " + tr("choix : {values}", values=" | ".join(p.choices)) if p.choices else ""
                default = tr("défaut={value}", value=repr(p.default))
                print(f"  {p.name:<20} {p.kind:<8} {default}{extra}\n      {tr(p.label)}")
            return 0
        params = {}
        for item in args.param:
            if "=" not in item:
                parser.error(tr("paramètre invalide : {item} (attendu NOM=VALEUR)", item=item))
            key, value = item.split("=", 1)
            params[key] = _parse_value(value)
        from .core.tool import ToolContext

        def progress(fraction, message):
            print(f"\r[{fraction * 100:5.1f} %] {message[:70]:<70}", end="", file=sys.stderr, flush=True)

        ctx = ToolContext(args.output, progress=progress)
        outputs = tool.run(args.files, args.output, params, ctx)
        print(file=sys.stderr)
        for warning in ctx.warnings:
            print(tr("Avertissement : {message}", message=warning), file=sys.stderr)
        for path in outputs:
            print(path)
        return 0
    except ToolError as exc:
        print("\n" + tr("Erreur : {message}", message=exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
