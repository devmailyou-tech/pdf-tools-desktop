"""Exécution des traitements en arrière-plan : l'interface reste réactive."""
from __future__ import annotations

import time
import traceback
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from ..core.tool import Cancelled, Tool, ToolContext, ToolError
from ..i18n import tr


class WorkerSignals(QObject):
    progress = Signal(float, str)
    finished = Signal(object)        # résultat
    failed = Signal(str, bool)       # message, annulé ?


class FunctionWorker(QRunnable):
    """Exécute `func(progress, is_cancelled)` dans le pool de threads."""

    def __init__(self, func: Callable[..., Any]) -> None:
        super().__init__()
        self.func = func
        self.signals = WorkerSignals()
        self._cancelled = False
        self.setAutoDelete(True)

    def cancel(self) -> None:
        self._cancelled = True

    def is_cancelled(self) -> bool:
        return self._cancelled

    def run(self) -> None:
        try:
            result = self.func(lambda f, m: self.signals.progress.emit(float(f), str(m)), self.is_cancelled)
        except Cancelled as exc:
            self.signals.failed.emit(str(exc), True)
        except ToolError as exc:
            self.signals.failed.emit(str(exc), False)
        except Exception as exc:  # erreur inattendue : message + détail technique
            self.signals.failed.emit(tr("Erreur inattendue : {message}", message=exc) + "\n\n"
                                     + traceback.format_exc(limit=4), False)
        else:
            self.signals.finished.emit(result)


class ToolRun:
    """Lance un outil et journalise l'opération dans l'historique."""

    def __init__(self, tool: Tool, inputs: list[Path], output_dir: Path, params: dict, repo=None) -> None:
        self.tool, self.inputs, self.output_dir, self.params, self.repo = tool, inputs, output_dir, params, repo
        self.worker = FunctionWorker(self._run)
        self.signals = self.worker.signals
        self.started = 0.0
        self.warnings: list[str] = []

    def _run(self, progress, is_cancelled):
        self.started = time.monotonic()
        ctx = ToolContext(self.output_dir, progress=progress, is_cancelled=is_cancelled)
        self.warnings = ctx.warnings
        try:
            outputs = self.tool.run(self.inputs, self.output_dir, self.params, ctx)
        except Exception as exc:
            self._log([], "annulé" if isinstance(exc, Cancelled) else "erreur", str(exc))
            raise
        self._log(outputs, "ok" if not ctx.warnings else "avertissement", "\n".join(ctx.warnings))
        return outputs

    def _log(self, outputs, status, message):
        if self.repo is None:
            return
        try:
            self.repo.log_operation(self.tool.id, self.tool.name, [str(p) for p in self.inputs],
                                    [str(p) for p in outputs], self.params, status, message,
                                    int((time.monotonic() - self.started) * 1000))
        except Exception:
            pass

    def start(self) -> None:
        QThreadPool.globalInstance().start(self.worker)

    def cancel(self) -> None:
        self.worker.cancel()
