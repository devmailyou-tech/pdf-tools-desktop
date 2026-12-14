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


def _parse_value(raw: str):
    low = raw.lower()
    if low in ("true", "oui", "yes"):
        return True
    if low in ("false", "non", "no"):
        return False
    return raw


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pdf-tools-cli", description="PDF Tools Desktop — ligne de commande")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="liste les outils disponibles")
    info = sub.add_parser("info", help="détaille les paramètres d'un outil")
    info.add_argument("tool")
    run = sub.add_parser("run", help="exécute un outil")
    run.add_argument("tool")
    run.add_argument("files", nargs="*", type=Path)
    run.add_argument("-o", "--output", type=Path, default=Path.cwd())
    run.add_argument("-p", "--param", action="append", default=[], metavar="NOM=VALEUR")
    args = parser.parse_args(argv)

    try:
        if args.command == "list":
            for category, tools in registry.by_category().items():
                print(f"\n{category}")
                for t in tools:
                    print(f"  {t.id:<20} {t.name}")
            return 0
        tool = registry.get(args.tool)
        if args.command == "info":
            print(f"{tool.name} ({tool.id}) — {tool.category}\n{tool.description}\n")
            print(f"Entrées : {', '.join(tool.accepts)} ({'plusieurs fichiers traités ensemble' if tool.input_mode == 'multi' else 'traitement par lots'})")
            for p in tool.params:
                extra = f" choix: {' | '.join(p.choices)}" if p.choices else ""
                print(f"  {p.name:<20} {p.kind:<8} défaut={p.default!r}{extra}\n      {p.label}")
            return 0
        params = {}
        for item in args.param:
            if "=" not in item:
                parser.error(f"paramètre invalide : {item} (attendu NOM=VALEUR)")
            key, value = item.split("=", 1)
            params[key] = _parse_value(value)
        from .core.tool import ToolContext

        def progress(fraction, message):
            print(f"\r[{fraction * 100:5.1f} %] {message[:70]:<70}", end="", file=sys.stderr, flush=True)

        ctx = ToolContext(args.output, progress=progress)
        outputs = tool.run(args.files, args.output, params, ctx)
        print(file=sys.stderr)
        for warning in ctx.warnings:
            print(f"Avertissement : {warning}", file=sys.stderr)
        for path in outputs:
            print(path)
        return 0
    except ToolError as exc:
        print(f"\nErreur : {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
