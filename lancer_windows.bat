@echo off
REM ==========================================================================
REM  Lance PDF Tools Desktop directement (sans creer de .exe).
REM  Prerequis : Python 3.12 64 bits (cocher « Add python.exe to PATH »).
REM ==========================================================================
setlocal
cd /d "%~dp0"
where python >nul 2>&1 || (echo [ERREUR] Python est introuvable. Installez-le depuis python.org & pause & exit /b 1)
if not exist .venv-win python -m venv .venv-win || goto :error
call .venv-win\Scripts\activate.bat
REM Environnement neuf ou installation interrompue : on (re)installe les composants manquants.
python -c "import PySide6, pymupdf, pikepdf, pdf2docx, pyhanko" >nul 2>&1 || (
    echo Installation des composants, patientez quelques minutes...
    python -m pip install --upgrade pip >nul
    pip install -r requirements.txt || goto :error
)
start "" pythonw -m pdf_tools
exit /b 0
:error
echo [ERREUR] Installation impossible. Verifiez votre connexion Internet.
pause
exit /b 1
