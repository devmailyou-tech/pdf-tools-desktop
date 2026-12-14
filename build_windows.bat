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

echo [1/4] Creation de l'environnement virtuel...
if not exist .venv-win python -m venv .venv-win || goto :error
call .venv-win\Scripts\activate.bat

echo [2/4] Installation des dependances (quelques minutes la premiere fois)...
python -m pip install --upgrade pip >nul
pip install -r requirements-dev.txt || goto :error

echo [3/4] Construction de l'executable...
python packaging\build.py || goto :error

echo [4/4] Installateur...
set ISCC="%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist %ISCC% (
    %ISCC% packaging\installer.iss || goto :error
    echo Installateur : dist\PDF-Tools-Desktop-Setup-0.1.0.exe
) else (
    echo Inno Setup non installe : installateur ignore ^(l'executable fonctionne quand meme^).
)

echo.
echo ===========================================================
echo  TERMINE. Application : dist\PDF Tools Desktop\PDF Tools Desktop.exe
echo ===========================================================
start "" "dist\PDF Tools Desktop"
pause
exit /b 0

:error
echo.
echo [ERREUR] La compilation a echoue. Consultez les messages ci-dessus.
pause
exit /b 1
