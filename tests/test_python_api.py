"""Pruebas de la extracción y comparación de la API pública con ``ast``."""

from __future__ import annotations

import pytest

from agente_versionado.analyzer.models import BumpLevel
from agente_versionado.analyzer.python_api import (
    ApiParseError,
    compare_modules,
    parse_module_api,
)


def _diff(before: str | None, after: str | None, module: str = "app.py"):
    before_api = parse_module_api(before) if before is not None else None
    after_api = parse_module_api(after) if after is not None else None
    return compare_modules(before_api, after_api, module)


def test_parse_module_extracts_public_functions_and_classes() -> None:
    api = parse_module_api(
        "def publica(a, b=1):\n    return a + b\n"
        "def _privada():\n    pass\n"
        "class Servicio:\n    def __init__(self, x):\n        self.x = x\n"
        "    def correr(self, y=2):\n        return self.x + y\n"
        "    def _oculto(self):\n        pass\n"
    )

    assert set(api.functions) == {"publica", "_privada"}
    assert set(api.classes) == {"Servicio"}
    assert set(api.classes["Servicio"].methods) == {"__init__", "correr", "_oculto"}
    correr = api.classes["Servicio"].methods["correr"]
    assert [(p.name, p.required) for p in correr.params] == [("self", True), ("y", False)]


def test_invalid_python_raises() -> None:
    with pytest.raises(ApiParseError):
        parse_module_api("def roto(:\n")


def test_added_function_is_minor() -> None:
    changes = _diff("def a():\n    return 1\n", "def a():\n    return 1\ndef b():\n    return 2\n")

    assert [c.impact for c in changes] == [BumpLevel.MINOR]
    assert changes[0].kind == "funcion_agregada"
    assert "b" in changes[0].description


def test_removed_function_is_major() -> None:
    changes = _diff("def a():\n    return 1\n", "")

    assert [c.impact for c in changes] == [BumpLevel.MAJOR]
    assert changes[0].kind == "funcion_eliminada"


def test_private_function_change_is_ignored() -> None:
    changes = _diff("def _a():\n    return 1\n", "def _a():\n    return 2\n")

    assert changes == []


def test_exported_all_limits_public_api() -> None:
    before = '__all__ = ["a"]\ndef a():\n    return 1\ndef b():\n    return 2\n'
    after = '__all__ = ["a"]\ndef a():\n    return 1\ndef b():\n    return 3\n'

    assert _diff(before, after) == []


def test_rename_detected_by_identical_body() -> None:
    before = "def calcular_total(items):\n    return sum(item.precio for item in items)\n"
    after = "def totalizar(items):\n    return sum(item.precio for item in items)\n"

    changes = _diff(before, after)

    assert [c.kind for c in changes] == ["funcion_renombrada"]
    assert changes[0].impact is BumpLevel.MAJOR
    assert "calcular_total" in changes[0].description
    assert "totalizar" in changes[0].description


def test_body_change_without_signature_change_is_patch() -> None:
    changes = _diff(
        "def suma(a, b):\n    return a + b\n",
        "def suma(a, b):\n    return b + a\n",
    )

    assert [c.impact for c in changes] == [BumpLevel.PATCH]
    assert changes[0].kind == "cuerpo"


def test_docstring_change_is_not_body_change() -> None:
    changes = _diff(
        'def suma(a, b):\n    """Suma."""\n    return a + b\n',
        'def suma(a, b):\n    """Suma dos números."""\n    return a + b\n',
    )

    assert changes == []


def test_added_optional_parameter_is_minor() -> None:
    changes = _diff(
        "def conectar(host):\n    return host\n",
        "def conectar(host, puerto=80):\n    return f'{host}:{puerto}'\n",
    )

    assert [c.kind for c in changes] == ["parametro_opcional_agregado"]
    assert changes[0].impact is BumpLevel.MINOR


def test_added_required_parameter_is_major() -> None:
    changes = _diff(
        "def conectar(host):\n    return host\n",
        "def conectar(host, puerto):\n    return f'{host}:{puerto}'\n",
    )

    assert [c.kind for c in changes] == ["parametro_obligatorio_agregado"]
    assert changes[0].impact is BumpLevel.MAJOR


def test_removed_parameter_is_major() -> None:
    changes = _diff(
        "def conectar(host, puerto=80):\n    return host\n",
        "def conectar(host):\n    return host\n",
    )

    assert [c.kind for c in changes] == ["parametro_eliminado"]
    assert changes[0].impact is BumpLevel.MAJOR


def test_parameter_becomes_required_is_major() -> None:
    changes = _diff(
        "def conectar(host, puerto=80):\n    return host\n",
        "def conectar(host, puerto):\n    return host\n",
    )

    assert [c.kind for c in changes] == ["parametro_obligatorio"]
    assert changes[0].impact is BumpLevel.MAJOR


def test_default_value_change_is_patch() -> None:
    changes = _diff(
        "def conectar(host, puerto=80):\n    return host\n",
        "def conectar(host, puerto=443):\n    return host\n",
    )

    assert [c.kind for c in changes] == ["valor_por_defecto"]
    assert changes[0].impact is BumpLevel.PATCH


def test_parameter_kind_change_is_major() -> None:
    changes = _diff(
        "def f(a):\n    return a\n",
        "def f(*, a):\n    return a\n",
    )

    assert [c.kind for c in changes] == ["parametro_rediseñado"]
    assert changes[0].impact is BumpLevel.MAJOR


def test_async_change_is_major() -> None:
    changes = _diff(
        "def descargar():\n    return 1\n",
        "async def descargar():\n    return 1\n",
    )

    assert [c.kind for c in changes] == ["firma"]
    assert changes[0].impact is BumpLevel.MAJOR


def test_posonly_defaults_align_with_their_own_parameters() -> None:
    api = parse_module_api("def f(a, /, b=2, c=3):\n    return a + b + c\n")

    params = api.functions["f"].params

    assert [(p.name, p.required) for p in params] == [
        ("a", True),
        ("b", False),
        ("c", False),
    ]
    assert params[0].default_dump is None


def test_change_in_posonly_default_is_patch() -> None:
    changes = _diff(
        "def f(a=1, /, b=2):\n    return a + b\n",
        "def f(a=1, /, b=3):\n    return a + b\n",
    )

    assert [c.kind for c in changes] == ["valor_por_defecto"]
    assert changes[0].impact is BumpLevel.PATCH
    assert "'b'" in changes[0].description


def test_class_and_method_changes() -> None:
    before = (
        "class Cliente:\n"
        "    def enviar(self, datos):\n        return datos\n"
        "    def cerrar(self):\n        return None\n"
    )
    after = (
        "class Cliente:\n"
        "    def enviar(self, datos):\n        return datos\n"
        "    def reconectar(self):\n        return True\n"
    )

    changes = _diff(before, after)

    kinds = {change.kind for change in changes}
    assert kinds == {"metodo_eliminado", "metodo_agregado"}
    impacts = {change.kind: change.impact for change in changes}
    assert impacts["metodo_eliminado"] is BumpLevel.MAJOR
    assert impacts["metodo_agregado"] is BumpLevel.MINOR


def test_module_added_and_removed() -> None:
    added = _diff(None, "def a():\n    return 1\n", "nuevo.py")
    removed = _diff("def a():\n    return 1\n", None, "viejo.py")

    assert [c.kind for c in added] == ["modulo_agregado"]
    assert added[0].impact is BumpLevel.MINOR
    assert [c.kind for c in removed] == ["modulo_eliminado"]
    assert removed[0].impact is BumpLevel.MAJOR
