@echo off
setlocal EnableExtensions

set "REPO=%CD%"
set "SCRIPT_DIR=%~dp0.."
for %%I in ("%SCRIPT_DIR%") do set "SCRIPT_DIR=%%~fI"
set "BRANCH=main"
set "PUSH=ask"

:parse_args
if "%~1"=="" goto :args_done
if /I "%~1"=="--repo" (
    set "REPO=%~2"
    shift
    shift
    goto :parse_args
)
if /I "%~1"=="--branch" (
    set "BRANCH=%~2"
    shift
    shift
    goto :parse_args
)
if /I "%~1"=="--push" (
    set "PUSH=%~2"
    shift
    shift
    goto :parse_args
)
if /I "%~1"=="--help" goto :help
shift
goto :parse_args

:args_done
where agente-versionado-cli >nul 2>nul
if not errorlevel 1 (
    set "CLI=agente-versionado-cli"
)
if exist "%REPO%\.venv\Scripts\agente-versionado-cli.exe" (
    set "CLI=%REPO%\.venv\Scripts\agente-versionado-cli.exe"
)
if exist "%SCRIPT_DIR%\.venv\Scripts\agente-versionado-cli.exe" (
    if "%CLI%"=="" set "CLI=%SCRIPT_DIR%\.venv\Scripts\agente-versionado-cli.exe"
)
if "%CLI%"=="" (
    echo [ERROR] No se encontro agente-versionado-cli.
    echo Instala el agente globalmente o usa un .venv con el paquete instalado.
    exit /b 1
)

echo === PUBLICAR VERSION (flujo automatico) ===
echo Repo: %REPO%
echo Rama: %BRANCH%
echo.
"%CLI%" release --repo "%REPO%" --branch %BRANCH% --push %PUSH%
if errorlevel 1 goto :error
goto :end

:help
echo Uso:
echo   scripts\publicar.cmd [--repo RUTA] [--branch RAMA] [--push ask^|yes^|no]
echo.
echo Flujo: scan + analyze + review + propose + approve + apply + (confirmacion de push)
exit /b 0

:error
echo.
echo [ERROR] No se pudo completar la publicacion.
exit /b 1

:end
echo.
echo Presiona Enter o Esc para cerrar...
powershell -NoProfile -Command "try { $k=$Host.UI.RawUI.ReadKey('NoEcho,IncludeKeyDown'); if($k.VirtualKeyCode -eq 13 -or $k.VirtualKeyCode -eq 27){ exit 0 } else { exit 0 } } catch { exit 0 }" >nul 2>nul
endlocal
exit /b 0
