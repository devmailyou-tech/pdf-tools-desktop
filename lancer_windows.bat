@echo off
REM ==========================================================================
REM  Lance PDF Tools Desktop directement (sans creer de .exe).
REM  Prerequis : Python 3.12 64 bits (cocher « Add python.exe to PATH »).
REM ==========================================================================
setlocal
cd /d "%~dp0"
where python >nul 2>&1 || (echo [ERREUR] Python est introuvable. Installez-le depuis python.org & pause & exit /b 1)
if not exist .venv-win (
    echo Premiere utilisation : installation des composants, patientez quelques minutes...
    python -m venv .venv-win || goto :error
    call .venv-win\Scripts\activate.bat
    python -m pip install --upgrade pip >nul
    pip install -r requirements.txt || goto :error
) else (
    call .venv-win\Scripts\activate.bat
)
start "" pythonw -m pdf_tools
exit /b 0
:error
echo [ERREUR] Installation impossible. Verifiez votre connexion Internet.
pause
exit /b 1
