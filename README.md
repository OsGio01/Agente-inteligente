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
    git_client.py            Integración Git (Sprint 2)
    analyzer/                Análisis, clasificación y confianza (Sprint 3)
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

```powershell
.\.venv\Scripts\python.exe -m agente_versionado
```

## Pruebas

```powershell
.\.venv\Scripts\python.exe -m pytest
```

## Estado

Sprint 1 completado: entorno, estructura, configuración TOML, base SQLite,
ventana base de la interfaz y pruebas iniciales.
