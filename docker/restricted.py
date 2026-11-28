"""Evaluate the S03 scalar language inside the container."""

import ast
import operator
import os
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

type Scalar = bool | int | float | str | None
type Variables = dict[str, Scalar]

REPO = Path("/repo")
MODULE_LIMIT = 256 * 1024
RESERVED = {"print", "__debug__"}
BINARY: dict[type[ast.operator], Callable[[Any, Any], object]] = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
}
COMPARE: dict[type[ast.cmpop], Callable[[Any, Any], bool]] = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
    ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
    ast.Is: operator.is_, ast.IsNot: operator.is_not,
}
UNARY: dict[type[ast.unaryop], Callable[[Any], object]] = {
    ast.UAdd: operator.pos, ast.USub: operator.neg, ast.Not: operator.not_,
}
NODES = {
    ast.Module, ast.Assign, ast.Name, ast.Load, ast.Store, ast.Constant,
    ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.And, ast.Or,
    ast.Expr, ast.Call, ast.keyword, ast.Pass, ast.If, ast.While,
    ast.Assert, ast.ImportFrom, ast.alias, *BINARY, *COMPARE, *UNARY,
}


class UnsupportedSyntax(ValueError):
    """A program uses syntax outside the supported language."""

    def __init__(self, message: str, node: ast.AST | None = None) -> None:
        super().__init__(message)
        self.lineno: int | None = getattr(node, "lineno", None)
        self.module_path: str | None = None


def scalar(value: object, node: ast.AST | None = None) -> Scalar:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    raise UnsupportedSyntax("unsupported scalar", node)


def expression(node: ast.expr, variables: Variables) -> Scalar:
    match node:
        case ast.Constant(value=value):
            return scalar(value)
        case ast.Name(id=name):
            if name not in variables:
                raise NameError(f"undefined name {name}")
            return variables[name]
        case ast.BinOp(left=left, op=op, right=right):
            lhs = expression(left, variables)
            rhs = expression(right, variables)
            return scalar(BINARY[type(op)](lhs, rhs))
        case ast.UnaryOp(op=op, operand=operand):
            return scalar(UNARY[type(op)](expression(operand, variables)))
        case ast.BoolOp(op=op, values=values):
            for item in values[:-1]:
                value = expression(item, variables)
                if bool(value) == isinstance(op, ast.Or):
                    return value
            return expression(values[-1], variables)
        case ast.Compare(left=left, ops=ops, comparators=comparators):
            current = expression(left, variables)
            for comparison, comparator in zip(ops, comparators, strict=True):
                following = expression(comparator, variables)
                if not COMPARE[type(comparison)](current, following):
                    return False
                current = following
            return True
        case _:
            raise UnsupportedSyntax(type(node).__name__)


def parse(source: str, *, module: bool = False) -> ast.Module:
    tree = ast.parse(source)
    print_calls = {node.value for node in ast.walk(tree) if isinstance(node, ast.Expr)}
    for node in ast.walk(tree):
        if type(node) not in NODES:
            raise UnsupportedSyntax(type(node).__name__, node)
        match node:
            case ast.Assign(targets=[ast.Name(id=target)]) if target not in RESERVED:
                pass
            case ast.Assign():
                raise UnsupportedSyntax("single name assignment required", node)
            case ast.Call(func=ast.Name(id="print"), keywords=keywords) if node in print_calls:
                if module or (
                    keywords and (
                        len(keywords) != 1 or keywords[0].arg != "file"
                        or not isinstance(keywords[0].value, ast.Constant)
                        or keywords[0].value.value not in ("stdout", "stderr")
                    )
                ):
                    raise UnsupportedSyntax("unsupported print arguments", node)
            case ast.Call():
                raise UnsupportedSyntax("unsupported call", node)
            case ast.ImportFrom(module=name, level=0, names=names):
                if module or name is None or not name.isidentifier():
                    raise UnsupportedSyntax("flat repository module required", node)
                if any(
                    not alias.name.isidentifier() or (alias.asname or alias.name) in RESERVED
                    for alias in names
                ):
                    raise UnsupportedSyntax("explicit imported names required", node)
            case ast.ImportFrom():
                raise UnsupportedSyntax("unsupported import", node)
            case ast.While(orelse=[_, *_]):
                raise UnsupportedSyntax("while else is unsupported", node)
            case ast.Constant(value=value):
                scalar(value, node)
    return tree


def load_module(name: str) -> Variables:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    root_fd = os.open(REPO, flags)
    try:
        try:
            src_fd = os.open("src", flags, dir_fd=root_fd)
        except FileNotFoundError:
            src_fd = None
        try:
            data, path = read_module(name, src_fd, root_fd)
        finally:
            if src_fd is not None:
                os.close(src_fd)
    except OSError as error:
        raise UnsupportedSyntax("repository module path cannot be opened safely") from error
    finally:
        os.close(root_fd)
    variables: Variables = {}
    try:
        for statement in parse(data.decode("utf-8"), module=True).body:
            match statement:
                case ast.Assign(targets=[ast.Name(id=target)], value=value):
                    variables[target] = expression(value, variables)
                case ast.Expr(value=ast.Constant(value=str())):
                    pass
                case _:
                    raise UnsupportedSyntax(
                        "repository module supports only scalar assignments", statement,
                    )
    except UnsupportedSyntax as error:
        error.module_path = path
        raise
    return variables


def read_module(name: str, src_fd: int | None, root_fd: int) -> tuple[bytes, str]:
    for directory in (src_fd, root_fd):
        if directory is None:
            continue
        try:
            fd = os.open(
                f"{name}.py", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
            )
        except FileNotFoundError:
            continue
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise UnsupportedSyntax("repository module must be a regular file")
            data = stream.read(MODULE_LIMIT + 1)
        if len(data) > MODULE_LIMIT:
            raise UnsupportedSyntax("repository module exceeds byte limit")
        prefix = "src/" if directory == src_fd else ""
        return data, f"{prefix}{name}.py"
    raise ModuleNotFoundError("repository module is missing")


class Interpreter:
    def __init__(self) -> None:
        self.variables: Variables = {}
        self.modules: dict[str, Variables] = {}
        self.lineno: int | None = None

    def execute(
        self, body: list[ast.stmt], output: Callable[[str, str], None]
    ) -> None:
        variables = self.variables
        for statement in body:
            self.lineno = statement.lineno
            match statement:
                case ast.Assign(targets=[ast.Name(id=name)], value=value):
                    variables[name] = expression(value, variables)
                case ast.If(test=test, body=then, orelse=otherwise):
                    self.execute(then if expression(test, variables) else otherwise, output)
                case ast.While(test=test, body=loop):
                    while expression(test, variables):
                        self.execute(loop, output)
                        self.lineno = statement.lineno
                case ast.Assert(test=test, msg=msg):
                    if not expression(test, variables):
                        raise AssertionError(expression(msg, variables) if msg else "")
                case ast.ImportFrom(module=name, names=names) if name is not None:
                    if name not in self.modules:
                        try:
                            self.modules[name] = load_module(name)
                        except SyntaxError as error:
                            error.lineno = statement.lineno
                            raise
                    for alias in names:
                        if alias.name not in self.modules[name]:
                            raise ImportError(f"undefined repository symbol {alias.name}")
                        variables[alias.asname or alias.name] = self.modules[name][alias.name]
                case ast.Expr(value=ast.Call(args=args, keywords=keywords)):
                    # Evaluate arguments before emitting output, as Python print does.
                    values = [expression(arg, variables) for arg in args]
                    destination = keywords[0].value if keywords else None
                    channel = "stderr" if (
                        isinstance(destination, ast.Constant) and destination.value == "stderr"
                    ) else "stdout"
                    for index, item in enumerate(values):
                        if index:
                            output(channel, " ")
                        output(channel, item if isinstance(item, str) else str(item))
                    output(channel, "\n")
                case ast.Expr(value=value):
                    expression(value, variables)
                case ast.Pass():
                    pass
                case _:
                    raise UnsupportedSyntax(type(statement).__name__)
