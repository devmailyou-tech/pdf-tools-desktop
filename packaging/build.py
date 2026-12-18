"""Construit l'exécutable autonome avec PyInstaller (à lancer sur le système cible).

    python packaging/build.py

Résultat : dist/PDF Tools Desktop/ (Windows : « PDF Tools Desktop.exe » ; macOS : « PDF Tools Desktop.app »).
Sous Windows s'y ajoutent les deux fichiers à donner à un autre PC :
  - dist/PDF-Tools-Desktop-Setup-x.y.z.exe : installateur (si Inno Setup 6 est présent) ;
  - dist/PDF-Tools-Desktop-Portable-x.y.z.zip : version sans installation.
Le .exe du dossier ne fonctionne pas seul : il a besoin du dossier « _internal » placé à côté de lui.
Mode ligne de commande de l'exécutable :  "PDF Tools Desktop.exe" --cli list
"""
import importlib.util
import os
import shutil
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
    "--add-data", f"{ROOT / 'pdf_tools' / 'locales'}{SEP}pdf_tools/locales",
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
    # Python 3.15 range à part cette DLL, dont dépendent certaines bibliothèques (cryptography) : PyInstaller
    # ne la trouve pas, et les signatures échoueraient dans l'application compilée.
    compat = Path(sys.base_prefix) / "abi3t-compat" / "python3t.dll"
    if compat.exists():
        args += ["--add-binary", f"{compat}{SEP}."]
args.append(str(PACK / "launcher.py"))



def find_iscc() -> str | None:
    """Compilateur d'Inno Setup : variable ISCC, PATH ou dossiers d'installation habituels."""
    folders = [os.environ.get(v) for v in ("ProgramFiles(x86)", "ProgramFiles")]
    folders.append(str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs"))
    candidates = [os.environ.get("ISCC"), shutil.which("iscc"),
                  *(str(Path(f) / "Inno Setup 6" / "ISCC.exe") for f in folders if f)]
    return next((c for c in candidates if c and Path(c).is_file()), None)


def package_for_windows(app: Path) -> None:
    sys.path.insert(0, str(ROOT))
    from pdf_tools import __version__

    print("\nCréation de la version portable (.zip)…")
    portable = ROOT / "dist" / f"PDF-Tools-Desktop-Portable-{__version__}"
    files = [Path(shutil.make_archive(str(portable), "zip", app.parent, app.name))]
    iscc = find_iscc()
    if iscc:
        print("Création de l'installateur…")
        subprocess.check_call([iscc, "/Qp", f"/DAppVersion={__version__}", str(PACK / "installer.iss")], cwd=ROOT)
        files.insert(0, ROOT / "dist" / f"PDF-Tools-Desktop-Setup-{__version__}.exe")
    else:
        print("[ATTENTION] Inno Setup 6 est absent : pas d'installateur. Pour en obtenir un :\n"
              "            winget install JRSoftware.InnoSetup   puis relancez ce script.")
    print("\nÀ copier sur l'autre PC (un seul de ces fichiers suffit) :")
    for f in files:
        print(f"  {f}  ({f.stat().st_size / 1024 ** 2:.0f} Mo)")
    print(f"Ne copiez pas « {app.name}.exe » seul : il a besoin de tout son dossier.")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    subprocess.check_call(args, cwd=ROOT)
    application = ROOT / "dist" / "PDF Tools Desktop"
    print("\nExécutable créé dans", application, flush=True)
    if sys.platform.startswith("win"):
        print("Vérification comme sur un PC sans Python…", flush=True)
        subprocess.check_call([sys.executable, str(PACK / "check.py"), str(application)], cwd=ROOT)
        package_for_windows(application)
