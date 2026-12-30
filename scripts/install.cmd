@echo off
setlocal EnableExtensions

set "SCRIPT_DIR=%~dp0"
echo === Instalador Agente de versionado ===
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT_DIR%install.ps1" %*
if errorlevel 1 (
    echo.
    echo [ERROR] La instalacion fallo.
    exit /b 1
)

echo.
echo Listo.
echo.
echo Presiona Enter o Esc para cerrar...
powershell -NoProfile -Command "try { $k=$Host.UI.RawUI.ReadKey('NoEcho,IncludeKeyDown') } catch { }" >nul 2>nul
endlocal
exit /b 0
