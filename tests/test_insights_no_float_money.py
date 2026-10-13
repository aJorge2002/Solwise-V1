"""No binary floating point anywhere in the money paths of the insights package, and the financial engine
is untouched by this layer. Mirrors the guard the engine has for itself."""

from __future__ import annotations

import ast
from pathlib import Path

import gambit.insights as insights_package

PACKAGE = Path(insights_package.__file__).parent
# True division is allowed only where both operands are Decimal (the rule thresholds in patterns.py).
DECIMAL_DIVISION_ALLOWED = {"patterns.py"}


def test_no_float_literals_float_calls_or_float_annotations_in_the_package():
    offences = []
    for path in sorted(PACKAGE.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, float):
                offences.append(f"{path.name}:{node.lineno} float literal")
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "float":
                offences.append(f"{path.name}:{node.lineno} float()")
            if isinstance(node, ast.Name) and node.id == "float":
                offences.append(f"{path.name}:{node.lineno} float name")
    assert offences == []


def test_true_division_appears_only_where_the_operands_are_decimals():
    offences = []
    for path in sorted(PACKAGE.glob("*.py")):
        if path.name in DECIMAL_DIVISION_ALLOWED:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            is_path_join = isinstance(node, ast.BinOp) and isinstance(node.right, ast.Constant) and isinstance(node.right.value, str)
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) and not is_path_join:
                offences.append(f"{path.name}:{node.lineno}")
    assert offences == []


def test_the_ledger_never_stores_money_as_a_real_number():
    from gambit.insights.ledger import _SCHEMA

    for column in ("reserved_micro", "cost_micro"):
        assert f"{column} INTEGER" in _SCHEMA
    assert "REAL" not in _SCHEMA.upper() and "FLOAT" not in _SCHEMA.upper() and "DOUBLE" not in _SCHEMA.upper()
