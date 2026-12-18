"""Fonctions de Windows utilisées quand LibreOffice ou Tesseract ne sont pas installés :
Microsoft Office pour créer des PDF, et la reconnaissance de texte intégrée à Windows 10/11.

Tout reste sur le poste. Les chemins passent par des variables d'environnement, jamais dans le texte du
script : un nom de fichier ne peut donc pas être interprété comme une commande.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

from .tool import ToolError
from ..i18n import tr

_PROLOGUE = "$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.Encoding]::UTF8;\n"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _powershell(script: str, env: dict[str, str], timeout: float) -> str:
    exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    encoded = base64.b64encode((_PROLOGUE + script).encode("utf-16-le")).decode()
    proc = subprocess.run([str(exe), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                          check=False, env={**os.environ, **env}, stdin=subprocess.DEVNULL,
                          creationflags=_NO_WINDOW)
    if proc.returncode:
        raise ToolError((proc.stdout.strip().splitlines() or [tr("erreur inconnue de Windows")])[-1])
    return proc.stdout


# --------------------------------------------------------------------------------------------------
# Microsoft Office
# --------------------------------------------------------------------------------------------------
_WORD, _EXCEL, _POWERPOINT = "Word", "Excel", "PowerPoint"
_OFFICE_APPS = {
    ".doc": _WORD, ".docx": _WORD, ".odt": _WORD, ".rtf": _WORD, ".txt": _WORD,
    ".xls": _EXCEL, ".xlsx": _EXCEL, ".ods": _EXCEL, ".csv": _EXCEL,
    ".ppt": _POWERPOINT, ".pptx": _POWERPOINT, ".odp": _POWERPOINT,
}
_PROCESSES = {_WORD: "WINWORD", _EXCEL: "EXCEL", _POWERPOINT: "POWERPNT"}

# Macros désactivées (AutomationSecurity = 3), document en lecture seule, aucune boîte de dialogue. Un mot de
# passe factice fait échouer l'ouverture d'un document protégé au lieu d'afficher une question invisible.
_OFFICE_SCRIPT = r"""
$src=$env:PDFTOOLS_SRC; $dst=$env:PDFTOOLS_DST; $kind=$env:PDFTOOLS_APP; $proc=$env:PDFTOOLS_PROC
$before=@(Get-Process $proc -ErrorAction SilentlyContinue | ForEach-Object Id)
$app=$null; $doc=$null; $code=0
try {
  $app=New-Object -ComObject "$kind.Application"
  $mine=@(Get-CimInstance Win32_Process -Filter "Name='$proc.EXE'" | Where-Object { $before -notcontains $_.ProcessId -and $_.CommandLine -match 'Embedding' } | ForEach-Object ProcessId)
  Set-Content -LiteralPath $env:PDFTOOLS_PIDS -Value ($mine -join ',')
  $app.AutomationSecurity=3
  if ($kind -eq 'Word') {
    $app.Visible=$false; $app.DisplayAlerts=0
    $doc=$app.Documents.Open($src,$false,$true,$false,'-')
    $doc.ExportAsFixedFormat($dst,17)
  } elseif ($kind -eq 'Excel') {
    $app.Visible=$false; $app.DisplayAlerts=$false
    $doc=$app.Workbooks.Open($src,0,$true,5,'-')
    $doc.ExportAsFixedFormat(0,$dst)
  } else {
    $doc=$app.Presentations.Open($src,-1,0,0)
    $doc.SaveAs($dst,32)
  }
} catch { Write-Output ($_.Exception.Message -replace '\s+',' '); $code=1 }
if ($doc) { try { if ($kind -eq 'Word') { $doc.Close(0) } elseif ($kind -eq 'Excel') { $doc.Close($false) } else { $doc.Close() } } catch {} }
# PowerPoint n'a qu'une instance : on ne la ferme pas si l'utilisateur y travaille.
if ($app -and ($kind -ne 'PowerPoint' -or ($before.Count -eq 0 -and $app.Presentations.Count -eq 0))) { try { $app.Quit() } catch {} }
exit $code
"""


@lru_cache(maxsize=None)
def _com_registered(prog_id: str) -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{prog_id}\CLSID"))
        return True
    except OSError:
        return False


def office_app_for(suffix: str) -> str | None:
    """« Word », « Excel » ou « PowerPoint » si l'application capable d'ouvrir ce type de fichier est installée."""
    app = _OFFICE_APPS.get(suffix.lower())
    return app if app and _com_registered(f"{app}.Application") else None


def office_to_pdf(src: Path, dst: Path, app: str, timeout: float) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        pids = Path(tmp) / "pids"
        env = {"PDFTOOLS_SRC": str(src.resolve()), "PDFTOOLS_DST": str(dst.resolve()), "PDFTOOLS_APP": app,
               "PDFTOOLS_PROC": _PROCESSES[app], "PDFTOOLS_PIDS": str(pids)}
        try:
            _powershell(_OFFICE_SCRIPT, env, timeout)
        except subprocess.TimeoutExpired:
            # Seules les instances invisibles démarrées par cette conversion sont fermées.
            for pid in (pids.read_text().strip().split(",") if pids.exists() else ()):
                if pid.isdigit():
                    subprocess.run(["taskkill", "/F", "/PID", pid], capture_output=True, check=False,
                                   creationflags=_NO_WINDOW)
            raise ToolError(tr("La conversion de {name} a dépassé {timeout:.0f} s.", name=src.name, timeout=timeout)) from None
        except ToolError as exc:
            raise ToolError(tr("{app} n'a pas pu convertir {name} (fichier endommagé, vide ou protégé par mot de "
                               "passe ?). Détail : {exc}", app=app, name=src.name, exc=exc)) from None
    if not dst.exists():
        raise ToolError(tr("{app} n'a pas produit de PDF pour {name}.", app=app, name=src.name))


# --------------------------------------------------------------------------------------------------
# Reconnaissance de texte (Windows.Media.Ocr)
# --------------------------------------------------------------------------------------------------
_OCR_LANGUAGES = r"""
[void][Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
[Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | ForEach-Object { $_.LanguageTag }
"""
_OCR_SCRIPT = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime]
[void][Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]
$asTask=([WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-Op($op,$type) { $t=$asTask.MakeGenericMethod($type).Invoke($null,@($op)); [void]$t.Wait(-1); $t.Result }
try {
  $engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage((New-Object Windows.Globalization.Language $env:PDFTOOLS_LANG))
  $file=Wait-Op ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:PDFTOOLS_SRC)) ([Windows.Storage.StorageFile])
  $stream=Wait-Op ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
  $decoder=Wait-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $bitmap=Wait-Op ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $result=Wait-Op ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
  $words=@(foreach ($l in $result.Lines) { foreach ($w in $l.Words) { $r=$w.BoundingRect; @{t=$w.Text; x=$r.X; y=$r.Y; w=$r.Width; h=$r.Height} } })
  ConvertTo-Json -InputObject $words -Depth 3 -Compress
} catch { Write-Output ($_.Exception.Message -replace '\s+',' '); exit 1 }
"""
OCR_MAX_SIDE = 10_000  # limite du moteur, en pixels


@lru_cache(maxsize=1)
def ocr_languages() -> tuple[str, ...]:
    """Langues reconnues par Windows sur ce poste, ex. (« fr-FR », « en-US »)."""
    if sys.platform != "win32":
        return ()
    try:
        return tuple(_powershell(_OCR_LANGUAGES, {}, 30).split())
    except (ToolError, OSError, subprocess.TimeoutExpired):
        return ()


def ocr_image(image: Path, language: str, timeout: float = 120) -> list[dict]:
    """Mots reconnus, dans l'ordre de lecture : {t: texte, x, y, w, h en pixels}."""
    try:
        output = _powershell(_OCR_SCRIPT, {"PDFTOOLS_SRC": str(image.resolve()), "PDFTOOLS_LANG": language}, timeout)
        return json.loads(output or "[]")
    except subprocess.TimeoutExpired:
        raise ToolError(tr("La reconnaissance de texte a dépassé {timeout:.0f} s.", timeout=timeout)) from None
    except (ToolError, ValueError) as exc:
        raise ToolError(tr("La reconnaissance de texte de Windows a échoué : {exc}", exc=exc)) from None
