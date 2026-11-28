"""R1.1/R1.2 byte preservation and rejection evidence (T-1.1/1.2 P/N)."""

from hashlib import sha256
from pathlib import Path

import pytest

from tutorial_doctor.markdown import (
    MAX_BYTES,
    MarkdownError,
    parse_document,
    read_document,
    replace_sources,
)


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("indent", ["", " ", "   "])
@pytest.mark.parametrize("ending", ["", "\n"])
def test_lossless_slices(newline: str, indent: str, ending: str) -> None:
    raw = (f"中文正文{newline}{indent}````python{newline}"
           f"{indent}x = '中文'{newline}{indent}````{newline}正文末尾{ending}").encode()
    doc = parse_document(raw)
    block = doc.blocks[0]
    assert block.source == f"x = '中文'{newline}"
    assert raw[block.content_start:block.content_end].decode() == f"{indent}x = '中文'{newline}"
    assert replace_sources(doc, {}) == raw
    changed = replace_sources(doc, {1: "x = 2"})
    assert changed == (raw[:block.content_start] + f"{indent}x = 2{newline}".encode()
                       + raw[block.content_end:])


def test_order_skip_languages_and_empty_summary() -> None:
    raw = (b"```js\nx()\n```\n<!-- doctor:skip -->\n```py\nx=1\n```\n"
           b"```python\ny=2\n```\n<!-- doctor:skip -->\n\n```py\nz=3\n```")
    doc = parse_document(raw)
    assert [b.id for b in doc.blocks] == [1, 2, 3]
    assert [b.id for b in doc.executable] == [2, 3]
    assert doc.blocks[0].skip
    assert "0 executable" in parse_document(b"plain").summary
    with pytest.raises(MarkdownError, match="skipped"):
        replace_sources(doc, {1: "x=2"})


@pytest.mark.parametrize("raw", [
    b"\xff", b"\0", b"a\rb", b"x" * (MAX_BYTES + 1),
    b"```py\nx=1", b"> ```py\n> x=1\n> ```\n",
    b"- ```py\n  x=1\n  ```\n", b"  ```py\nx=1\n  ```\n",
    b"```py\nx=1\n```\n" * 21,
])
def test_invalid_documents(raw: bytes) -> None:
    with pytest.raises(MarkdownError):
        parse_document(raw)


def test_limits_and_skipped_count() -> None:
    assert len(parse_document(b"```py\nx=1\n```\n" * 20).executable) == 20
    assert len(parse_document(b"<!-- doctor:skip -->\n```py\nx=1\n```\n" * 21).blocks) == 21
    assert parse_document(b"a" * MAX_BYTES).raw == b"a" * MAX_BYTES


@pytest.mark.parametrize("source", ["```\ntext", "\x00", "x\ry", "x" * MAX_BYTES])
def test_invalid_replacement(source: str) -> None:
    with pytest.raises(MarkdownError):
        replace_sources(parse_document(b"```py\nx=1\n```"), {1: source})


def test_unknown_id() -> None:
    with pytest.raises(MarkdownError):
        replace_sources(parse_document(b"```py\nx=1\n```"), {99: "x=2"})


def test_bounded_repository_read(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "ok.md").write_bytes(b"```py\nx=1\n```")
    (tmp_path / "outside.md").write_bytes(b"outside")
    (repo / "bad.txt").write_bytes(b"text")
    assert read_document(repo, Path("ok.md")).blocks[0].source == "x=1\n"
    for path in [Path("../outside.md"), tmp_path / "outside.md", Path("bad.txt")]:
        with pytest.raises(MarkdownError):
            read_document(repo, path)
    (repo / "large.md").write_bytes(b"x" * (MAX_BYTES + 1))
    with pytest.raises(MarkdownError):
        read_document(repo, Path("large.md"))


def test_symlink_escape(tmp_path: Path) -> None:
    """R1.1: genuine file symlinks; never substitute a junction for this result."""
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_bytes(b"outside")
    link = repo / "link.md"
    try:
        link.symlink_to(outside)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("Windows file symlink privilege unavailable (WinError 1314)")
        raise
    assert link.is_symlink()
    assert link.resolve() == outside.resolve()
    with pytest.raises(MarkdownError, match="within repository"):
        read_document(repo, Path("link.md"))


def test_link_escape_with_junction_fallback(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_bytes(b"outside")
    try:
        (repo / "link.md").symlink_to(outside)
    except OSError as exc:
        # Windows file symlinks require privileges; directory junctions do not.
        import sys

        if sys.platform != "win32":
            pytest.skip(f"symlink creation unavailable: {exc}")
        import _winapi

        external = tmp_path / "external"
        external.mkdir()
        (external / "outside.md").write_bytes(b"outside")
        _winapi.CreateJunction(str(external), str(repo / "junction"))
        with pytest.raises(MarkdownError):
            read_document(repo, Path("junction/outside.md"))
        return
    with pytest.raises(MarkdownError):
        read_document(repo, Path("link.md"))


def test_multiple_replacements_noncode_hash_and_tilde_fences() -> None:
    raw = ("中文\r\n~~~py\r\nx=1\r\n~~~~\r\n正文\n```js\nx()\n```\n"
           "```python\ny=2\n```\n结尾").encode()
    doc = parse_document(raw)
    output = replace_sources(doc, {1: "x=123\n", 2: "y=456\n"})
    changed = parse_document(output)

    def noncode(data: bytes) -> bytes:
        parsed = parse_document(data)
        cursor = 0
        chunks = []
        for block in parsed.blocks:
            chunks.append(data[cursor:block.content_start])
            cursor = block.content_end
        chunks.append(data[cursor:])
        return b"".join(chunks)

    assert [b.source for b in changed.blocks] == ["x=123\r\n", "y=456\n"]
    assert sha256(noncode(raw)).digest() == sha256(noncode(output)).digest()
    assert noncode(raw) == noncode(output)
