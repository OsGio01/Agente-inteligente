@echo off
setlocal EnableExtensions

set "REPO=%CD%"
set "SCRIPT_DIR=%~dp0.."

for %%I in ("%SCRIPT_DIR%") do set "SCRIPT_DIR=%%~fI"
set "BRANCH=main"
set "ACTION=auto"
set "CLI="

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
if /I "%~1"=="--help" goto :help
if /I "%~1"=="-h" goto :help
set "ACTION=%~1"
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

if /I "%ACTION%"=="auto" goto :auto
if /I "%ACTION%"=="review" goto :review
if /I "%ACTION%"=="review-all" goto :review_all
if /I "%ACTION%"=="full" goto :full
if /I "%ACTION%"=="release" goto :release
if /I "%ACTION%"=="publish" goto :release
if /I "%ACTION%"=="comandos" goto :comandos
if /I "%ACTION%"=="scan" goto :scan
if /I "%ACTION%"=="analyze" goto :analyze
if /I "%ACTION%"=="propose" goto :propose

echo [ERROR] Accion no reconocida: %ACTION%
goto :help

:help
echo Uso:
echo   scripts\versionar.cmd [accion] [--repo RUTA] [--branch RAMA]
echo.
echo Acciones:
echo   auto        scan + analyze + propose + proposals (por defecto)
echo   review      muestra resumen de cambios pendientes
echo   review-all  muestra todos los cambios registrados en el repositorio
echo   full        scan completo + analyze + propose + review-all
echo   release     flujo automatico: review + approve + apply + pregunta push (si/no)
echo   comandos    muestra la lista de comandos y para que sirven
echo   scan        solo scan
echo   analyze     solo analyze
echo   propose     solo propose
exit /b 0

:scan
echo === SCAN ===
"%CLI%" scan --repo "%REPO%" --branch %BRANCH%
if errorlevel 1 goto :error
goto :end

:analyze
echo === ANALYZE ===
"%CLI%" analyze --repo "%REPO%" --branch %BRANCH%
if errorlevel 1 goto :error
goto :end

:propose
echo === PROPOSE ===
"%CLI%" propose --repo "%REPO%" --branch %BRANCH%
if errorlevel 1 goto :error
goto :end

:auto
echo === SCAN ===
"%CLI%" scan --repo "%REPO%" --branch %BRANCH%
if errorlevel 1 goto :error
echo.
echo === ANALYZE ===
"%CLI%" analyze --repo "%REPO%" --branch %BRANCH%
if errorlevel 1 goto :error
echo.
echo === PROPOSE ===
"%CLI%" propose --repo "%REPO%" --branch %BRANCH%
if errorlevel 1 goto :error
echo.
echo === PROPOSALS ===
"%CLI%" proposals --repo "%REPO%" --branch %BRANCH%
if errorlevel 1 goto :error
goto :end

:review
echo === REVIEW (pendientes) ===
"%CLI%" review --repo "%REPO%" --branch %BRANCH%
if errorlevel 1 goto :error
goto :end

:review_all
echo === REVIEW (todos los cambios) ===
"%CLI%" review --all --files --repo "%REPO%" --branch %BRANCH%
if errorlevel 1 goto :error
goto :end

:full
echo === SCAN (completo) ===
"%CLI%" scan --full --repo "%REPO%" --branch %BRANCH%
if errorlevel 1 goto :error
echo.
echo === ANALYZE ===
"%CLI%" analyze --repo "%REPO%" --branch %BRANCH%
if errorlevel 1 goto :error
echo.
echo === PROPOSE ===
"%CLI%" propose --repo "%REPO%" --branch %BRANCH%
if errorlevel 1 goto :error
echo.
echo === REVIEW (todos los cambios) ===
"%CLI%" review --all --files --repo "%REPO%" --branch %BRANCH%
if errorlevel 1 goto :error
goto :end

:comandos
"%CLI%" comandos
if errorlevel 1 goto :error
goto :end

:release
echo === RELEASE (automatico) ===
"%CLI%" release --repo "%REPO%" --branch %BRANCH% --push ask
if errorlevel 1 goto :error
goto :end

:error
echo.
echo [ERROR] El proceso fallo. Revisa el mensaje anterior.
exit /b 1

:end
echo.
echo Presiona Enter o Esc para cerrar...
powershell -NoProfile -Command "try { $k=$Host.UI.RawUI.ReadKey('NoEcho,IncludeKeyDown'); if($k.VirtualKeyCode -eq 13 -or $k.VirtualKeyCode -eq 27){ exit 0 } else { exit 0 } } catch { exit 0 }" >nul 2>nul
endlocal
exit /b 0
