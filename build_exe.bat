@echo off
setlocal
echo ============================================
echo   Build di K40Studio.exe (Windows)
echo ============================================

where python >nul 2>&1
if errorlevel 1 (
    echo [ERRORE] Python non trovato nel PATH. Installa Python 3.11+ da python.org.
    pause
    exit /b 1
)

if not exist .venv (
    echo [1/4] Creazione ambiente virtuale...
    python -m venv .venv
)

call .venv\Scripts\activate.bat

echo [2/4] Installazione dipendenze...
python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller

echo [3/4] Compilazione eseguibile K40Studio.exe...
python -m PyInstaller --clean --noconfirm k40studio.spec

if errorlevel 1 (
    echo [ERRORE] Compilazione fallita.
    pause
    exit /b 1
)

echo [4/4] Completato!
echo Trovi l'eseguibile in: dist\K40Studio.exe
echo.
pause
