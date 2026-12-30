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
| `db.py` | Conexión SQLite, esquema y migraciones incrementales (versión 3). |
| `git_client.py` | Ejecutor seguro de comandos Git: consultas de solo lectura y mutaciones controladas (`add/commit/tag/push` con confirmaci?n). |
| `git_repository.py` | Lectura estructurada del repositorio: ramas, commits, archivos afectados, integración en la rama principal, archivos en una revisión, `patch-id` y última etiqueta. |
| `events.py` | Spool de eventos del hook `post-commit` y su ingesta en SQLite. |
| `storage.py` | Consultas y transacciones sobre la base de datos (commits, eventos, marcadores, integraciones, análisis, duplicados y grupos). |
| `scanner.py` | Orquesta ingesta, reconciliación, procesamiento con progreso y actualización de marcadores. |
| `hooks.py` | Plantilla e instalación del hook `post-commit` (con respaldo del hook anterior). |
| `cli.py` | Comandos `scan`, `analyze`, `review`, `propose`, `decide`, `apply`, `release`, `baseline`, `install-hook` y `comandos`. |
| `analyzer/models.py` | Modelos inmutables del análisis: niveles SemVer, confianza, evidencias, señales y resultado. |
| `analyzer/diff_analysis.py` | Categorización de archivos afectados y cálculo del impacto a nivel de archivo. |
| `analyzer/python_api.py` | Extracción y comparación de la API pública Python mediante `ast`. |
| `analyzer/messages.py` | Interpretación de mensajes Conventional Commits y marcas de cambio incompatible. |
| `analyzer/classifier.py` | Combina evidencias, resuelve contradicciones y asigna clasificación y confianza. |
| `analyzer/duplicates.py` | Detección de commits duplicados por `patch-id`. |
| `analyzer/grouping.py` | Agrupación de cambios pendientes con impacto prevaleciente. |
| `analyzer/service.py` | Orquesta el análisis incremental, la persistencia y el recálculo de duplicados y grupos. |
| `versioning/` | Acumulación de cambios, propuestas, autorización y aplicación (Sprint 4). |
| `ui/main_window.py` | Ventana principal con las secciones Cambios, Propuestas y Registro. |
| `_core.py` | Wrapper de aceleraci?n opcional: usa extensi?n Rust (`_agente_core`) o fallback Python (`parse_numstat`, `parse_show`, `categorize_path`). |
| `rust/agente_core/` | Extensi?n Rust (PyO3) opcional para parseo de numstat/show y clasificaci?n de rutas. |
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
- La aplicaci?n no ejecuta `git push` por defecto; solo lo hace si el usuario lo confirma expl?citamente (publica rama y/o tag).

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

## Sprint 3: análisis y clasificación de cambios

### Flujo de análisis incremental

`AnalyzerService.analyze()` procesa únicamente los commits registrados que aún no
tienen análisis (`analyses` vacío) y no están descartados:

1. Lee el detalle del commit (mensaje, padres y archivos) y los archivos ya
   registrados por el escaneo.
2. Calcula el `patch-id` del commit si aún no lo tiene y lo guarda en `commits`.
3. Categoriza los archivos afectados y, para los módulos Python públicos,
   compara la API antes y después del commit.
4. Interpreta el mensaje como señal complementaria y aplica el clasificador.
5. Guarda `analyses` (clasificación, confianza, justificación, evidencias,
   advertencias, clasificación propuesta y si es definitivo) y marca el commit
   como `analizado`. `INSERT OR IGNORE` y el índice único por `commit_id` evitan
   duplicados si el proceso se repite.
6. Al terminar recalcula los pares duplicados por `patch-id` y reconstruye el
   grupo de cambios pendientes. Ambas tablas se reemplazan completas en cada
   pasada para reflejar el estado actual.

Si la lectura de un commit falla (error de Git, E/S), se guarda un resultado
`SIN_DETERMINAR` con confianza `BAJA`, no definitivo y la advertencia
correspondiente, de modo que el error queda trazado y el commit no se vuelve a
intentar automáticamente. El callback `AnalysisProgress` informa del avance
(commits procesados, total, SHA y clasificación) y la CLI lo dibuja como barra
de progreso salvo con `--no-progress` o sin terminal interactiva.

### Señales de impacto

**Archivos (`diff_analysis.py`).** Cada ruta se clasifica en una categoría:
`python`, `other_code` (otros lenguajes), `config` (dependencias y
configuración como `pyproject.toml`, `requirements*.txt`, `*.toml`, `*.ini`),
`docs` (`docs/`, `*.md`, `*.rst`, `*.txt`, `*.docx`, `*.pdf`, etc.), `tests`,
`ci` (`.github/`, `.gitlab-ci.yml`, etc.), `ignore` (`.gitignore`,
`.gitattributes`, `.dockerignore`) u `other`. El impacto a nivel de archivo es
`PATCH` si se modifica código, configuración u otros archivos, y
`SIN_INCREMENTO` si solo hay documentación, pruebas, CI o archivos ignorados.
Los archivos de otros lenguajes, los binarios de código y los archivos «other»
se consideran no analizables porque el MVP no obtiene su API.

**API pública Python (`python_api.py`).** El análisis es estático con `ast`: no
importa ni ejecuta el código. Se compara la superficie pública de cada archivo
`.py` cuyo nombre no empiece por `_` (excepto `__init__.py`), incluidas las
funciones, clases, métodos y la lista `__all__` si existe. Los detalles del
cuerpo de las funciones se comparan ignorando docstrings.

| Cambio en la API pública | Impacto |
|---|---|
| Agregar módulo, función, clase, método o parámetro opcional; hacer opcional un parámetro obligatorio | `MINOR` |
| Eliminar o renombrar módulo, función, clase o método; eliminar un parámetro; agregar uno obligatorio u obligar uno opcional; cambiar la forma del parámetro (posicional, nombrado, `*args`, `**kwargs`); alternar `def`/`async def` | `MAJOR` |
| Cambiar el cuerpo de una función o el valor por defecto de un parámetro | `PATCH` |

Los renombrados se detectan emparejando símbolos eliminados y agregados cuyo
cuerpo es idéntico y suficientemente largo. Si un módulo Python público se
renombra en el commit, se emite adicionalmente un cambio `modulo_renombrado`
(`MAJOR`). Los archivos que superan `max_file_bytes` o no son Python válido se
omiten del análisis de API y generan advertencia y confianza `BAJA`.

**Mensaje (`messages.py`).** Se reconoce Conventional Commits en la primera
línea: `feat` → `MINOR`; `fix`, `perf` y `refactor` → `PATCH`; `docs`, `test`,
`style`, `ci`, `chore` y `build` → `SIN_INCREMENTO`. Un `!` tras el tipo/ámbito
o un pie `BREAKING CHANGE:` / `BREAKING-CHANGE:` → `MAJOR`, incluso si el
mensaje no sigue el formato convencional. Cualquier otro mensaje no aporta
señal.

### Clasificación y confianza (`classifier.py`)

El impacto objetivo del diff es el mayor entre archivos y API pública
(`MAJOR > MINOR > PATCH > SIN_INCREMENTO`). El mensaje nunca sustituye al diff:

| Situación | Clasificación | Confianza | Definitivo |
|---|---|---|---|
| Mensaje coincide con el diff y todo es analizable | la del diff | `ALTA` | sí |
| No hay señal de mensaje y todo es analizable | la del diff | `MEDIA` | sí |
| Hay archivos no analizables (sin mensaje o con mensaje igual) | la del diff | `BAJA` | no |
| Hay archivos no analizables y el mensaje sugiere más impacto que el diff | la del mensaje | `BAJA` | no |
| El mensaje discrepa del diff | la del diff (prevalece) | `BAJA` | no |

Cuando la confianza es `BAJA` no se sustituye la clasificación por
`SIN_DETERMINAR`: se conserva la tendencia del diff en `classification` y en
`proposed_classification`, se guarda `is_definitive = 0` y se añaden
advertencias que explican el motivo y piden revisión manual. Toda clasificación
incluye evidencias con fuente (`archivos`, `api`, `mensaje`), impacto y
descripción, además de una justificación en español que las resume.

### Duplicados y grupos pendientes

- **Duplicados (`duplicates.py`).** Se calcula el `patch-id` estable con
  `git patch-id --stable` sobre el diff del commit (hasta `max_patch_bytes`).
  Los commits con el mismo identificador se agrupan y cada duplicado se empareja
  con el primero del grupo como `(original_sha, duplicate_sha, 'patch_id')`.
  Cubre commits reescritos por rebase o reaplicados con cherry-pick; detectar
  squash queda fuera del MVP.
- **Grupos (`grouping.py`).** Los cambios pendientes son los commits analizados
  e integrados en la rama principal que no son alcanzables desde la última
  etiqueta (`latest_tag()`). Si no hay etiquetas, son todos los integrados. En el
  MVP no se intenta dividirlos: se crea un único grupo cuya clasificación es el
  impacto mayor y cuya confianza es la más baja de sus miembros.

### Persistencia v3

La migración v3 amplía `commits` (`patch_id`) y `analyses` (`is_definitive`,
`proposed_classification`, `warnings` e índice único por `commit_id`) y añade:

| Tabla | Contenido |
|---|---|
| `duplicate_pairs` | Pares original/duplicado detectados por `patch_id` (o `hash` a futuro). |
| `change_groups` | Grupos de cambios pendientes con clasificación, confianza y justificación. |
| `change_group_members` | Commits que pertenecen a cada grupo. |

### Límites de configuración

La sección `[analysis]` de `config/config.toml` incorpora `max_file_bytes`
(512 000 por defecto) para limitar el tamaño de los archivos leídos con `ast` y
`max_patch_bytes` (1 000 000 por defecto) para limitar el diff enviado a
`patch-id`. Ambas claves se validan al cargar la configuración.

## Sprint 4: administraci?n y aplicaci?n de versiones

### Acumulaci?n y propuestas

`VersioningService` calcula cambios pendientes como commits analizados e
integrados en `main` que no son alcanzables desde la ?ltima etiqueta oficial.
La versi?n base se toma de la ?ltima etiqueta SemVer, luego de
`applied_versions` y, si no hay historial oficial, del archivo de versi?n o de
`versioning.initial_version`.

`propose` crea una propuesta bajo demanda con snapshot (`main_sha`, versi?n
actual/propuesta, archivo de versi?n y hash, commits incluidos). El bump global
es el mayor impacto pendiente y la confianza es la m?s baja.

### Decisi?n y aplicaci?n controlada

Las decisiones son expl?citas (`approve`/`reject`/`postpone`). Antes de aprobar
o aplicar se revalida el snapshot; si cambia la base de c?lculo, la propuesta se
invalida.

`VersionApplier` aplica solo propuestas autorizadas y vigentes: valida estado,
actualiza el archivo de versi?n (solo releases con incremento), prepara `git add`
del archivo, crea commit dedicado `chore(release): vX.Y.Z`, crea la etiqueta,
verifica y registra auditor?a. El push remoto solo se ejecuta si el usuario lo confirma (S?/No) al publicar. Las mutaciones Git est?n
limitadas a `add`, `commit`, `tag` y `push` por una ruta controlada separada de la lectura.

### L?nea base

`baseline` propone registrar la versi?n detectada como l?nea base. Su aplicaci?n
no reescribe historial; registra la versi?n oficial y crea la etiqueta sobre el
commit actual cuando corresponde.

### Persistencia v4

La migraci?n v4 ampl?a `proposals` (snapshot, decisi?n, archivos, advertencias),
agrega `proposal_commits`, vincula `operations.proposal_id` y a?ade
`applied_versions.kind`.

## Flujo previsto del MVP

1. El hook `post-commit` (o la reconciliación) registra un commit en SQLite.
2. El comando `analyze` procesa el diff y la API pública, y guarda
   clasificación, confianza, evidencias y justificación.
3. Los cambios integrados en la rama principal se acumulan como pendientes.
4. Cuando el usuario lo solicita, se genera una propuesta de versión.
5. El usuario autoriza, rechaza o pospone la propuesta.
6. Si autoriza, se valida el estado del repositorio y se aplica la secuencia:
   archivo de versión → commit dedicado → etiqueta Git → auditoría, con
   checkpoints para recuperarse ante interrupciones.

## Pruebas

- `tests/test_config.py`: valores por defecto, lectura TOML y errores de validación.
- `tests/test_db.py`: esquema, idempotencia, claves foráneas, restricciones y migraciones v1→v2 y v2→v3.
- `tests/test_git_client.py`: descubrimiento del repositorio, lista blanca, errores y timeout.
- `tests/test_git_repository.py`: ramas, orden de commits, metadatos, renombrados, binarios, merges, archivos por revisión, última etiqueta y `patch-id`.
- `tests/test_events.py`: lectura e ingesta del spool sin duplicados.
- `tests/test_storage.py`: eventos, commits, marcadores e integraciones.
- `tests/test_hooks.py`: instalación, respaldo y ejecución real del hook.
- `tests/test_scanner.py`: escaneo completo, incremental, reanudación, progreso e integraciones.
- `tests/test_python_api.py`: extracción con `ast`, firmas, `__all__`, renombrados y comparación de módulos.
- `tests/test_diff_analysis.py`: categorización de rutas e impacto por archivos.
- `tests/test_messages.py`: Conventional Commits, marcas de ruptura y mensajes sin señal.
- `tests/test_classifier.py`: combinación de evidencias, contradicciones y niveles de confianza.
- `tests/test_duplicates.py`: agrupación de commits por `patch-id`.
- `tests/test_analyzer_service.py`: análisis incremental real con repositorios Git, duplicados, grupos, errores y progreso.
- `tests/test_semver.py`: parseo y bump de versiones sem?nticas.
- `tests/test_version_source.py`: detecci?n y actualizaci?n de archivos de versi?n.
- `tests/test_versioning_service.py`: propuestas, decisiones, invalidaci?n, aplicaci?n y l?nea base.
- `tests/test_cli.py`: comandos `scan`, `analyze` e `install-hook` de extremo a extremo.
- `tests/test_ui.py`: construcción de la ventana con las secciones esperadas.

La interfaz se prueba con `pytest-qt` y el backend `offscreen` de Qt, definido en
`tests/conftest.py`, para que las pruebas no requieran pantalla.

## Requisitos del entorno

- Python 3.11 o superior (se usa `tomllib` de la biblioteca estándar).
- Git disponible en el `PATH` (a partir del Sprint 2).
- Dependencias: `PySide6`; para desarrollo `pytest`, `pytest-qt` y `ruff`.


## Sprint 5: integraci?n, automatizaci?n y validaci?n

- Comando `release` automatiza `scan ? analyze ? review ? propose ? approve/apply` y pregunta si hacer `git push` (S?/No).
- Comando `review` (`--all --files`) para revisar cambios registrados.
- Scripts de automatizaci?n: `versionar.cmd/ps1/sh`, `publicar.cmd`, `install.cmd`, `ejecutar-agente.cmd`.
- Lista de comandos instalada con el paquete (`agente-versionado-cli comandos`, `data/comandos_terminal.txt`).
- Opci?n en UI: revisar cambios, ver comandos, instalar hook, publicar versi?n.
- Aceleraci?n opcional: `parse_numstat`, `parse_show` y `categorize_path` disponibles en Rust (`rust/agente_core`, PyO3) con fallback Python (`_core.py`).
- Uso tipo Git: instalaci?n global, ejecuci?n desde cualquier repo (repo actual por defecto); scripts `versionar/publicar` usan `%CD%`/`$PWD`.
