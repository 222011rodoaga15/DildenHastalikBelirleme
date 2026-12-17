@echo off
chcp 65001 > nul
cd /d "%~dp0"
echo ==========================================
echo  Dil Analiz Projesi - Derle ve Baslat
echo ==========================================
echo.

rem --- Uygun Python'u bul (3.12 > 3.11 > 3.13 > python) ---
set "PY="
py -3.12 --version >nul 2>&1 && set "PY=py -3.12"
if not defined PY py -3.11 --version >nul 2>&1 && set "PY=py -3.11"
if not defined PY py -3.13 --version >nul 2>&1 && set "PY=py -3.13"
if not defined PY python --version >nul 2>&1 && set "PY=python"
if not defined PY goto nopython

echo Kullanilan Python:
%PY% --version
echo.

rem --- Bozuk/yarim venv varsa sil ---
if exist venv if not exist venv\Scripts\python.exe rmdir /s /q venv

if not exist venv\Scripts\python.exe (
    echo Sanal ortam olusturuluyor...
    %PY% -m venv venv
    if errorlevel 1 goto hata
)

echo Kutuphaneler kontrol ediliyor/yukleniyor...
venv\Scripts\python.exe -m pip install --upgrade pip
venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto hata

if not exist .env (
    echo OPENROUTER_API_KEY=> .env
    echo GEMINI_API_KEY=>> .env
    echo.
    echo [.env olusturuldu] API anahtarlarini .env dosyasina yazin!
)

echo.
echo Uygulama baslatiliyor...
venv\Scripts\python.exe main.py
if errorlevel 1 goto hata
goto son

:nopython
echo [HATA] Python bulunamadi. python.org adresinden Python 3.12 kurun
echo ve kurulumda "Add Python to PATH" kutusunu isaretleyin.
goto son

:hata
echo.
echo [HATA] Bir adim basarisiz oldu. Yukaridaki hata mesajini okuyun.

:son
echo.
pause
