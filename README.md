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

Python 3.11+ · SQLite · TOML · PySide6

## Estructura

```
config/config.toml           Configuración de ejemplo
docs/arquitectura.md         Decisiones técnicas y diseño
src/agente_versionado/       Código fuente
    config.py                Carga de configuración TOML
    db.py                    Persistencia SQLite y migraciones
    git_client.py            Ejecución segura de comandos Git de solo lectura
    git_repository.py        Ramas, commits, archivos e integraciones
    events.py                Spool de eventos del hook post-commit
    storage.py               Consultas y transacciones SQLite
    scanner.py               Escaneo completo, incremental y reanudable
    hooks.py                 Instalación del hook post-commit
    cli.py                   Comandos scan, analyze e install-hook
    analyzer/                Análisis de diffs y API pública, clasificación, confianza,
                             duplicados y agrupación de cambios pendientes
    versioning/              Acumulación, propuestas y aplicación (Sprint 4)
    ui/                      Interfaz gráfica PySide6
tests/                       Pruebas automatizadas
```

## Instalación

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

## Uso

Interfaz gráfica:

```powershell
.\.venv\Scripts\python.exe -m agente_versionado
```

Línea de comandos (también disponible como `agente-versionado-cli`):

```powershell
# Instala el hook post-commit en el repositorio
.\.venv\Scripts\python.exe -m agente_versionado.cli install-hook --repo .

# Analiza cambios (primera vez: todo el historial; después: incremental)
.\.venv\Scripts\python.exe -m agente_versionado.cli scan --repo . --branch main

# Clasifica los commits detectados y calcula duplicados y cambios pendientes
.\.venv\Scripts\python.exe -m agente_versionado.cli analyze --repo . --branch main

# Opciones útiles
#   --full          recorre todo el historial otra vez (scan)
#   --retry-errors  reintenta eventos que fallaron (scan)
#   --no-progress   oculta la barra de progreso
```

`analyze` es incremental: omite los commits que ya tienen análisis y requiere
haber ejecutado `scan` antes. Guarda clasificación, confianza, evidencias y
justificación por commit, además de los pares duplicados y el grupo de cambios
pendientes (commits integrados en `main` posteriores a la última etiqueta).

## Pruebas

```powershell
.\.venv\Scripts\python.exe -m pytest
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
