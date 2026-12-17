"""Construit l'exécutable autonome avec PyInstaller (à lancer sur le système cible).

    python packaging/build.py

Résultat : dist/PDF Tools Desktop/ (Windows : « PDF Tools Desktop.exe » ; macOS : « PDF Tools Desktop.app »).
Sous Windows, l'installateur est ensuite produit par Inno Setup (packaging/installer.iss).
Mode ligne de commande de l'exécutable :  "PDF Tools Desktop.exe" --cli list
"""
import importlib.util
import subprocess
import sys
from pathlib import Path

if importlib.util.find_spec("PyInstaller") is None:
    sys.exit(f"[ERREUR] PyInstaller n'est pas installé dans cet environnement ({sys.executable}).\n"
             "Installez les dépendances puis relancez :  python -m pip install -r requirements-dev.txt")

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "packaging"
SEP = ";" if sys.platform.startswith("win") else ":"

args = [
    sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
    "--name", "PDF Tools Desktop",
    "--icon", str(PACK / "icon.ico"),
    "--add-data", f"{ROOT / 'pdf_tools' / 'ui' / 'icon.png'}{SEP}pdf_tools/ui",
    "--add-data", f"{ROOT / 'pdf_tools' / 'ui' / 'assets'}{SEP}pdf_tools/ui/assets",
    "--collect-all", "pymupdf",
    "--collect-all", "pdf2docx",
    "--collect-data", "pyhanko",
    "--collect-data", "pyhanko_certvalidator",
    "--collect-data", "pptx",
    "--collect-data", "docx",
    "--hidden-import", "pdf_tools.core.tools",
    "--hidden-import", "pdf_tools.cli",
    # Dépendances optionnelles de PyMuPDF / OpenCV inutiles ici : allège le paquet.
    "--exclude-module", "onnxruntime",
    "--exclude-module", "tkinter",
    "--exclude-module", "matplotlib",
]
if sys.platform.startswith("win"):
    args += ["--version-file", str(PACK / "version_info.txt")]
args.append(str(PACK / "launcher.py"))

subprocess.check_call(args, cwd=ROOT)
print("\nExécutable créé dans", ROOT / "dist" / "PDF Tools Desktop")
