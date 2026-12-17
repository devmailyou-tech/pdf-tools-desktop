@echo off
REM ==========================================================================
REM  Compilation de PDF Tools Desktop pour Windows, sur votre propre PC.
REM  Prérequis : Python 3.11 ou 3.12 (64 bits) - https://www.python.org
REM              (cocher « Add python.exe to PATH » à l'installation)
REM  Optionnel : Inno Setup 6 pour créer l'installateur - https://jrsoftware.org
REM  Double-cliquez sur ce fichier, ou lancez-le depuis une invite de commandes.
REM ==========================================================================
setlocal
cd /d "%~dp0"
chcp 65001 >nul

where python >nul 2>&1 || (echo [ERREUR] Python est introuvable. Installez-le depuis python.org & pause & exit /b 1)

echo [1/3] Creation de l'environnement virtuel...
if not exist .venv-win python -m venv .venv-win || goto :error
call .venv-win\Scripts\activate.bat

echo [2/3] Installation des dependances (quelques minutes la premiere fois)...
python -m pip install --upgrade pip >nul
pip install -r requirements-dev.txt || goto :error

echo [3/3] Construction, verification et creation des fichiers a distribuer...
python packaging\build.py || goto :error

echo.
echo ===========================================================
echo  TERMINE. Pour un autre PC, copiez UN de ces fichiers du dossier dist :
echo    - PDF-Tools-Desktop-Setup-....exe     : installateur
echo    - PDF-Tools-Desktop-Portable-....zip  : a decompresser entierement
echo  Le fichier "PDF Tools Desktop.exe" ne fonctionne pas seul.
echo ===========================================================
start "" "dist"
pause
exit /b 0

:error
echo.
echo [ERREUR] La compilation a echoue. Consultez les messages ci-dessus.
pause
exit /b 1
