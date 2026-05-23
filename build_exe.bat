@echo off
title Doloawerd - Builder
cd /d "%~dp0"

echo =============================================
echo   Doloawerd Media Suite - Builder v1.0
echo =============================================
echo.

:: Clean previous builds
if exist "build" rmdir /s /q build
if exist "dist" rmdir /s /q dist

echo [+] Running PyInstaller...
python -m PyInstaller ^
    --name "Doloawerd" ^
    --onedir ^
    --noconsole ^
    --add-data "gestor_descargas;gestor_descargas" ^
    --add-data "native_messaging;native_messaging" ^
    --add-data "assets;assets" ^
    --hidden-import "customtkinter" ^
    --hidden-import "aiohttp" ^
    --hidden-import "aiohttp.web" ^
    --hidden-import "flask" ^
    --hidden-import "PIL" ^
    --hidden-import "PIL._tkinter_finder" ^
    --hidden-import "yt_dlp" ^
    --hidden-import "yt_dlp.extractor.youtube" ^
    --hidden-import "mega" ^
    --hidden-import "pyperclip" ^
    --hidden-import "pystray" ^
    --hidden-import "tksvg" ^
    --hidden-import "CTkMessagebox" ^
    --hidden-import "darkdetect" ^
    --hidden-import "requests" ^
    --hidden-import "ctypes" ^
    --hidden-import "json" ^
    --hidden-import "threading" ^
    --hidden-import "subprocess" ^
    --hidden-import "socket" ^
    --hidden-import "struct" ^
    --collect-all "customtkinter" ^
    --collect-all "PIL" ^
    --collect-all "aiohttp" ^
    app.py

if %errorlevel% neq 0 (
    echo.
    echo [ERROR] PyInstaller fallo. Revisa los errores arriba.
    pause
    exit /b 1
)

echo.
echo [+] Build completado!
echo [+] Ejecutable en: dist\Doloawerd\
echo.

:: Create zip of the dist folder
echo [+] Comprimiendo...
if exist "Doloawerd-v15.0-Windows.zip" del "Doloawerd-v15.0-Windows.zip"
powershell -Command "Compress-Archive -Path 'dist\Doloawerd\*' -DestinationPath 'Doloawerd-v15.0-Windows.zip' -Force"

if %errorlevel% neq 0 (
    echo [AVISO] No se pudo crear el zip. Puedes comprimir manualmente la carpeta dist\Doloawerd\
) else (
    echo [+] ZIP creado: Doloawerd-v15.0-Windows.zip
)

echo.
echo =============================================
echo   Build completado exitosamente!
echo =============================================
echo.
echo Archivos generados:
echo   - dist\Doloawerd\Doloawerd.exe
echo   - Doloawerd-v15.0-Windows.zip
echo.
pause
