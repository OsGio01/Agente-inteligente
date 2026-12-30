@echo off
setlocal EnableExtensions

set "REPO=%~dp0.."
for %%I in ("%REPO%") do set "REPO=%%~fI"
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
if exist "%REPO%\.venv\Scripts\agente-versionado-cli.exe" (
    set "CLI=%REPO%\.venv\Scripts\agente-versionado-cli.exe"
) else (
    where agente-versionado-cli >nul 2>nul
    if errorlevel 1 (
        echo [ERROR] No se encontro agente-versionado-cli.
        exit /b 1
    )
    set "CLI=agente-versionado-cli"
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
endlocal
exit /b 0
