@echo off
chcp 65001 > nul
echo ==========================================
echo Dil Sagligi Asistani - Kurulum ve Calistirma
echo ==========================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [HATA] Python bulunamadi! Lutfen Python yukleyin ve PATH eklendiginden emin olun.
    pause
    exit /b 1
)

if not exist venv (
    echo Sanal ortam (venv) olusturuluyor...
    python -m venv venv
)

echo Sanal ortam aktiflestiriliyor...
call venv\Scripts\activate

echo Kutuphaneler yukleniyor/guncelleniyor...
python -m pip install --upgrade pip
pip install -r requirements.txt

if not exist .env (
    if exist .env.example (
        copy .env.example .env >nul
    ) else (
        echo OPENROUTER_API_KEY= > .env
        echo GEMINI_API_KEY= >> .env
    )
    echo.
    echo [.env OLUSTURULDU] Lutfen .env dosyasina API anahtarlarinizi girin!
)

echo.
echo Uygulama baslatiliyor...
python main.py

pause
