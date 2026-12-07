@echo off
setlocal
cd /d "%~dp0"
title D1-Psystem - Documentales 2D
echo.
echo ====================================
echo   D1-PSYSTEM - VERSION 1.0
echo ====================================
echo.
where py >nul 2>nul
if %errorlevel% == 0 (
    set "PYTHON=py -3"
) else (
    set "PYTHON=python"
)
%PYTHON% --version
if errorlevel 1 (
    echo No se encontro Python 3. Instalalo desde python.org.
    pause
    exit /b 1
)
%PYTHON% -c "import PIL" >nul 2>nul
if errorlevel 1 (
    echo Instalando Pillow para dibujar las escenas...
    %PYTHON% -m pip install -r requirements.txt
    if errorlevel 1 (
        echo Fallo la instalacion. Comprueba tu conexion.
        pause
        exit /b 1
    )
)
where ffmpeg >nul 2>nul
if errorlevel 1 (
    echo ATENCION: FFmpeg no aparece en PATH.
    echo La vista previa funcionara, pero la exportacion MP4 no.
    echo Descargalo en https://ffmpeg.org/download.html
    echo.
)
echo Abriendo D1-Psystem en http://127.0.0.1:8787
%PYTHON% -m d1_psystem.server
pause
