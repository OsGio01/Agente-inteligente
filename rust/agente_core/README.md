# agente_core (Rust / PyO3)

Extensi?n opcional para acelerar funciones puras del agente.

## Funciones expuestas
- `parse_numstat(token: str) -> tuple[int, int, bool]`
- `parse_show(output: str) -> dict` (parseo de `git show --raw --numstat -z`)
- `categorize_path(path: str) -> str`
- `classify_paths(paths: list[str]) -> list[str]`

## Compilar (desarrollo)
Requiere Rust (`cargo`) y Python.

```bash
python -m pip install maturin
cd rust/agente_core
maturin develop --release
```

Esto instala el m?dulo `_agente_core` en el entorno activo. El agente lo usa
autom?ticamente; si no est? compilado, usa el fallback Python en
`src/agente_versionado/_core.py`.
