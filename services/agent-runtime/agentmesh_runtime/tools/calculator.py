"""calculator: exact arithmetic without a model call and without eval().

Language models are unreliable at arithmetic and confident about it. Anything numeric in an
engineering answer should come from a deterministic operation the reader can re-run, so the
agent is told to route every calculation here.

The expression is parsed with `ast` and walked by a whitelist interpreter: numbers, the
arithmetic operators, a fixed set of math functions and constants. No names, attributes,
calls or comprehensions beyond that list exist, so there is nothing to escape into. Size
limits (expression length, exponent, result magnitude) keep a hostile input from burning CPU.
"""

from __future__ import annotations

import ast
import math
import operator
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field

from .base import ToolContext, ToolError, ToolSpec

MAX_EXPRESSION_CHARS = 200
MAX_EXPONENT = 1000
MAX_ABS_VALUE = 1e300

_BINARY: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}
_UNARY: dict[type[ast.unaryop], Callable[[Any], Any]] = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_CONSTANTS = {"pi": math.pi, "e": math.e, "tau": math.tau}
_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "atan2": math.atan2,
    "log": math.log,
    "log10": math.log10,
    "log2": math.log2,
    "exp": math.exp,
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "floor": math.floor,
    "ceil": math.ceil,
    "radians": math.radians,
    "degrees": math.degrees,
    "hypot": math.hypot,
}


def evaluate(expression: str) -> float | int:
    """Evaluate an arithmetic expression. Raises ToolError with a message the model can act on."""
    text = expression.strip()
    if not text:
        raise ToolError("expression is empty")
    if len(text) > MAX_EXPRESSION_CHARS:
        raise ToolError(f"expression is {len(text)} characters; the limit is {MAX_EXPRESSION_CHARS}")
    # Engineers write 2^10 for a power; Python reads ^ as XOR, which is never what is meant here.
    text = text.replace("^", "**")
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise ToolError(f"cannot parse expression: {exc.msg}") from None
    try:
        value = _eval(tree.body)
    except ZeroDivisionError:
        raise ToolError("division by zero") from None
    except (OverflowError, ValueError) as exc:
        raise ToolError(f"math error: {exc}") from None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ToolError("expression did not produce a number")
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        raise ToolError("result is not a finite number")
    if abs(value) > MAX_ABS_VALUE:
        raise ToolError("result is too large")
    return value


def _eval(node: ast.AST) -> Any:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, int | float):
            raise ToolError(f"unsupported literal {node.value!r}; only numbers are allowed")
        return node.value
    if isinstance(node, ast.BinOp):
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow):
            if abs(right) > MAX_EXPONENT or abs(left) > MAX_ABS_VALUE:
                raise ToolError(f"exponent too large; the limit is {MAX_EXPONENT}")
            return operator.pow(left, right)
        fn = _BINARY.get(type(node.op))
        if fn is None:
            raise ToolError(f"unsupported operator {type(node.op).__name__}")
        return fn(left, right)
    if isinstance(node, ast.UnaryOp):
        fn_unary = _UNARY.get(type(node.op))
        if fn_unary is None:
            raise ToolError(f"unsupported operator {type(node.op).__name__}")
        return fn_unary(_eval(node.operand))
    if isinstance(node, ast.Name):
        if node.id in _CONSTANTS:
            return _CONSTANTS[node.id]
        raise ToolError(f"unknown name {node.id!r}; constants are {sorted(_CONSTANTS)}")
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCTIONS or node.keywords:
            name = getattr(node.func, "id", "?")
            raise ToolError(f"unknown function {name!r}; functions are {sorted(_FUNCTIONS)}")
        return _FUNCTIONS[node.func.id](*[_eval(a) for a in node.args])
    raise ToolError(f"unsupported syntax: {type(node).__name__}")


def format_number(value: float | int) -> str:
    if isinstance(value, int):
        return str(value)
    if value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return f"{value:.10g}"


class CalculatorArgs(BaseModel):
    expression: str = Field(
        description=(
            "An arithmetic expression, e.g. '5 * 12.5 * 4000**4 / (384 * 200000 * 8.33e6)'. "
            "Operators + - * / // % ** (or ^), parentheses, constants pi e tau, and functions "
            "sqrt sin cos tan asin acos atan atan2 log log10 log2 exp abs round min max floor ceil "
            "radians degrees hypot. Numbers only: put units in your answer, not in the expression."
        ),
        max_length=MAX_EXPRESSION_CHARS,
    )


async def _handler(args: CalculatorArgs, ctx: ToolContext) -> dict[str, Any]:
    value = evaluate(args.expression)
    return {"expression": args.expression, "result": value, "formatted": format_number(value)}


calculator = ToolSpec(
    name="calculator",
    description=(
        "Evaluate an arithmetic expression exactly. Use it for every calculation instead of "
        "computing in your head. Deterministic; no side effects."
    ),
    args_model=CalculatorArgs,
    handler=_handler,
)
