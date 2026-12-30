# agente_core (Rust / PyO3)

Extensión opcional para acelerar funciones puras del agente.

## Funciones expuestas
- `parse_numstat(token: str) -> tuple[int, int, bool]`

## Compilar (desarrollo)
Requiere Rust (`cargo`) y Python.

```bash
python -m pip install maturin
cd rust/agente_core
maturin develop --release
```

Esto instala el módulo `_agente_core` en el entorno activo. El agente lo usa
automáticamente; si no está compilado, usa el fallback Python en
`src/agente_versionado/_core.py`.
