"""Read-only AST, BM25 and Git retrieval over a local Python snapshot."""

import ast
import json
import math
import os
import re
import stat
import subprocess
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

from .markdown import CodeBlock, Document

SOURCE_LIMIT = 256 * 1024
TOKEN_LIMIT = 2500
TOKENIZER = "utf8-bytes-v1"
_OID = re.compile(rb"(?:[0-9a-f]{40}|[0-9a-f]{64})\n?\Z")
_WORD = re.compile(r"[^\W_]+(?:_[^\W_]+)*")


@dataclass(frozen=True)
class PrecedingEvidence:
    blocks: tuple[CodeBlock, ...]
    diagnostics: tuple[str, ...]


def preceding_evidence(
    document: Document, failed_id: int, failed_line: int | None = None,
) -> PrecedingEvidence:
    """Follow simple top-level bindings using the definitions visible at each read."""
    bindings: dict[str, tuple[frozenset[int], frozenset[str]]] = {}
    blocks = document.executable
    relevant: set[int] = set()
    diagnostics: set[str] = set()
    for block in blocks:
        if block.id > failed_id:
            break
        try:
            statements = ast.parse(block.source).body
        except (SyntaxError, RecursionError, ValueError):
            diagnostics.add("dynamic_expression")
            bindings.clear()
            continue
        for stmt in statements:
            if block.id == failed_id and failed_line is not None and stmt.lineno > failed_line:
                break
            names: list[str] = []
            expression: ast.AST | None = None
            match stmt:
                case ast.Assign(targets=[ast.Name(id=name)], value=value):
                    names = [name]
                    expression = value
                case ast.ImportFrom(level=0, names=aliases) if all(
                    alias.name != "*" for alias in aliases
                ):
                    names = [alias.asname or alias.name for alias in aliases]
                case ast.Assert():
                    expression = stmt
                case ast.Expr(value=ast.Call(func=ast.Name(id="print"), args=args, keywords=kw)):
                    expression = ast.Tuple(elts=[*args, *(arg.value for arg in kw)], ctx=ast.Load())
                case _:
                    diagnostics.add("dynamic_expression")
                    bindings.clear()
                    continue
            dependencies: set[int] = set()
            issues: set[str] = set()
            if expression is not None:
                synthetic_print_args = isinstance(stmt, ast.Expr)
                for node in ast.walk(expression):
                    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                        sources, inherited = bindings.get(
                            node.id, (frozenset(), frozenset({"missing_definition"})),
                        )
                        dependencies.update(sources)
                        issues.update(inherited)
                    elif isinstance(node, ast.expr) and not isinstance(
                        node, (ast.Name, ast.Constant, ast.BinOp, ast.UnaryOp,
                               ast.BoolOp, ast.Compare),
                    ) and not (synthetic_print_args and node is expression):
                        issues.add("dynamic_expression")
            if block.id == failed_id:
                relevant.update(dependencies)
                diagnostics.update(issues)
            for name in names:
                bindings[name] = (frozenset({block.id, *dependencies}), frozenset(issues))
    return PrecedingEvidence(
        tuple(block for block in reversed(blocks) if block.id in relevant and block.id < failed_id),
        tuple(sorted(diagnostics)),
    )


@dataclass(frozen=True, slots=True)
class SymbolRecord:
    id: str
    qualname: str
    filepath: str
    lineno: int
    signature: str
    doc_head: str


@dataclass(frozen=True, slots=True)
class GitSummary:
    parent: str
    commit: str
    previous_signature: str | None


@dataclass(frozen=True, slots=True)
class Evidence:
    symbol: SymbolRecord
    git: GitSummary | None


@dataclass(slots=True)
class IndexStats:
    files_indexed: int = 0
    oversized: int = 0
    syntax_errors: int = 0
    unreadable: int = 0
    history_status: str = "source_only"


@dataclass(frozen=True, slots=True)
class SearchResult:
    evidence: tuple[Evidence, ...]
    context: str
    context_tokens: int
    truncated: bool = False


def _terms(text: str) -> Iterator[str]:
    for match in _WORD.finditer(text.casefold()):
        word = match.group()
        yield word
        if "_" in word:
            yield from word.split("_")


def _symbols(payload: bytes, filepath: str) -> dict[str, SymbolRecord]:
    tree = ast.parse(payload, filename=filepath)
    # Validate compiler syntax rules that AST parsing alone does not enforce.
    compile(tree, filepath, "exec", dont_inherit=True)
    records: dict[str, SymbolRecord] = {}

    def visit(body: list[ast.stmt], prefix: str = "") -> None:
        for node in body:
            names: list[str]
            doc_head = ""
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names = [node.name]
                doc = ast.get_docstring(node, clean=False) or ""
                doc_head = doc.partition("\n")[0][:240]
                if isinstance(node, ast.ClassDef):
                    bases = [ast.unparse(base) for base in [*node.bases, *node.keywords]]
                    signature = f"class {node.name}({', '.join(bases)})"
                    visit(node.body, f"{prefix}{node.name}.")
                else:
                    marker = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
                    signature = f"{marker} {node.name}({ast.unparse(node.args)})"
                    if node.returns is not None:
                        signature += f" -> {ast.unparse(node.returns)}"
            elif isinstance(node, ast.Assign):
                names = [target.id for target in node.targets if isinstance(target, ast.Name)]
                signature = ast.unparse(node)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                names = [node.target.id]
                signature = ast.unparse(node)
            else:
                continue
            for name in names:
                qualname = prefix + name
                records[qualname] = SymbolRecord(
                    f"{filepath}::{qualname}", qualname, filepath, node.lineno,
                    signature[:1024], doc_head,
                )

    visit(tree.body)
    return records


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _git(repo: Path, *args: str) -> bytes | None:
    # Ignore inherited repository overrides and prevent fetching missing Git objects.
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    try:
        result = subprocess.run(
            ["git", "--no-replace-objects", "--no-optional-locks", "-C", str(repo), *args],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def _rev(repo: Path, ref: str) -> str | None:
    output = _git(repo, "rev-parse", "--verify", "--end-of-options", ref)
    return output.strip().decode("ascii") if output and _OID.fullmatch(output) else None


def _blob(repo: Path, oid: str, filepath: str) -> tuple[str | None, bytes | None]:
    blob = _rev(repo, f"{oid}:{filepath}")
    if blob is None:
        return None, None
    size = _git(repo, "cat-file", "-s", blob)
    if size is None or not size.strip().isdigit() or int(size) > SOURCE_LIMIT:
        return blob, None
    payload = _git(repo, "cat-file", "blob", blob)
    return blob, payload


def _history(repo: Path, parent: str, commit: str, filepath: str) -> dict[str, Evidence]:
    old_oid, old_bytes = _blob(repo, parent, filepath)
    new_oid, new_bytes = _blob(repo, commit, filepath)
    if old_oid == new_oid or new_bytes is None or (old_oid and old_bytes is None):
        return {}
    try:
        previous = _symbols(old_bytes, filepath) if old_bytes is not None else {}
        current = _symbols(new_bytes, filepath)
    except (SyntaxError, ValueError, RecursionError):
        return {}
    removed = {record.lineno: record for name, record in previous.items() if name not in current}
    changes = {}
    for name, record in current.items():
        old = previous.get(name)
        if old is None:
            # A same-line scalar rename with an unchanged right-hand side is a historical hint.
            candidate = removed.get(record.lineno)
            lhs, separator, rhs = record.signature.partition(" = ")
            if candidate is not None and separator and lhs == name and (
                candidate.signature == f"{candidate.qualname} = {rhs}"
            ):
                old = candidate
        if old is None or old.signature != record.signature or old.doc_head != record.doc_head:
            summary = GitSummary(parent, commit, old.signature if old else None)
            changes[name] = Evidence(record, summary)
    return changes


class RetrievalIndex:
    """An in-memory BM25 index. Source trees and AST nodes are never retained."""

    def __init__(self, records: list[Evidence], stats: IndexStats) -> None:
        self.stats = stats
        self._records = records
        self._lengths: list[int] = []
        self._postings: dict[str, list[tuple[int, int]]] = {}
        for pos, item in enumerate(records):
            symbol = item.symbol
            historical = (item.git.previous_signature or "") if item.git else ""
            counts = Counter(_terms(" ".join((
                symbol.qualname, symbol.filepath, symbol.signature, symbol.doc_head, historical,
            ))))
            self._lengths.append(counts.total())
            for term, count in counts.items():
                self._postings.setdefault(term, []).append((pos, count))
        self._average = sum(self._lengths) / max(1, len(records))

    def search(
        self, failed_source: str, exception: str, token_budget: int = TOKEN_LIMIT,
        *, paths: frozenset[str] | None = None,
    ) -> SearchResult:
        if not 0 <= token_budget <= TOKEN_LIMIT:
            raise ValueError("token budget must be between 0 and 2500")
        scores: dict[int, float] = {}
        total = len(self._records)
        for term in sorted(set(_terms(f"{failed_source}\n{exception}"))):
            postings = self._postings.get(term, [])
            idf = math.log1p((total - len(postings) + 0.5) / (len(postings) + 0.5))
            for pos, frequency in postings:
                normalizer = 1.5 * (0.25 + 0.75 * self._lengths[pos] / self._average)
                scores[pos] = scores.get(pos, 0.0) + idf * frequency * 2.5 / (
                    frequency + normalizer
                )
        evidence = []
        lines = []
        used = 0
        truncated = False
        for pos in sorted(scores, key=lambda pos: (-scores[pos], self._records[pos].symbol.id)):
            record = self._records[pos]
            if paths is not None and record.symbol.filepath not in paths:
                continue
            line = json.dumps(asdict(record), ensure_ascii=False, separators=(",", ":")) + "\n"
            encoded = line.encode("utf-8", "backslashreplace")
            size = len(encoded)
            if used + size <= token_budget:
                lines.append(encoded.decode("utf-8"))
                evidence.append(record)
                used += size
            else:
                truncated = True
        return SearchResult(tuple(evidence), "".join(lines), used, truncated)


def build_index(repo: Path) -> RetrievalIndex:
    repo = repo.resolve(strict=True)
    if not repo.is_dir():
        raise NotADirectoryError(repo)
    stats = IndexStats()
    prefix = _git(repo, "rev-parse", "--show-prefix")
    commit = _rev(repo, "HEAD^{commit}") if prefix in (b"\n", b"\r\n") else None
    parent = _rev(repo, f"{commit}^1") if commit else None
    if commit and parent:
        stats.history_status = "git"

    def on_error(_: OSError) -> None:
        stats.unreadable += 1

    records: list[Evidence] = []
    # Sorted traversal plus an ID tie-breaker keeps repeated retrieval byte-identical.
    for root, dirs, files in os.walk(repo, onerror=on_error):
        folder = Path(root)
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not _is_link(folder / d))
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            path = folder / name
            try:
                if _is_link(path) or not stat.S_ISREG(path.stat().st_mode):
                    stats.unreadable += 1
                    continue
                with path.open("rb") as stream:
                    payload = stream.read(SOURCE_LIMIT + 1)
            except OSError:
                stats.unreadable += 1
                continue
            if len(payload) > SOURCE_LIMIT:
                stats.oversized += 1
                continue
            filepath = path.relative_to(repo).as_posix()
            try:
                symbols = _symbols(payload, filepath)
            except (SyntaxError, ValueError, RecursionError):
                stats.syntax_errors += 1
                continue
            stats.files_indexed += 1
            history = _history(repo, parent, commit, filepath) if parent and commit else {}
            for key, symbol in symbols.items():
                from_git = history.get(key)
                summary = from_git.git if from_git and from_git.symbol == symbol else None
                records.append(Evidence(symbol, summary))
    return RetrievalIndex(records, stats)
