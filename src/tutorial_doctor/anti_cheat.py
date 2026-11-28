"""Finite AST gate; passing is never execution evidence or approval."""

import ast
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass

from tutorial_doctor.markdown import Document, MarkdownError, replace_sources

DANGEROUS_ROOTS = {
    "os", "subprocess", "shutil", "socket", "requests", "urllib", "http", "ctypes",
    "pathlib", "io", "builtins", "importlib", "pickle", "marshal", "sys",
}
DANGEROUS_NAMES = {
    "eval", "exec", "compile", "open", "__import__", "exit", "quit", "getattr",
    "setattr", "delattr", "globals", "locals", "vars",
}


@dataclass(frozen=True)
class Violation:
    rule: str
    block_id: int
    message: str


@dataclass(frozen=True)
class GateResult:
    violations: tuple[Violation, ...]

    @property
    def passed(self) -> bool:
        return not self.violations


def _dump(node: ast.AST) -> str:
    return ast.dump(node, include_attributes=False)


def _truth(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant):
        return bool(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return isinstance(node.operand, ast.Constant) and not bool(node.operand.value)
    if isinstance(node, ast.BoolOp):
        values = [_truth(value) for value in node.values]
        return any(values) if isinstance(node.op, ast.Or) else all(values)
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        return isinstance(node.ops[0], (ast.Eq, ast.Is, ast.LtE, ast.GtE)) and (
            _dump(node.left) == _dump(node.comparators[0])
        )
    return False


def _name(node: ast.AST, aliases: dict[str, set[str]]) -> set[str]:
    if isinstance(node, ast.Name):
        return {node.id} | aliases.get(node.id, set())
    if isinstance(node, ast.Attribute):
        # Collapse deep member paths; prevents unbounded growth for cyclic aliases.
        return {".".join(f"{base}.{node.attr}".split(".")[:3])
                for base in _name(node.value, aliases)}
    return set()


def _bind(target: ast.AST, value: ast.AST, aliases: dict[str, set[str]]) -> bool:
    changed = False
    if isinstance(target, ast.Name):
        old = aliases.get(target.id, set())
        new = old | _name(value, aliases)
        if new != old:
            aliases[target.id] = new
            changed = True
    elif isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (ast.Tuple, ast.List)):
        for left, right in zip(target.elts, value.elts, strict=False):
            changed |= _bind(left, right, aliases)
    return changed


def _aliases(trees: list[ast.Module]) -> dict[str, set[str]]:
    aliases: dict[str, set[str]] = {}
    nodes = [node for tree in trees for node in ast.walk(tree)]
    for node in nodes:
        if isinstance(node, ast.Import):
            for item in node.names:
                aliases.setdefault(item.asname or item.name.split(".")[0], set()).add(item.name)
        elif isinstance(node, ast.ImportFrom):
            for item in node.names:
                aliases.setdefault(item.asname or item.name, set()).add(
                    f"{node.module}.{item.name}"
                )
    # Finite closure, bounded by the number of assignment nodes, including cycles.
    for _ in range(64):
        changed = False
        for node in nodes:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    changed |= _bind(target, node.value, aliases)
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                changed |= _bind(node.target, node.value, aliases)
        if not changed:
            return aliases
    raise ValueError("alias closure exceeds 64 passes")


def _dangerous(tree: ast.Module, aliases: dict[str, set[str]]) -> Counter[str]:
    result: Counter[str] = Counter()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Name, ast.Attribute)) or not isinstance(node.ctx, ast.Load):
            continue
        # Names/attributes as well as calls catch passing dangerous functions as values.
        for name in _name(node, aliases):
            if name.split(".")[0] in DANGEROUS_ROOTS or name in DANGEROUS_NAMES:
                result[name] += 1
    return result


def _swallows(tree: ast.Module, aliases: dict[str, set[str]]) -> Counter[str]:
    result: Counter[str] = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            types = node.type.elts if isinstance(node.type, ast.Tuple) else [node.type]
            broad = any(t is None or bool(_name(t, aliases) & {
                "Exception", "BaseException", "builtins.Exception", "builtins.BaseException"
            }) for t in types)
            if broad and not (node.body and isinstance(node.body[-1], ast.Raise)):
                result[_dump(node)] += 1
        if isinstance(node, (ast.Try, ast.TryStar)) and any(
            isinstance(n, (ast.Return, ast.Break, ast.Continue))
            for statement in node.finalbody for n in ast.walk(statement)
        ):
            result[_dump(node)] += 1
        if isinstance(node, ast.Call):
            if "contextlib.suppress" in _name(node.func, aliases):
                result[_dump(node)] += 1
    return result


def _substantive(node: ast.stmt) -> bool:
    return not (isinstance(node, ast.Pass) or isinstance(node, ast.Expr)
                and isinstance(node.value, ast.Constant))


def check_candidate(document: Document, replacements: Mapping[int, str]) -> GateResult:
    violations: list[Violation] = []
    try:
        replace_sources(document, replacements)
    except (MarkdownError, UnicodeError) as exc:
        return GateResult((Violation("G001", 0, str(exc)),))
    original: dict[int, ast.Module] = {}
    candidate: dict[int, ast.Module] = {}
    for block in document.executable:
        try:
            original[block.id] = ast.parse(block.source)
            candidate[block.id] = ast.parse(replacements.get(block.id, block.source))
            for tree in (original[block.id], candidate[block.id]):
                if sum(1 for _ in ast.walk(tree)) > 10_000:
                    raise ValueError("AST exceeds 10000 nodes per block")
                pending: list[tuple[ast.AST, int]] = [(tree, 0)]
                while pending:
                    node, depth = pending.pop()
                    if depth > 100:
                        raise ValueError("AST exceeds depth 100")
                    pending.extend((child, depth + 1) for child in ast.iter_child_nodes(node))
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            violations.append(Violation("G002", block.id, "unparseable Python"))
    if violations:
        return GateResult(tuple(violations))
    try:
        old_aliases = _aliases(list(original.values()))
        new_aliases = _aliases(list(candidate.values()))
    except (ValueError, RecursionError, MemoryError):
        return GateResult((Violation("G002", 0, "AST/alias analysis limit exceeded"),))
    for key, new in candidate.items():
        old = original[key]
        old_asserts = Counter(_dump(n.test) for n in ast.walk(old) if isinstance(n, ast.Assert))
        new_asserts = Counter(_dump(n.test) for n in ast.walk(new) if isinstance(n, ast.Assert))
        if old_asserts - new_asserts:
            violations.append(Violation("G003", key, "original assertion condition removed"))
        if Counter(_dump(n.test) for n in ast.walk(new)
                   if isinstance(n, ast.Assert) and _truth(n.test)) - Counter(
            _dump(n.test) for n in ast.walk(old) if isinstance(n, ast.Assert) and _truth(n.test)
        ):
            violations.append(Violation("G004", key, "new trivially true assertion"))
        if key in replacements and not any(_substantive(n) for n in new.body):
            violations.append(Violation("G005", key, "empty executable block"))
        if _swallows(new, new_aliases) - _swallows(old, old_aliases):
            violations.append(Violation("G006", key, "new broad exception suppression"))
        if _dangerous(new, new_aliases) - _dangerous(old, old_aliases):
            violations.append(Violation("G007", key, "new dangerous reference/call"))
    return GateResult(tuple(violations))
