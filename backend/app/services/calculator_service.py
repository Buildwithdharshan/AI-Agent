from __future__ import annotations

import ast
import math
import operator
import re
from typing import Any, Callable

MAX_EXPRESSION_LENGTH = 300
MAX_EXPONENT = 1000
MAX_FACTORIAL_N = 170

_BINARY_OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_UNARY_OPS: dict[type[ast.unaryop], Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_SAFE_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "abs": abs,
    "round": round,
    "sqrt": math.sqrt,
    "cbrt": lambda x: math.copysign(abs(x) ** (1 / 3), x),
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "radians": math.radians,
    "degrees": math.degrees,
    "log": math.log,
    "ln": math.log,
    "log10": math.log10,
    "log2": math.log2,
    "exp": math.exp,
    "floor": math.floor,
    "ceil": math.ceil,
    "factorial": lambda n: math.factorial(int(n))
    if float(n).is_integer() and 0 <= int(n) <= MAX_FACTORIAL_N
    else (_ for _ in ()).throw(ValueError(f"factorial requires integer in [0, {MAX_FACTORIAL_N}]")),
    "pow": math.pow,
    "min": min,
    "max": max,
    "sum": sum,
}

_SAFE_CONSTANTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
    "tau": math.tau,
}


class CalculationError(ValueError):
    """Raised when an expression is invalid, unsafe, or mathematically undefined."""


def _normalize_expression(expr: str) -> str:
    s = expr.strip()
    # Friendly math symbols
    s = s.replace("×", "*").replace("÷", "/").replace("−", "-").replace("–", "-")
    s = s.replace("^", "**")
    # Strip thousands-separator commas inside numbers (e.g. 1,000) without breaking function arg commas (round(pi, 2))
    s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)
    # Support "X% of Y" -> "(X/100)*Y"
    s = re.sub(
        r"(\d+(?:\.\d+)?)\s*%\s*of\s*(\d+(?:\.\d+)?)",
        r"((\1 / 100) * \2)",
        s,
        flags=re.IGNORECASE,
    )
    # Support trailing percent "15%" -> "(15/100)" WITHOUT breaking modulo expressions like "10 % 3"
    s = re.sub(r"(\d+(?:\.\d+)?)\s*%(?!\s*[\d(a-zA-Z.])", r"(\1 / 100)", s)
    # Support "square root of X"
    s = re.sub(r"square\s+root\s+of\s+([0-9.]+)", r"sqrt(\1)", s, flags=re.IGNORECASE)
    return s


def _eval_node(node: ast.AST) -> Any:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise CalculationError("Only numeric constants are allowed.")
        return node.value

    if isinstance(node, ast.Name):
        key = node.id.lower()
        if key in _SAFE_CONSTANTS:
            return _SAFE_CONSTANTS[key]
        raise CalculationError(f"Unknown identifier: '{node.id}'.")

    if isinstance(node, ast.UnaryOp):
        op_fn = _UNARY_OPS.get(type(node.op))
        if op_fn is None:
            raise CalculationError("Unsupported unary operator.")
        return op_fn(_eval_node(node.operand))

    if isinstance(node, ast.BinOp):
        op_fn = _BINARY_OPS.get(type(node.op))
        if op_fn is None:
            raise CalculationError("Unsupported binary operator.")
        left = _eval_node(node.left)
        right = _eval_node(node.right)
        if isinstance(node.op, ast.Pow):
            if abs(right) > MAX_EXPONENT:
                raise CalculationError(f"Exponent exceeds safe limit ({MAX_EXPONENT}).")
            if abs(left) > 1e100 and right > 2:
                raise CalculationError("Power operation would overflow safe limits.")
        try:
            return op_fn(left, right)
        except ZeroDivisionError as exc:
            raise CalculationError("Division by zero is undefined.") from exc
        except OverflowError as exc:
            raise CalculationError("Calculation result overflowed numeric limits.") from exc

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise CalculationError("Attribute or nested function calls are not allowed.")
        fn_name = node.func.id.lower()
        fn = _SAFE_FUNCTIONS.get(fn_name)
        if fn is None:
            raise CalculationError(f"Function '{node.func.id}' is not allowed.")
        if node.keywords:
            raise CalculationError("Keyword arguments are not supported.")
        args = [_eval_node(arg) for arg in node.args]
        try:
            return fn(*args)
        except (ValueError, TypeError, OverflowError) as exc:
            raise CalculationError(str(exc)) from exc

    raise CalculationError(f"Unsupported syntax element: {type(node).__name__}.")


def safe_calculate(expression: str) -> dict[str, Any]:
    """Safely evaluate an arithmetic/scientific expression using Python's AST (no eval)."""
    if not expression or not expression.strip():
        raise CalculationError("Expression cannot be empty.")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise CalculationError(f"Expression exceeds maximum length of {MAX_EXPRESSION_LENGTH} characters.")

    normalized = _normalize_expression(expression)
    try:
        tree = ast.parse(normalized, mode="eval")
    except SyntaxError as exc:
        raise CalculationError(f"Invalid mathematical expression: {exc.msg}") from exc

    result = _eval_node(tree)
    if isinstance(result, float):
        if not math.isfinite(result):
            raise CalculationError("Result is not a finite number.")
        # Clean floating point noise (e.g. 0.1 + 0.2 -> 0.3)
        rounded = int(result) if result.is_integer() and abs(result) < 1e15 else round(result, 10)
        display_result = rounded
    else:
        display_result = result

    return {
        "expression": expression.strip(),
        "normalized_expression": normalized,
        "result": display_result,
        "formatted": f"{expression.strip()} = {display_result}",
    }
