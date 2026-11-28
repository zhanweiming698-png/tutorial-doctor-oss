"""Reversible Markdown slices. This module never executes tutorial source."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from markdown_it import MarkdownIt

MAX_BYTES = 1024 * 1024
MAX_BLOCKS = 20


class MarkdownError(ValueError):
    """Invalid or unsupported document/candidate."""


@dataclass(frozen=True)
class CodeBlock:
    id: int
    language: str
    content_start: int
    content_end: int
    fence_start: int
    fence_end: int
    source: str
    skip: bool
    indent: int
    marker: str
    newline: bytes


@dataclass(frozen=True)
class Document:
    raw: bytes
    blocks: tuple[CodeBlock, ...]

    @property
    def executable(self) -> tuple[CodeBlock, ...]:
        return tuple(b for b in self.blocks if not b.skip)

    @property
    def summary(self) -> str:
        return f"{len(self.executable)} executable Python blocks"


def read_document(repo: Path, path: Path) -> Document:
    """Resolve links before reading; bounded read, no writes (S06 owns apply)."""
    root = repo.resolve(strict=True)
    target = (root / path).resolve(strict=True)
    if not target.is_relative_to(root) or target.suffix.lower() != ".md":
        raise MarkdownError("expected a .md file within repository")
    with target.open("rb") as stream:
        return parse_document(stream.read(MAX_BYTES + 1))


def parse_document(raw: bytes) -> Document:
    if len(raw) > MAX_BYTES:
        raise MarkdownError("document exceeds 1 MiB")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise MarkdownError("document must be UTF-8") from exc
    if "\x00" in text or re.search(r"\r(?!\n)", text):
        raise MarkdownError("NUL and bare CR are unsupported")
    lines = raw.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    blocks: list[CodeBlock] = []
    for token in MarkdownIt("commonmark").parse(text):
        if token.type != "fence" or not token.map:
            continue
        info = token.info.split()
        if not info or info[0] not in {"python", "py"}:
            continue
        start, end = token.map
        opening = lines[start]
        match = re.fullmatch(rb"( {0,3})(`{3,}|~{3,})[^\r\n]*(?:\r?\n)?", opening)
        if not match or token.level != 0:
            raise MarkdownError("nested/list/quoted fence is not reversibly supported")
        indent, marker = len(match[1]), match[2]
        closing = lines[end - 1].rstrip(b"\r\n")
        if end <= start + 1 or not re.fullmatch(
            rb" {0,3}" + re.escape(marker[:1]) + rb"{" + str(len(marker)).encode()
            + rb",}[ \t]*", closing
        ):
            raise MarkdownError("Python fence must be explicitly closed")
        body = lines[start + 1:end - 1]
        if any(line.strip() and not line.startswith(b" " * indent) for line in body):
            raise MarkdownError("code indentation is not reversible")
        source = b"".join(line[indent:] if line.startswith(b" " * indent) else line
                          for line in body).decode("utf-8")
        skip = start > 0 and lines[start - 1].strip() == b"<!-- doctor:skip -->"
        blocks.append(CodeBlock(
            len(blocks) + 1, info[0], offsets[start + 1], offsets[end - 1],
            offsets[start], offsets[end], source, skip, indent, marker.decode(),
            b"\r\n" if opening.endswith(b"\r\n") else b"\n",
        ))
    document = Document(raw, tuple(blocks))
    if len(document.executable) > MAX_BLOCKS:
        raise MarkdownError("document exceeds 20 executable blocks")
    return document


def replace_sources(document: Document, replacements: Mapping[int, str]) -> bytes:
    """Return bytes only. Approval and atomic on-disk apply are outside S02."""
    allowed = {b.id: b for b in document.executable}
    if any(key not in allowed for key in replacements):
        raise MarkdownError("unknown or skipped block ID")
    result = document.raw
    for key in sorted(replacements, key=lambda k: allowed[k].content_start, reverse=True):
        block, source = allowed[key], replacements[key]
        if "\x00" in source or re.search(r"\r(?!\n)", source):
            raise MarkdownError("invalid candidate characters")
        normalized = source.replace("\r\n", "\n")
        if normalized and not normalized.endswith("\n"):
            normalized += "\n"
        encoded = b"".join(b" " * block.indent + line.encode("utf-8") + block.newline
                           for line in normalized.splitlines())
        result = result[:block.content_start] + encoded + result[block.content_end:]
    reparsed = parse_document(result)
    if len(reparsed.blocks) != len(document.blocks):
        raise MarkdownError("candidate changed fence structure")
    for old, new in zip(document.blocks, reparsed.blocks, strict=True):
        if old.id in replacements:
            expected = replacements[old.id].replace("\r\n", "\n")
            if expected and not expected.endswith("\n"):
                expected += "\n"
            if new.source.replace("\r\n", "\n") != expected:
                raise MarkdownError("candidate escaped its fence")
        elif old.source != new.source:
            raise MarkdownError("candidate changed another block")
    return result
