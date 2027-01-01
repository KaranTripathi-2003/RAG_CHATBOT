"""Exact arithmetic for the agent, because language models make mistakes with numbers."""
import ast
import math
import operator

_OPERATORS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.Mod: operator.mod, ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos,
}
_FUNCTIONS = {"round": round, "abs": abs, "min": min, "max": max, "sqrt": math.sqrt}
MAX_LENGTH = 300
MAX_POWER = 100


def _value(node: ast.AST) -> float:
    match node:
        case ast.Constant(value=bool()):
            pass
        case ast.Constant(value=int() | float() as number):
            return number
        case ast.BinOp(left, op, right) if type(op) in _OPERATORS:
            a, b = _value(left), _value(right)
            if isinstance(op, ast.Pow) and (abs(b) > MAX_POWER or abs(a) > 1e6):
                raise ValueError("That power is too large.")
            return _OPERATORS[type(op)](a, b)
        case ast.UnaryOp(op, operand) if type(op) in _OPERATORS:
            return _OPERATORS[type(op)](_value(operand))
        case ast.Call(func=ast.Name(id=name), args=args, keywords=[]) if name in _FUNCTIONS:
            return _FUNCTIONS[name](*map(_value, args))
    raise ValueError("Only numbers and arithmetic are allowed.")


def calculate(expression: str) -> str:
    """Evaluate arithmetic such as "(120 - 100) / 100 * 100". Raises ValueError if it can't."""
    if len(expression) > MAX_LENGTH:
        raise ValueError("That expression is too long.")
    try:
        value = _value(ast.parse(expression.strip(), mode="eval").body)
        if isinstance(value, complex) or not math.isfinite(value):
            raise ValueError("The result is not a number.")
    except (SyntaxError, ArithmeticError, TypeError, RecursionError) as error:
        raise ValueError(str(error)) from error
    return str(int(value)) if value == int(value) else str(round(value, 6))
