# Agente inteligente de versionado

Agente local que analiza los cambios registrados en un repositorio Git, evalúa su
impacto y los clasifica según **Semantic Versioning** (MAJOR, MINOR, PATCH o
SIN_INCREMENTO) para generar propuestas de versión que solo se aplican con
autorización explícita del desarrollador.

Proyecto del Taller de Sistemas Inteligentes (UCMA).

## Características del MVP

- Integración de solo lectura con repositorios Git locales.
- Análisis del diff y de la API pública (AST de Python) de cada cambio.
- Clasificación SemVer con justificación y nivel de confianza (ALTA/MEDIA/BAJA).
- Detección de cambios duplicados (patch-id y relaciones del historial).
- Propuestas de versión con autorización, checkpoints y auditoría.
- Funcionamiento local, sin servicios externos.

## Tecnologías

Python 3.11+ · SQLite · TOML · PySide6 · Rust (opcional, PyO3/maturin)

Se agrego una seccion en Rust opcional para la optimisacion pero se dejo el fallback a Python por si falla
## Estructura

```
config/config.toml           Configuración de ejemplo
docs/arquitectura.md         Decisiones técnicas y diseño
scripts/install.ps1          Instalador Windows (pipx)
scripts/install.sh           Instalador Linux/macOS (pipx)
scripts/install.cmd          Wrapper CMD para instalar en Windows
scripts/publicar.cmd         Publicaci?n autom?tica (con confirmaci?n de push)
scripts/versionar.cmd        Automatizaci?n de flujo (CMD)
scripts/versionar.ps1        Automatizaci?n de flujo (PowerShell)
scripts/versionar.sh         Automatizaci?n de flujo (Linux/macOS)
scripts/ejecutar-agente.cmd  Abre la interfaz gr?fica
docs/comandos_terminal.txt   Lista de comandos de terminal y su uso
src/agente_versionado/       Código fuente
    config.py                Carga de configuración TOML
    db.py                    Persistencia SQLite y migraciones
    git_client.py            Ejecución segura de comandos Git de solo lectura
    git_repository.py        Ramas, commits, archivos e integraciones
    events.py                Spool de eventos del hook post-commit
    storage.py               Consultas y transacciones SQLite
    scanner.py               Escaneo completo, incremental y reanudable
    hooks.py                 Instalación del hook post-commit
    cli.py                   Comandos scan/analyze/review/propose/decide/apply/release/baseline/install-hook/comandos
    _core.py                 Acelerador opcional (Rust/Python fallback)
rust/agente_core/            Extensi?n Rust opcional (PyO3) para numstat/show/categor?as
    analyzer/                Análisis de diffs y API pública, clasificación, confianza,
                             duplicados y agrupación de cambios pendientes
    versioning/              Versionado SemVer, propuestas, autorización y aplicación controlada
    ui/                      Interfaz gráfica PySide6
tests/                       Pruebas automatizadas
```

## Instalación

### Opción A (recomendada): instalar una vez y usar contra cualquier repo

Windows (PowerShell):

```powershell
.\scripts\install.ps1
# o manual:
python -m pip install --user pipx
python -m pipx ensurepath
pipx install "D:\Proyectos\Agente inteligente"
```

Linux/macOS (bash):

```bash
./scripts/install.sh
# o manual:
python3 -m pip install --user pipx
python3 -m pipx ensurepath
pipx install /ruta/Agente-inteligente
```

Después de cambios en el agente:

```powershell
# Windows
python -m pipx install --force "D:\Proyectos\Agente inteligente"
```

```bash
# Linux/macOS
python3 -m pipx install --force /ruta/Agente-inteligente
```

### Desarrollo local (en este repo)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

## Uso (estilo Git)

Instala una vez y ejecútalo desde cualquier repositorio:

```powershell
cd C:\ruta\mi-proyecto
agente-versionado-cli scan
agente-versionado-cli review --all
agente-versionado-cli release --push ask
```

Los scripts (`versionar.cmd` / `publicar.cmd`) también usan por defecto el directorio actual como repo (`--repo %CD%`) y detectan el CLI en este orden: global (`agente-versionado-cli`), `.venv` del repo actual, o `.venv` del script.

Interfaz gráfica:

```powershell
agente-versionado
```

Línea de comandos (también disponible como `agente-versionado-cli`):

```powershell
# Instala el hook post-commit en el repositorio
agente-versionado-cli install-hook --repo /ruta/proyecto

# Detecta cambios (primera vez: todo el historial; después: incremental)
agente-versionado-cli scan --repo /ruta/proyecto --branch main

# Clasifica los commits detectados
agente-versionado-cli analyze --repo /ruta/proyecto --branch main

# Genera una propuesta de versión (solo bajo demanda)
agente-versionado-cli propose --repo /ruta/proyecto --branch main

# Revisa propuestas y registra una decisión explícita
# Revisa todos los cambios detectados (usa --all para incluir publicados)
agente-versionado-cli review --repo /ruta/proyecto --branch main
agente-versionado-cli review --all --files --repo /ruta/proyecto --branch main

agente-versionado-cli proposals --repo /ruta/proyecto --branch main
agente-versionado-cli show-proposal 1 --repo /ruta/proyecto --branch main
agente-versionado-cli decide 1 approve --repo /ruta/proyecto --branch main

# Aplica una propuesta autorizada y vigente (sin push automático)
agente-versionado-cli apply 1 --repo /ruta/proyecto --branch main

# Crea una línea base para un proyecto existente
agente-versionado-cli baseline --repo /ruta/proyecto --branch main
```

`analyze` es incremental: omite los commits que ya tienen análisis y requiere
haber ejecutado `scan` antes. `propose` solo considera cambios analizados e
integrados en `main` que no pertenecen a la versión oficial. `apply` exige una
autorización explícita previa, revalida el snapshot de la propuesta y ejecuta la
secuencia controlada: actualización del archivo de versión, commit dedicado,
etiqueta Git, verificaci?n y auditor?a. `release` automatiza approve+apply y pregunta si hacer `git push` de la nueva versi?n (rama y tag). El push solo se ejecuta si el usuario confirma `S?`.

Por defecto la base de datos se guarda **por repositorio** en
`<repo>/.git/agente/agente.db` (`database.path = ":repo:"`), para que el estado
de cada proyecto quede aislado. Si necesitas una ruta explícita, configúrala en
`config/config.toml`.

`review` muestra un resumen de los cambios registrados (pendientes por defecto; `--all` incluye publicados).

### Automatización (scripts)

```powershell
# Flujo automático: scan + analyze + propose + proposals
.\scripts\versionar.ps1 auto -Repo "D:\Proyectos\Agente inteligente"

# Revisar todos los cambios del repositorio
.\scripts\versionar.ps1 review-all -Repo "D:\Proyectos\Agente inteligente"

# Flujo completo interactivo (incluye confirmación antes de apply)
.\scripts\versionar.ps1 release -Repo "D:\Proyectos\Agente inteligente"
```

```bat
scripts\versionar.cmd auto --repo "D:\Proyectos\Agente inteligente"
scripts\versionar.cmd review-all --repo "D:\Proyectos\Agente inteligente"
scripts\versionar.cmd release --repo "D:\Proyectos\Agente inteligente"
```

```bash
./scripts/versionar.sh auto
REPO=/ruta/proyecto ./scripts/versionar.sh review-all
```

```bat
scripts\publicar.cmd --repo "D:\Proyectos\Agente inteligente"
```

## Pruebas

```powershell
.\.venv\Scripts\python.exe -m pytest
```

```bash
python -m pytest
```

## Estado

- Sprint 1: entorno, estructura, configuración TOML, SQLite, ventana base y pruebas.
- Sprint 2: integración Git de solo lectura, hook `post-commit` con spool,
  escaneo completo/incremental reanudable con progreso e integraciones en la
  rama principal.
- Sprint 3: análisis del diff y de la API pública Python con `ast`, señales del
  mensaje, clasificación SemVer con confianza y evidencias, detección de
  duplicados por `patch-id`, agrupación de cambios pendientes y comando
  `analyze`.
- Sprint 4: acumulación de cambios pendientes, propuestas SemVer bajo demanda,
  autorización/rechazo/posposición explícita, aplicación controlada con
  validación previa, checkpoints, auditoría, recuperación y línea base para
  proyectos existentes.
