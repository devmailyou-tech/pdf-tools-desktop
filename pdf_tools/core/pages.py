"""Analyse des plages de pages saisies par l'utilisateur (numérotation à partir de 1)."""
from __future__ import annotations

from .tool import ToolError
from ..i18n import tr


def parse_pages(spec: str | None, page_count: int, *, allow_duplicates: bool = False) -> list[int]:
    """Convertit « 1-3, 5, 8- » en indices 0-based.

    Syntaxe acceptée :
      - vide ou « all » / « tout » : toutes les pages
      - « 5 » : une page ; « 2-4 » : plage ; « 7- » : jusqu'à la fin ; « -3 » : du début à 3
      - « last » / « fin » : dernière page ; « odd » / « impair », « even » / « pair »
    L'ordre saisi est conservé (utile pour réorganiser).
    """
    if page_count <= 0:
        return []
    text = (spec or "").strip().lower()
    if text in ("", "all", "tout", "toutes", "*"):
        return list(range(page_count))

    result: list[int] = []
    for raw in text.replace(";", ",").split(","):
        part = raw.strip().replace(" ", "")
        if not part:
            continue
        if part in ("odd", "impair", "impaires"):
            result.extend(range(0, page_count, 2))
            continue
        if part in ("even", "pair", "paires"):
            result.extend(range(1, page_count, 2))
            continue
        part = part.replace("last", str(page_count)).replace("fin", str(page_count))
        if "-" in part:
            start_s, end_s = part.split("-", 1)
            start = _to_int(start_s, part) if start_s else 1
            end = _to_int(end_s, part) if end_s else page_count
            _check(start, page_count, part)
            _check(end, page_count, part)
            step = 1 if end >= start else -1
            result.extend(i - 1 for i in range(start, end + step, step))
        else:
            n = _to_int(part, part)
            _check(n, page_count, part)
            result.append(n - 1)

    if not allow_duplicates:
        seen: set[int] = set()
        result = [i for i in result if not (i in seen or seen.add(i))]
    if not result:
        raise ToolError(tr("Aucune page sélectionnée par « {spec} ».", spec=spec))
    return result


def _to_int(value: str, part: str) -> int:
    try:
        return int(value)
    except ValueError:
        raise ToolError(tr("Plage de pages invalide : « {part} ».", part=part)) from None


def _check(n: int, page_count: int, part: str) -> None:
    if not 1 <= n <= page_count:
        raise ToolError(tr("Page {n} hors limites dans « {part} » (le document a {page_count} pages).",
                           n=n, part=part, page_count=page_count))
