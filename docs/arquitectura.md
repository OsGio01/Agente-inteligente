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

## Módulos del proyecto

| Módulo | Responsabilidad |
|---|---|
| `config.py` | Lee y valida `config/config.toml` con `tomllib`; devuelve dataclasses inmutables. |
| `db.py` | Conexión SQLite, esquema y migraciones incrementales (versión 2). |
| `git_client.py` | Ejecutor seguro de comandos Git de solo lectura: lista blanca, timeout y errores tipados. |
| `git_repository.py` | Lectura estructurada del repositorio: ramas, commits, archivos afectados e integración en la rama principal. |
| `events.py` | Spool de eventos del hook `post-commit` y su ingesta en SQLite. |
| `storage.py` | Consultas y transacciones sobre la base de datos (commits, eventos, marcadores, integraciones). |
| `scanner.py` | Orquesta ingesta, reconciliación, procesamiento con progreso y actualización de marcadores. |
| `hooks.py` | Plantilla e instalación del hook `post-commit` (con respaldo del hook anterior). |
| `cli.py` | Comandos `scan` e `install-hook` con barra de progreso en terminal. |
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

## Sprint 2: integración con Git

### Acceso seguro a Git

Todo comando pasa por `run_git` (`git_client.py`), que solo admite subcomandos de
consulta (`rev-list`, `show`, `for-each-ref`, `cat-file`, `rev-parse`, etc.),
aplica un timeout y captura la salida en UTF-8 con reemplazo de caracteres
inválidos. Las operaciones que modifiquen el repositorio no pasan por este
módulo: se implementarán en el Sprint 4 con autorización explícita.

### Flujo de eventos

1. El hook `post-commit` escribe `.git/agente/events/<sha>.event` con el SHA, la
   rama y la fecha. Termina siempre con código 0: un fallo del agente nunca
   bloquea el commit.
2. `EventSpool.ingest` encola cada evento en `commit_events` y borra el archivo.
3. `Scanner.scan` reconcilia el historial y procesa los eventos pendientes:
   metadatos y archivos afectados se guardan en `commits` y `commit_files`.
4. Al terminar, se actualizan los marcadores por rama y la pertenencia de cada
   commit a la rama principal en `integrations`.

### Escaneo completo, incremental y reanudable

- La primera ejecución recorre **todo el historial de todas las ramas locales**,
  deduplicado por SHA.
- Las siguientes usan `repo_state.last_commit_sha` y leen solo
  `<marcador>..<rama>`. Si el marcador ya no existe (rebase o force-push), esa
  rama se relee completa, omitiendo los commits ya guardados.
- Si el proceso se interrumpe, los eventos siguen pendientes y los marcadores no
  avanzan: la siguiente ejecución continúa desde el avance guardado sin repetir
  análisis.
- La barra de progreso se alimenta de un callback (`ScanProgress`), reutilizable
  por la interfaz gráfica; en la CLI se dibuja solo si la terminal lo soporta.

### Integraciones en la rama principal

Tras cada escaneo se obtiene una sola vez el conjunto de SHA alcanzables desde
la rama principal (`git rev-list main`) y se compara con los commits
registrados. Un commit pasa a `integrated = 1` cuando su rama se fusiona, sin
volver a analizarlo. Así se distingue lo integrado de lo que sigue en ramas de
trabajo.

### Persistencia v2

| Tabla | Contenido |
|---|---|
| `commit_events` | Eventos del hook o de reconciliación, con estado y error trazable. |
| `repo_state` | Marcador del último commit procesado por repositorio y rama. |
| `commit_files` | Archivos afectados por commit (estado, líneas ±, binario). |
| `integrations` | Pertenencia de cada commit a la rama principal. |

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
- `tests/test_db.py`: esquema, idempotencia, claves foráneas, restricciones y migración v1→v2.
- `tests/test_git_client.py`: descubrimiento del repositorio, lista blanca, errores y timeout.
- `tests/test_git_repository.py`: ramas, orden de commits, metadatos, renombrados, binarios y merges.
- `tests/test_events.py`: lectura e ingesta del spool sin duplicados.
- `tests/test_storage.py`: eventos, commits, marcadores e integraciones.
- `tests/test_hooks.py`: instalación, respaldo y ejecución real del hook.
- `tests/test_scanner.py`: escaneo completo, incremental, reanudación, progreso e integraciones.
- `tests/test_cli.py`: comandos `scan` e `install-hook` de extremo a extremo.
- `tests/test_ui.py`: construcción de la ventana con las secciones esperadas.

La interfaz se prueba con `pytest-qt` y el backend `offscreen` de Qt, definido en
`tests/conftest.py`, para que las pruebas no requieran pantalla.

## Requisitos del entorno

- Python 3.11 o superior (se usa `tomllib` de la biblioteca estándar).
- Git disponible en el `PATH` (a partir del Sprint 2).
- Dependencias: `PySide6`; para desarrollo `pytest`, `pytest-qt` y `ruff`.
