"""Vérifie que l'application compilée fonctionne sur un PC sans Python.

    python packaging/check.py ["dossier de l'application"]

L'exécutable est copié hors du projet et lancé avec un PATH minimal : une bibliothèque oubliée par PyInstaller,
mais trouvée par hasard sur le poste de développement, est ainsi détectée avant la livraison.
"""
import datetime
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXE = "PDF Tools Desktop.exe" if sys.platform == "win32" else "PDF Tools Desktop"


def _certificate(path: Path) -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import BestAvailableEncryption, pkcs12
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(65537, 2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now - datetime.timedelta(1)).not_valid_after(now + datetime.timedelta(1))
            .sign(key, hashes.SHA256()))
    path.write_bytes(pkcs12.serialize_key_and_certificates(b"t", key, cert, None, BestAvailableEncryption(b"pw")))


def _clean_env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("PYTHON", "VIRTUAL_ENV", "QT_", "_PYI"))}
    if sys.platform == "win32":
        system = os.environ.get("SystemRoot", r"C:\Windows")
        env["PATH"] = rf"{system}\System32;{system}"
    return env | {"PDF_TOOLS_HOME": str(home)}


def check(app: Path) -> list[str]:
    """Liste des problèmes rencontrés (vide si tout va bien)."""
    import pymupdf

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        copy = work / "Autre PC"
        shutil.copytree(app, copy)
        with pymupdf.open() as doc:
            doc.new_page().insert_text((72, 72), "Contrôle 00123")
            doc.save(work / "a.pdf")
        (work / "p.html").write_text("<p>Bonjour</p>", encoding="utf-8")
        _certificate(work / "c.p12")
        runs = [("rotate", "a.pdf"), ("add_text", "a.pdf", "text=12 € œuvre"), ("compress", "a.pdf"),
                ("pdf_to_word", "a.pdf"), ("pdf_to_excel", "a.pdf"), ("pdf_to_powerpoint", "a.pdf"),
                ("html_to_pdf", "p.html"), ("protect", "a.pdf", "user_password=secret12"),
                ("sign_digital", "a.pdf", f"certificate={work / 'c.p12'}", "passphrase=pw"),
                ("verify_signature", "a.pdf"), ("edit_metadata", "a.pdf", "title=T")]
        problems = []
        for tool, source, *params in runs:
            out = work / f"out_{tool}"
            args = [str(copy / EXE), "--cli", "run", tool, str(work / source), "-o", str(out)]
            for p in params:
                args += ["-p", p]
            try:
                proc = subprocess.run(args, env=_clean_env(work / "home"), cwd=work, capture_output=True, timeout=180,
                                      check=False)
                message = proc.stderr.decode("utf-8", "replace").strip().splitlines()
                ok = proc.returncode == 0 and out.is_dir() and any(out.iterdir())
            except subprocess.TimeoutExpired:
                ok, message = False, ["délai dépassé"]
            print(f"  {'OK   ' if ok else 'ÉCHEC'} {tool}")
            if not ok:
                problems.append(f"{tool} : {message[-1] if message else 'arrêt sans message'}")
        # L'interface doit rester ouverte : une bibliothèque Qt manquante la ferait quitter aussitôt.
        gui = subprocess.Popen([str(copy / EXE)], env=_clean_env(work / "home") | {"QT_QPA_PLATFORM": "offscreen"}, cwd=work)
        try:
            code = gui.wait(10)
            problems.append(f"l'interface s'est arrêtée (code {code})")
        except subprocess.TimeoutExpired:
            gui.kill()
            gui.wait()
        print(f"  {'ÉCHEC' if problems and 'interface' in problems[-1] else 'OK   '} interface")
        return problems


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    found = check(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist" / "PDF Tools Desktop")
    if found:
        sys.exit("[ERREUR] L'application compilée ne fonctionnerait pas sur un autre PC :\n  " + "\n  ".join(found))
    print("Application compilée vérifiée : elle fonctionne sans Python installé.")
