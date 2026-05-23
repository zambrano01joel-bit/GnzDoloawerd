@echo off
setlocal
title GnzDownload Manager - Instalador Profesional
echo.
echo ======================================================
echo    GnzDownload Manager v12 - Instalador de Entorno
echo ======================================================
echo.

:: Verificar si Python está instalado
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] No se detecto Python en el sistema.
    echo Por favor, instala Python 3.10 o superior y marcala la casilla "Add to PATH".
    pause
    exit /b
)

echo [+] Instalando dependencias de requisitos...
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

if %errorlevel% neq 0 (
    echo.
    echo [AVISO] Hubo problemas instalando algunas dependencias.
    echo Intentando instalar componentes criticos por separado...
    python -m pip install customtkinter aiohttp requests Flask Pillow CTkMessagebox yt-dlp mega.py pyperclip pystray tksvg
)

echo.
echo [+] Verificando ffmpeg...
where ffmpeg >nul 2>&1
if %errorlevel% neq 0 (
    echo [AVISO] FFmpeg no detectado. Es necesario para procesar videos de la extension.
    echo Se recomienda instalarlo con: winget install --id Gyan.FFmpeg -e
)

echo.
echo [+] Instalacion completada.
echo [+] Puedes ejecutar el programa con 'iniciar.bat'.
echo.
pause
