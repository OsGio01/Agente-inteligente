@echo off
setlocal EnableExtensions

set "REPO=%~dp0.."
for %%I in ("%REPO%") do set "REPO=%%~fI"

if exist "%REPO%\.venv\Scripts\agente-versionado.exe" (
    start "" "%REPO%\.venv\Scripts\agente-versionado.exe"
    exit /b 0
)

if exist "%REPO%\.venv\Scripts\pythonw.exe" (
    start "" "%REPO%\.venv\Scripts\pythonw.exe" -m agente_versionado.main
    exit /b 0
)

where agente-versionado >nul 2>nul
if not errorlevel 1 (
    start "" agente-versionado
    exit /b 0
)

echo [ERROR] No se encontro el agente instalado.
echo Ejecuta scripts\install.cmd o instala el proyecto en .venv.
pause
exit /b 1
