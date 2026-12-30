@echo off
setlocal EnableExtensions

set "REPO=%~dp0.."
for %%I in ("%REPO%") do set "REPO=%%~fI"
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
if exist "%REPO%\.venv\Scripts\agente-versionado-cli.exe" (
    set "CLI=%REPO%\.venv\Scripts\agente-versionado-cli.exe"
) else (
    where agente-versionado-cli >nul 2>nul
    if errorlevel 1 (
        echo [ERROR] No se encontro agente-versionado-cli.
        echo Instala el proyecto o usa el .venv del repositorio.
        exit /b 1
    )
    set "CLI=agente-versionado-cli"
)

if /I "%ACTION%"=="auto" goto :auto
if /I "%ACTION%"=="review" goto :review
if /I "%ACTION%"=="review-all" goto :review_all
if /I "%ACTION%"=="full" goto :full
if /I "%ACTION%"=="release" goto :release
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
echo   release     flujo interactivo: review + decidir + aplicar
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

:release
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
echo === REVIEW (todos los cambios) ===
"%CLI%" review --all --repo "%REPO%" --branch %BRANCH%
if errorlevel 1 goto :error
echo.
echo === PROPOSALS ===
"%CLI%" proposals --repo "%REPO%" --branch %BRANCH%
if errorlevel 1 goto :error
echo.
set /p ID=ID de propuesta (Enter para salir): 
if "%ID%"=="" goto :end

echo.
echo === SHOW PROPOSAL ===
"%CLI%" show-proposal %ID% --repo "%REPO%" --branch %BRANCH%
if errorlevel 1 goto :error

echo.
set /p DECISION=Decision [approve/reject/postpone/cancelar]: 
if /I "%DECISION%"=="cancelar" goto :end
if "%DECISION%"=="" goto :end

"%CLI%" decide %ID% %DECISION% --repo "%REPO%" --branch %BRANCH%
if errorlevel 1 goto :error

if /I not "%DECISION%"=="approve" goto :end

echo.
echo ADVERTENCIA: apply actualizara version, creara commit y etiqueta. No hace push.
set /p CONFIRM=Escribe APLICAR para confirmar: 
if /I not "%CONFIRM%"=="APLICAR" (
    echo Aplicacion cancelada.
    goto :end
)

echo.
echo === APPLY ===
"%CLI%" apply %ID% --repo "%REPO%" --branch %BRANCH%
if errorlevel 1 goto :error
echo.
echo Version aplicada correctamente.
goto :end

:error
echo.
echo [ERROR] El proceso fallo. Revisa el mensaje anterior.
exit /b 1

:end
endlocal
exit /b 0
