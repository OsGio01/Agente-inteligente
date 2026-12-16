"""Integración de solo lectura con repositorios Git (Sprint 2).

Este módulo concentrará la ejecución de comandos Git de consulta (``log``,
``diff``, ``rev-list``, ``patch-id``, ``branch --merged``) y la gestión del hook
``post-commit``. El agente nunca ejecuta comandos que modifiquen el repositorio
sin autorización explícita del desarrollador.
"""

GIT_READ_ONLY_COMMANDS = frozenset(
    {"log", "diff", "rev-list", "patch-id", "branch", "rev-parse", "show", "status"}
)
