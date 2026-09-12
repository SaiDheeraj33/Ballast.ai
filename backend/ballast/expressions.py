"""A tiny, safe, deterministic expression language used by workflow templates.

Templates reference data with expressions such as::

    "=steps.policy.output.decision == 'review'"
    "=[input.company_name] + (input.directors or [])"

Expressions are parsed with Python's ``ast`` module and evaluated by a whitelist interpreter:
no attribute access on Python objects, no imports, no lambdas, no comprehensions, no ``**``.
Attribute access is translated into dictionary lookups and missing keys resolve to ``None``,
which keeps templates robust when optional steps are skipped.

This module is pure and side-effect free so it can run inside the Temporal workflow sandbox.
"""

from __future__ import annotations

import ast
import operator
from typing import Any

MAX_EXPRESSION_LENGTH = 500
MAX_SEQUENCE_RESULT = 10_000

ROOT_NAMES = ("input", "steps", "config", "execution")

_FUNCTIONS: dict[str, Any] = {
    "len": lambda v: len(v) if v is not None else 0,
    "any": lambda v: any(v or []),
    "all": lambda v: all(v or []),
    "min": min,
    "max": max,
    "abs": abs,
    "round": round,
    "str": lambda v: "" if v is None else str(v),
    "int": lambda v: int(v) if v is not None else 0,
    "float": lambda v: float(v) if v is not None else 0.0,
    "bool": bool,
    "lower": lambda v: str(v or "").lower(),
    "upper": lambda v: str(v or "").upper(),
    "contains": lambda haystack, needle: (needle in haystack) if haystack is not None else False,
    "default": lambda value, fallback: fallback if value is None else value,
    "join": lambda items, sep=", ": sep.join(str(i) for i in (items or [])),
}

_LITERAL_NAMES = {"true": True, "false": False, "null": None, "none": None, "True": True, "False": False, "None": None}

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}

_CMP_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b if b is not None else False,
    ast.NotIn: lambda a, b: a not in b if b is not None else True,
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
}

_ALLOWED_NODES = (
    ast.Expression,
    ast.BoolOp,
    ast.And,
    ast.Or,
    ast.UnaryOp,
    ast.Not,
    ast.USub,
    ast.UAdd,
    ast.BinOp,
    ast.Compare,
    ast.Name,
    ast.Load,
    ast.Attribute,
    ast.Subscript,
    ast.Constant,
    ast.List,
    ast.Tuple,
    ast.Dict,
    ast.Call,
    ast.IfExp,
    *tuple(_BIN_OPS.keys()),
    *tuple(_CMP_OPS.keys()),
)


class ExpressionError(ValueError):
    pass


def is_expression(value: Any) -> bool:
    return isinstance(value, str) and value.startswith("=")


def compile_expression(expr: str) -> ast.Expression:
    source = expr[1:] if expr.startswith("=") else expr
    source = source.strip()
    if not source:
        raise ExpressionError("Empty expression")
    if len(source) > MAX_EXPRESSION_LENGTH:
        raise ExpressionError(f"Expression longer than {MAX_EXPRESSION_LENGTH} characters")
    try:
        tree = ast.parse(source, mode="eval")
    except SyntaxError as exc:
        raise ExpressionError(f"Invalid expression syntax: {exc.msg}") from exc
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise ExpressionError(f"Unsupported syntax in expression: {type(node).__name__}")
        if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            raise ExpressionError("Private attribute access is not allowed")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCTIONS:
                raise ExpressionError("Only whitelisted functions may be called: " + ", ".join(sorted(_FUNCTIONS)))
            if node.keywords:
                raise ExpressionError("Keyword arguments are not supported")
    return tree


def referenced_paths(expr: str) -> set[tuple[str, ...]]:
    """Return the dotted roots referenced by an expression, e.g. {("steps", "crm"), ("input",)}."""
    tree = compile_expression(expr)
    paths: set[tuple[str, ...]] = set()

    def chain(node: ast.AST) -> list[str] | None:
        if isinstance(node, ast.Name):
            return [node.id]
        if isinstance(node, ast.Attribute):
            base = chain(node.value)
            return None if base is None else [*base, node.attr]
        if isinstance(node, ast.Subscript):
            base = chain(node.value)
            if base is not None and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
                return [*base, node.slice.value]
            return base
        return None

    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute | ast.Subscript | ast.Name):
            c = chain(node)
            if c and c[0] in ROOT_NAMES:
                paths.add(tuple(c[:2]))
    return paths


def _lookup(obj: Any, key: Any) -> Any:
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(key)
    if isinstance(obj, list | tuple) and isinstance(key, int):
        return obj[key] if -len(obj) <= key < len(obj) else None
    return None


def _guard_size(value: Any) -> Any:
    if isinstance(value, str | list | tuple) and len(value) > MAX_SEQUENCE_RESULT:
        raise ExpressionError("Expression result too large")
    return value


def _eval(node: ast.AST, ctx: dict[str, Any]) -> Any:
    if isinstance(node, ast.Expression):
        return _eval(node.body, ctx)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in ctx:
            return ctx[node.id]
        if node.id in _LITERAL_NAMES:
            return _LITERAL_NAMES[node.id]
        raise ExpressionError(f"Unknown name '{node.id}'")
    if isinstance(node, ast.Attribute):
        return _lookup(_eval(node.value, ctx), node.attr)
    if isinstance(node, ast.Subscript):
        return _lookup(_eval(node.value, ctx), _eval(node.slice, ctx))
    if isinstance(node, ast.List | ast.Tuple):
        return _guard_size([_eval(e, ctx) for e in node.elts])
    if isinstance(node, ast.Dict):
        return {_eval(k, ctx): _eval(v, ctx) for k, v in zip(node.keys, node.values, strict=True) if k is not None}
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            result: Any = True
            for value in node.values:
                result = _eval(value, ctx)
                if not result:
                    return result
            return result
        result = False
        for value in node.values:
            result = _eval(value, ctx)
            if result:
                return result
        return result
    if isinstance(node, ast.UnaryOp):
        operand = _eval(node.operand, ctx)
        if isinstance(node.op, ast.Not):
            return not operand
        if isinstance(node.op, ast.USub):
            return -(operand or 0)
        return +(operand or 0)
    if isinstance(node, ast.BinOp):
        left, right = _eval(node.left, ctx), _eval(node.right, ctx)
        if isinstance(node.op, ast.Mult) and (isinstance(left, str | list) or isinstance(right, str | list)):
            raise ExpressionError("Sequence repetition is not allowed")
        try:
            return _guard_size(_BIN_OPS[type(node.op)](left, right))
        except (TypeError, ZeroDivisionError) as exc:
            raise ExpressionError(f"Invalid operation: {exc}") from exc
    if isinstance(node, ast.Compare):
        left = _eval(node.left, ctx)
        for op, comparator in zip(node.ops, node.comparators, strict=True):
            right = _eval(comparator, ctx)
            try:
                ok = _CMP_OPS[type(op)](left, right)
            except TypeError:
                ok = False  # e.g. None < 5 -> False rather than an exception
            if not ok:
                return False
            left = right
        return True
    if isinstance(node, ast.IfExp):
        return _eval(node.body, ctx) if _eval(node.test, ctx) else _eval(node.orelse, ctx)
    if isinstance(node, ast.Call):
        fn = _FUNCTIONS[node.func.id]  # type: ignore[union-attr]
        args = [_eval(a, ctx) for a in node.args]
        try:
            return _guard_size(fn(*args))
        except (TypeError, ValueError) as exc:
            raise ExpressionError(f"{node.func.id}() failed: {exc}") from exc  # type: ignore[union-attr]
    raise ExpressionError(f"Unsupported node {type(node).__name__}")


def evaluate(expr: str, context: dict[str, Any]) -> Any:
    return _eval(compile_expression(expr), context)


def resolve(value: Any, context: dict[str, Any]) -> Any:
    """Recursively resolve ``=expression`` strings inside dicts / lists. Other values pass through."""
    if is_expression(value):
        return evaluate(value, context)
    if isinstance(value, dict):
        return {k: resolve(v, context) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, context) for v in value]
    return value
