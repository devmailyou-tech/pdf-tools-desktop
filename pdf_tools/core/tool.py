"""Cadre des outils : chaque fonctionnalité PDF est un `Tool` déclaré dans le registre.

L'interface graphique génère automatiquement les formulaires à partir des `Param`,
ce qui permet d'ajouter un outil sans toucher à l'UI (architecture modulaire).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable
from ..i18n import tr

# Catégories (ordre d'affichage)
ORGANIZE = "Organiser"
EDIT = "Modifier"
CONVERT = "Convertir"
OPTIMIZE = "Optimiser"
SECURITY = "Sécuriser"
EXTRACT = "OCR et extraction"
CATEGORIES = [ORGANIZE, EDIT, CONVERT, OPTIMIZE, SECURITY, EXTRACT]

PDF_EXT = (".pdf",)
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".gif", ".webp")
OFFICE_EXT = (".doc", ".docx", ".odt", ".rtf", ".xls", ".xlsx", ".ods", ".csv",
              ".ppt", ".pptx", ".odp")
HTML_EXT = (".html", ".htm")


class ToolError(Exception):
    """Erreur métier affichable telle quelle à l'utilisateur."""


class Cancelled(ToolError):
    def __init__(self) -> None:
        super().__init__(tr("Opération annulée."))


@dataclass
class Param:
    name: str
    label: str
    kind: str = "str"  # str|text|int|float|bool|choice|pages|password|color|file
    default: Any = None
    choices: tuple[str, ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    help: str = ""
    required: bool = False
    file_filter: str = ""  # pour kind == "file"
    # (autre paramètre, valeurs) : champ utile seulement pour ces valeurs, masqué sinon dans le formulaire.
    visible_when: tuple[str, tuple[str, ...]] | None = None


@dataclass
class ToolContext:
    output_dir: Path
    progress: Callable[[float, str], None] = lambda fraction, message: None
    is_cancelled: Callable[[], bool] = lambda: False
    warnings: list[str] = field(default_factory=list)  # avertissements non bloquants (ex. fichier ignoré en lot)

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def step(self, done: int, total: int, message: str = "") -> None:
        if self.is_cancelled():
            raise Cancelled()
        self.progress(done / total if total else 1.0, message)

    def output_path(self, source: Path | str, suffix: str, ext: str = ".pdf") -> Path:
        """Chemin de sortie unique : <dossier>/<nom>_<suffixe><ext>, sans écraser l'existant."""
        stem = Path(source).stem
        name = f"{stem}_{suffix}" if suffix else stem
        return unique_path(self.output_dir / f"{name}{ext}")

    def named_output(self, name: str, default: str, ext: str = ".pdf") -> Path:
        """Chemin de sortie unique pour un nom saisi par l'utilisateur (points conservés, signes interdits remplacés)."""
        name = name.strip()
        if name.lower().endswith(ext):
            name = name[:-len(ext)]
        return unique_path(self.output_dir / f"{safe_filename(name) or default}{ext}")

    def output_subdir(self, source: Path | str, suffix: str) -> Path:
        path = unique_path(self.output_dir / f"{Path(source).stem}_{suffix}")
        path.mkdir(parents=True, exist_ok=True)
        return path


def safe_filename(name: str) -> str:
    """« Facture 01/2026: A » -> « Facture 01-2026- A » : nom accepté par Windows, macOS et Linux."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", name).strip(" .")[:150].rstrip(" .")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name):
        name = f"_{name}"  # noms réservés par Windows
    return name


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    i = 2
    while True:
        candidate = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not candidate.exists():
            return candidate
        i += 1


@dataclass
class Tool:
    id: str
    name: str
    category: str
    description: str
    func: Callable[..., list[Path]]
    params: list[Param] = field(default_factory=list)
    # "single" : l'outil traite un fichier ; plusieurs fichiers => traitement par lots.
    # "multi"  : l'outil consomme tous les fichiers en une fois (ex. fusion).
    input_mode: str = "single"
    accepts: tuple[str, ...] = PDF_EXT
    min_inputs: int = 1
    # Renvoie ce qu'il manque sur ce poste pour que l'outil fonctionne (« LibreOffice »…), ou None.
    missing: Callable[[], str | None] = lambda: None

    def defaults(self) -> dict[str, Any]:
        return {p.name: p.default for p in self.params}

    def validate(self, inputs: list[Path], params: dict[str, Any]) -> dict[str, Any]:
        if len(inputs) < self.min_inputs:
            raise ToolError(tr("« {name} » nécessite au moins {min_inputs} fichier(s).",
                               name=self.name, min_inputs=self.min_inputs))
        for path in inputs:
            if not Path(path).exists():
                raise ToolError(tr("Fichier introuvable : {path}", path=path))
            if Path(path).suffix.lower() not in self.accepts:
                raise ToolError(tr("Format non pris en charge par « {name} » : {name2}",
                                   name=self.name, name2=Path(path).name))
        values = self.defaults()
        values.update({k: v for k, v in params.items() if k in values})
        for p in self.params:
            v = values.get(p.name)
            if p.required and (v is None or v == ""):
                raise ToolError(tr("Le champ « {label} » est obligatoire.", label=p.label))
            if p.kind in ("int", "float") and v is not None:
                v = int(v) if p.kind == "int" else float(v)
                if p.minimum is not None and v < p.minimum:
                    raise ToolError(tr("« {label} » doit être ≥ {minimum}.", label=p.label, minimum=p.minimum))
                if p.maximum is not None and v > p.maximum:
                    raise ToolError(tr("« {label} » doit être ≤ {maximum}.", label=p.label, maximum=p.maximum))
                values[p.name] = v
            if p.kind == "choice" and p.choices and v not in p.choices:
                raise ToolError(tr("Valeur invalide pour « {label} » : {v}", label=p.label, v=v))
            if p.kind == "file" and v and not Path(v).exists():
                raise ToolError(tr("Fichier introuvable pour « {label} » : {v}", label=p.label, v=v))
        return values

    def run(self, inputs: Iterable[Path | str], output_dir: Path | str,
            params: dict[str, Any] | None = None, ctx: ToolContext | None = None) -> list[Path]:
        """Exécute l'outil. En mode « single », chaque fichier est traité (lot)."""
        inputs = [Path(p) for p in inputs]
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        values = self.validate(inputs, params or {})
        ctx = ctx or ToolContext(output_dir)
        ctx.output_dir = output_dir

        if self.input_mode == "multi" or self.min_inputs == 0:
            return list(self._call(ctx, inputs, values))

        outputs: list[Path] = []
        total = len(inputs)
        failures: list[str] = []
        for i, path in enumerate(inputs):
            if total > 1:
                sub = ToolContext(
                    output_dir,
                    progress=lambda f, m, i=i, up=ctx.progress: up((i + f) / total, f"[{i + 1}/{total}] {m}"),
                    is_cancelled=ctx.is_cancelled,
                    warnings=ctx.warnings,
                )
            else:
                sub = ctx
            try:
                outputs.extend(self._call(sub, [path], values))
            except Cancelled:
                raise
            except ToolError as exc:
                if total == 1:
                    raise
                # Traitement par lots : un fichier en échec n'interrompt pas les autres.
                failures.append(f"{path.name} : {exc}")
        if failures:
            if not outputs:
                raise ToolError(tr("Aucun fichier n'a pu être traité :\n") + "\n".join(failures))
            ctx.warnings.extend(tr("Ignoré — {failure}", failure=f) for f in failures)
        # Sans échec, le dernier message de l'outil (ex. « 970 Ko → 97 Ko ») reste affiché.
        ctx.progress(1.0, tr("Terminé avec {n} fichier(s) ignoré(s)", n=len(failures)) if failures else "")
        return outputs

    def _call(self, ctx: ToolContext, inputs: list[Path], values: dict[str, Any]) -> list[Path]:
        """Appelle l'outil ; toute erreur inattendue d'une bibliothèque devient un message lisible."""
        try:
            return list(self.func(ctx, inputs, **values))
        except ToolError:
            raise
        except MemoryError:
            raise ToolError(tr("Mémoire insuffisante pour traiter ce document (essayez une résolution plus faible ou "
                               "moins de pages).")) from None
        except Exception as exc:
            names = ", ".join(p.name for p in inputs[:3])
            raise ToolError(tr("Le traitement de {names} a échoué : le fichier semble endommagé ou utilise une "
                               "fonctionnalité non prise en charge. Détail : {name}: {exc}",
                               names=names, name=type(exc).__name__, exc=exc)) from exc


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> Tool:
        if tool.id in self._tools:
            raise ValueError(f"Outil déjà enregistré : {tool.id}")
        self._tools[tool.id] = tool
        return tool

    def get(self, tool_id: str) -> Tool:
        _ensure_loaded()
        try:
            return self._tools[tool_id]
        except KeyError:
            raise ToolError(tr("Outil inconnu : {tool_id}", tool_id=tool_id)) from None

    def all(self) -> list[Tool]:
        _ensure_loaded()
        order = {c: i for i, c in enumerate(CATEGORIES)}
        return sorted(self._tools.values(), key=lambda t: order.get(t.category, 99))

    def by_category(self) -> dict[str, list[Tool]]:
        grouped: dict[str, list[Tool]] = {c: [] for c in CATEGORIES}
        for tool in self.all():
            grouped.setdefault(tool.category, []).append(tool)
        return grouped


registry = ToolRegistry()


def tool(id: str, name: str, category: str, description: str, *, params: list[Param] | None = None,
         input_mode: str = "single", accepts: tuple[str, ...] = PDF_EXT, min_inputs: int = 1,
         missing: Callable[[], str | None] = lambda: None):
    """Décorateur d'enregistrement : `func(ctx, inputs, **params) -> list[Path]`."""
    def decorator(func):
        registry.register(Tool(id, name, category, description, func, params or [],
                               input_mode, accepts, min_inputs, missing))
        return func
    return decorator


_loaded = False


def _ensure_loaded() -> None:
    global _loaded
    if not _loaded:
        _loaded = True
        from . import tools  # noqa: F401  (enregistre tous les outils)
