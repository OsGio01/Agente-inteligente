# Arquitectura del agente de versionado

## Visión general

El agente es una aplicación de escritorio local que analiza los cambios de un
repositorio Git, evalúa su impacto y propone la siguiente versión SemVer. Su
principio central es que **ninguna operación que modifique el repositorio se
ejecuta sin autorización explícita del desarrollador**.

La arquitectura es modular: cada componente tiene una responsabilidad acotada y
se comunica con los demás mediante datos almacenados en SQLite.

```
┌─────────────────────────────────────────────────────────────┐
│  Interfaz (PySide6)                                          │
│  Cambios · Propuestas · Registro                             │
└───────────────┬─────────────────────────────────────────────┘
                │
┌───────────────▼──────────────┐   ┌──────────────────────────┐
│  Integración Git (Sprint 2)  │──▶│  Base de datos SQLite    │
│  solo lectura + hooks        │   │  commits, analyses,      │
└───────────────┬──────────────┘   │  proposals, operations,  │
                │                  │  checkpoints             │
┌───────────────▼──────────────┐   └────────────▲─────────────┘
│  Análisis y clasificación    │                │
│  (Sprint 3) diff · AST ·     │────────────────┘
│  confianza · duplicados      │
└───────────────┬──────────────┘
                │
┌───────────────▼──────────────┐
│  Administración de versiones │
│  (Sprint 4) propuestas ·     │
│  autorización · aplicación   │
└──────────────────────────────┘
```

## Módulos creados en el Sprint 1

| Módulo | Responsabilidad |
|---|---|
| `config.py` | Lee y valida `config/config.toml` con `tomllib`; devuelve dataclasses inmutables. |
| `db.py` | Conexión SQLite, esquema inicial y migraciones incrementales. |
| `git_client.py` | Integración Git de solo lectura y hook `post-commit` (Sprint 2). |
| `analyzer/` | Análisis de diffs, API pública, clasificación SemVer, confianza y duplicados (Sprint 3). |
| `versioning/` | Acumulación de cambios, propuestas, autorización y aplicación (Sprint 4). |
| `ui/main_window.py` | Ventana principal con las secciones Cambios, Propuestas y Registro. |
| `main.py` | Punto de entrada: carga configuración, inicializa la base de datos y abre la ventana. |

## Decisiones técnicas

### Separación por capas

La lógica de análisis no depende de la interfaz. Esto permite probar cada
módulo de forma aislada y, más adelante, sustituir la UI o incorporar otros
consumidores (por ejemplo, una CLI) sin reescribir el núcleo.

### Persistencia con migraciones

El esquema se versiona con la tabla `schema_version` y un diccionario de
migraciones en `db.py`. Al iniciar, la aplicación aplica únicamente las
migraciones pendientes. Si la base de datos es más nueva que la versión
soportada, se detiene con un error en lugar de corromperla.

Restricciones aplicadas en SQLite:

- `PRAGMA foreign_keys = ON` para integridad referencial.
- `CHECK` en estados, clasificaciones y niveles de confianza.
- `UNIQUE` en SHA de commits y etiquetas de versiones aplicadas.

### Configuración externa

Todos los parámetros operativos viven en `config/config.toml`: repositorio,
rama principal, ubicación de la base de datos y parámetros de análisis. Las
claves desconocidas o con tipos incorrectos provocan un error claro en lugar de
ignorarse silenciosamente.

### Seguridad y control

- El análisis trabaja en modo de solo lectura sobre el repositorio.
- Las operaciones que modifican archivos de versión, crean commits o etiquetas
  se ejecutarán únicamente tras una autorización explícita, vigente y
  verificada (Sprint 4).
- La aplicación no ejecuta `git push` ni publica en servicios remotos.

### Recursos

El agente no mantiene procesos permanentes ni vigilancia continua: se activa
por eventos (hook `post-commit`) o por solicitud del usuario, y el análisis es
incremental para evitar trabajo repetido.

## Flujo previsto del MVP

1. El hook `post-commit` (o la reconciliación) registra un commit en SQLite.
2. El analizador procesa el diff y la API pública, y guarda clasificación,
   confianza, evidencias y justificación.
3. Los cambios integrados en la rama principal se acumulan como pendientes.
4. Cuando el usuario lo solicita, se genera una propuesta de versión.
5. El usuario autoriza, rechaza o pospone la propuesta.
6. Si autoriza, se valida el estado del repositorio y se aplica la secuencia:
   archivo de versión → commit dedicado → etiqueta Git → auditoría, con
   checkpoints para recuperarse ante interrupciones.

## Pruebas

- `tests/test_config.py`: valores por defecto, lectura TOML y errores de validación.
- `tests/test_db.py`: creación del esquema, idempotencia, claves foráneas y restricciones.
- `tests/test_ui.py`: construcción de la ventana con las secciones esperadas.

La interfaz se prueba con `pytest-qt` y el backend `offscreen` de Qt, definido en
`tests/conftest.py`, para que las pruebas no requieran pantalla.

## Requisitos del entorno

- Python 3.11 o superior (se usa `tomllib` de la biblioteca estándar).
- Git disponible en el `PATH` (a partir del Sprint 2).
- Dependencias: `PySide6`; para desarrollo `pytest`, `pytest-qt` y `ruff`.
