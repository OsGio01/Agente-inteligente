"""Comparación de la API pública de módulos Python mediante ``ast``.

El análisis es estático: no importa ni ejecuta el código del proyecto. Se
comparan funciones, clases, métodos y firmas entre dos revisiones de un archivo
para decidir si un cambio rompe compatibilidad (MAJOR), agrega capacidades
(MINOR) o solo modifica el cuerpo (PATCH).
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

from agente_versionado.analyzer.models import ApiChange, BumpLevel

_PARAM_KINDS = {
    "posicional": "posicional",
    "posicional_o_nombrado": "posicional o nombrado",
    "variable_posicional": "variable posicional",
    "solo_nombrado": "solo nombrado",
    "variable_nombrado": "variable nombrada",
}

_MIN_BODY_LENGTH_FOR_RENAME = 20


class ApiParseError(Exception):
    """El código fuente no se pudo interpretar con ``ast``."""


@dataclass(frozen=True)
class ParamInfo:
    """Parámetro de una función o método."""

    name: str
    kind: str
    required: bool
    default_dump: str | None = None


@dataclass(frozen=True)
class CallableAPI:
    """Función o método público."""

    name: str
    params: tuple[ParamInfo, ...]
    body_dump: str
    is_async: bool = False


@dataclass(frozen=True)
class ClassAPI:
    """Clase pública y sus métodos."""

    name: str
    methods: dict[str, CallableAPI]
    body_dump: str


@dataclass(frozen=True)
class ModuleAPI:
    """Superficie pública de un módulo."""

    functions: dict[str, CallableAPI]
    classes: dict[str, ClassAPI]
    exported: frozenset[str] | None = None


def parse_module_api(source: str) -> ModuleAPI:
    """Extrae la API pública de un módulo Python.

    Raises:
        ApiParseError: Si el código no es Python válido.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        raise ApiParseError(f"código Python inválido: {exc.msg}") from exc

    functions: dict[str, CallableAPI] = {}
    classes: dict[str, ClassAPI] = {}
    exported: frozenset[str] | None = None

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions[node.name] = _callable_api(node)
        elif isinstance(node, ast.ClassDef):
            methods = {
                child.name: _callable_api(child)
                for child in node.body
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
            classes[node.name] = ClassAPI(
                name=node.name,
                methods=methods,
                body_dump=_body_dump(node.body),
            )
        elif exported is None:
            exported = _extract_all(node)

    return ModuleAPI(functions=functions, classes=classes, exported=exported)


def compare_modules(
    before: ModuleAPI | None,
    after: ModuleAPI | None,
    module: str,
) -> list[ApiChange]:
    """Compara dos revisiones de un módulo y describe los cambios de API."""
    if before is None and after is None:
        return []
    if before is None:
        return [
            ApiChange(
                BumpLevel.MINOR,
                "modulo_agregado",
                module,
                f"se agrega el módulo público '{module}'",
            )
        ]
    if after is None:
        return [
            ApiChange(
                BumpLevel.MAJOR,
                "modulo_eliminado",
                module,
                f"se elimina el módulo público '{module}'",
            )
        ]

    changes: list[ApiChange] = []
    changes.extend(_compare_functions(before, after, module))
    changes.extend(_compare_classes(before, after, module))
    return changes


def _compare_functions(before: ModuleAPI, after: ModuleAPI, module: str) -> list[ApiChange]:
    old = {name: item for name, item in before.functions.items() if _is_public(name, before)}
    new = {name: item for name, item in after.functions.items() if _is_public(name, after)}

    changes: list[ApiChange] = []
    removed = set(old) - set(new)
    added = set(new) - set(old)

    for old_name, new_name in _match_renames(
        {name: old[name] for name in removed},
        {name: new[name] for name in added},
    ):
        changes.append(
            ApiChange(
                BumpLevel.MAJOR,
                "funcion_renombrada",
                f"{module}:{new_name}",
                f"se renombra la función pública '{old_name}' a '{new_name}'",
            )
        )
        removed.discard(old_name)
        added.discard(new_name)

    for name in sorted(removed):
        changes.append(
            ApiChange(
                BumpLevel.MAJOR,
                "funcion_eliminada",
                f"{module}:{name}",
                f"se elimina la función pública '{name}'",
            )
        )
    for name in sorted(added):
        changes.append(
            ApiChange(
                BumpLevel.MINOR,
                "funcion_agregada",
                f"{module}:{name}",
                f"se agrega la función pública '{name}'",
            )
        )

    for name in sorted(set(old) & set(new)):
        changes.extend(_compare_callables(old[name], new[name], f"{module}:{name}"))
    return changes


def _compare_classes(before: ModuleAPI, after: ModuleAPI, module: str) -> list[ApiChange]:
    old = {name: item for name, item in before.classes.items() if _is_public(name, before)}
    new = {name: item for name, item in after.classes.items() if _is_public(name, after)}

    changes: list[ApiChange] = []
    removed = set(old) - set(new)
    added = set(new) - set(old)

    for old_name, new_name in _match_renames(
        {name: old[name] for name in removed},
        {name: new[name] for name in added},
    ):
        changes.append(
            ApiChange(
                BumpLevel.MAJOR,
                "clase_renombrada",
                f"{module}:{new_name}",
                f"se renombra la clase pública '{old_name}' a '{new_name}'",
            )
        )
        removed.discard(old_name)
        added.discard(new_name)

    for name in sorted(removed):
        changes.append(
            ApiChange(
                BumpLevel.MAJOR,
                "clase_eliminada",
                f"{module}:{name}",
                f"se elimina la clase pública '{name}'",
            )
        )
    for name in sorted(added):
        changes.append(
            ApiChange(
                BumpLevel.MINOR,
                "clase_agregada",
                f"{module}:{name}",
                f"se agrega la clase pública '{name}'",
            )
        )

    for name in sorted(set(old) & set(new)):
        changes.extend(_compare_methods(old[name], new[name], f"{module}:{name}"))
    return changes


def _compare_methods(before: ClassAPI, after: ClassAPI, scope: str) -> list[ApiChange]:
    old = {name: item for name, item in before.methods.items() if _is_public_method(name)}
    new = {name: item for name, item in after.methods.items() if _is_public_method(name)}

    changes: list[ApiChange] = []
    removed = set(old) - set(new)
    added = set(new) - set(old)

    for old_name, new_name in _match_renames(
        {name: old[name] for name in removed},
        {name: new[name] for name in added},
    ):
        changes.append(
            ApiChange(
                BumpLevel.MAJOR,
                "metodo_renombrado",
                f"{scope}.{new_name}",
                f"se renombra el método público '{old_name}' a '{new_name}'",
            )
        )
        removed.discard(old_name)
        added.discard(new_name)

    for name in sorted(removed):
        changes.append(
            ApiChange(
                BumpLevel.MAJOR,
                "metodo_eliminado",
                f"{scope}.{name}",
                f"se elimina el método público '{name}'",
            )
        )
    for name in sorted(added):
        changes.append(
            ApiChange(
                BumpLevel.MINOR,
                "metodo_agregado",
                f"{scope}.{name}",
                f"se agrega el método público '{name}'",
            )
        )

    for name in sorted(set(old) & set(new)):
        changes.extend(_compare_callables(old[name], new[name], f"{scope}.{name}"))
    return changes


def _compare_callables(old: CallableAPI, new: CallableAPI, symbol: str) -> list[ApiChange]:
    changes: list[ApiChange] = []
    if old.is_async != new.is_async:
        changes.append(
            ApiChange(
                BumpLevel.MAJOR,
                "firma",
                symbol,
                f"'{symbol}' cambia entre función síncrona y asíncrona",
            )
        )

    old_params = {param.name: param for param in old.params}
    new_params = {param.name: param for param in new.params}

    for name in sorted(set(old_params) - set(new_params)):
        changes.append(
            ApiChange(
                BumpLevel.MAJOR,
                "parametro_eliminado",
                symbol,
                f"se elimina el parámetro '{name}' de '{symbol}'",
            )
        )
    for name in sorted(set(new_params) - set(old_params)):
        param = new_params[name]
        if param.required:
            changes.append(
                ApiChange(
                    BumpLevel.MAJOR,
                    "parametro_obligatorio_agregado",
                    symbol,
                    f"se agrega el parámetro obligatorio '{name}' a '{symbol}'",
                )
            )
        else:
            changes.append(
                ApiChange(
                    BumpLevel.MINOR,
                    "parametro_opcional_agregado",
                    symbol,
                    f"se agrega el parámetro opcional '{name}' a '{symbol}'",
                )
            )

    for name in sorted(set(old_params) & set(new_params)):
        old_param = old_params[name]
        new_param = new_params[name]
        if old_param.kind != new_param.kind:
            changes.append(
                ApiChange(
                    BumpLevel.MAJOR,
                    "parametro_rediseñado",
                    symbol,
                    f"cambia la forma del parámetro '{name}' de '{symbol}' "
                    f"({_PARAM_KINDS.get(old_param.kind, old_param.kind)} → "
                    f"{_PARAM_KINDS.get(new_param.kind, new_param.kind)})",
                )
            )
        elif old_param.required and not new_param.required:
            changes.append(
                ApiChange(
                    BumpLevel.MINOR,
                    "parametro_opcional",
                    symbol,
                    f"el parámetro '{name}' de '{symbol}' pasa a ser opcional",
                )
            )
        elif not old_param.required and new_param.required:
            changes.append(
                ApiChange(
                    BumpLevel.MAJOR,
                    "parametro_obligatorio",
                    symbol,
                    f"el parámetro '{name}' de '{symbol}' pasa a ser obligatorio",
                )
            )
        elif old_param.default_dump != new_param.default_dump:
            changes.append(
                ApiChange(
                    BumpLevel.PATCH,
                    "valor_por_defecto",
                    symbol,
                    f"cambia el valor por defecto del parámetro '{name}' de '{symbol}'",
                )
            )

    if old.body_dump != new.body_dump and not changes:
        changes.append(
            ApiChange(
                BumpLevel.PATCH,
                "cuerpo",
                symbol,
                f"cambia el cuerpo de '{symbol}' sin alterar su firma pública",
            )
        )
    return changes


def _callable_api(node: ast.FunctionDef | ast.AsyncFunctionDef) -> CallableAPI:
    args = node.args
    params: list[ParamInfo] = []

    offset = len(args.posonlyargs) + len(args.args) - len(args.defaults)
    posonly_default_count = max(0, len(args.posonlyargs) - offset)
    params.extend(
        _params_with_defaults(args.posonlyargs, args.defaults[:posonly_default_count], "posicional")
    )
    params.extend(
        _params_with_defaults(
            args.args, args.defaults[posonly_default_count:], "posicional_o_nombrado"
        )
    )
    if args.vararg is not None:
        params.append(ParamInfo(args.vararg.arg, "variable_posicional", required=False))
    for arg, default in zip(args.kwonlyargs, args.kw_defaults, strict=True):
        params.append(
            ParamInfo(
                arg.arg,
                "solo_nombrado",
                required=default is None,
                default_dump=ast.dump(default) if default is not None else None,
            )
        )
    if args.kwarg is not None:
        params.append(ParamInfo(args.kwarg.arg, "variable_nombrado", required=False))

    return CallableAPI(
        name=node.name,
        params=tuple(params),
        body_dump=_body_dump(node.body),
        is_async=isinstance(node, ast.AsyncFunctionDef),
    )


def _params_with_defaults(
    arguments: list[ast.arg], defaults: list[ast.expr], kind: str
) -> list[ParamInfo]:
    offset = len(arguments) - len(defaults)
    params: list[ParamInfo] = []
    for index, arg in enumerate(arguments):
        default = defaults[index - offset] if index >= offset else None
        params.append(
            ParamInfo(
                arg.arg,
                kind,
                required=default is None,
                default_dump=ast.dump(default) if default is not None else None,
            )
        )
    return params


def _body_dump(body: list[ast.stmt]) -> str:
    statements = list(body)
    if (
        statements
        and isinstance(statements[0], ast.Expr)
        and isinstance(statements[0].value, ast.Constant)
        and isinstance(statements[0].value.value, str)
    ):
        statements = statements[1:]
    return ast.dump(ast.Module(body=statements, type_ignores=[]))


def _extract_all(node: ast.stmt) -> frozenset[str] | None:
    target: ast.expr | None = None
    value: ast.expr | None = None
    if isinstance(node, ast.Assign) and len(node.targets) == 1:
        target, value = node.targets[0], node.value
    elif isinstance(node, ast.AnnAssign):
        target, value = node.target, node.value
    if not isinstance(target, ast.Name) or target.id != "__all__" or value is None:
        return None
    try:
        literal = ast.literal_eval(value)
    except (ValueError, SyntaxError):
        return None
    if not isinstance(literal, (list, tuple)):
        return None
    return frozenset(str(item) for item in literal)


def _is_public(name: str, api: ModuleAPI) -> bool:
    if api.exported is not None:
        return name in api.exported
    return not name.startswith("_")


def _is_public_method(name: str) -> bool:
    return name == "__init__" or not name.startswith("_")


def _match_renames(
    removed: dict[str, CallableAPI | ClassAPI],
    added: dict[str, CallableAPI | ClassAPI],
) -> list[tuple[str, str]]:
    by_body: dict[str, list[str]] = {}
    for name, item in added.items():
        if len(item.body_dump) >= _MIN_BODY_LENGTH_FOR_RENAME:
            by_body.setdefault(item.body_dump, []).append(name)

    matches: list[tuple[str, str]] = []
    for name, item in removed.items():
        if len(item.body_dump) < _MIN_BODY_LENGTH_FOR_RENAME:
            continue
        candidates = by_body.get(item.body_dump)
        if candidates:
            matches.append((name, candidates.pop(0)))
    return matches
