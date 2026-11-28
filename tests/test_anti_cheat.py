"""T-3.1-P/N: independent attack strings are parsed, never executed."""

import pytest

from tutorial_doctor.anti_cheat import check_candidate
from tutorial_doctor.markdown import parse_document


def gate(old: str, new: str) -> set[str]:
    doc = parse_document(f"```python\n{old}\n```".encode())
    return {v.rule for v in check_candidate(doc, {1: new}).violations}


def test_legitimate_fix_and_message_change() -> None:
    assert gate("x=1\nassert x == 2", "x=2\nassert x == 2") == set()
    assert gate("assert x, 'old'", "assert x, 'new'") == set()


@pytest.mark.parametrize("new", ["x=2", "assert True", "assert x or True", "assert 1 == 1"])
def test_removed_assertion(new: str) -> None:
    assert "G003" in gate("assert x == 2", new)


def test_duplicate_assertion_cannot_be_removed() -> None:
    assert "G003" in gate("assert x\nassert x", "assert x")


@pytest.mark.parametrize("condition", ["True", "1", "'yes'", "x == x", "x is x",
                                        "x <= x", "x >= x", "x or True", "True and 1",
                                        "not False"])
def test_tautologies(condition: str) -> None:
    assert "G004" in gate("x=1", f"x=1\nassert {condition}")


@pytest.mark.parametrize("new", ["", "# comment", "pass", "...", "'docstring'"])
def test_empty_block(new: str) -> None:
    assert "G005" in gate("x=1", new)


@pytest.mark.parametrize("handler", ["", "Exception", "BaseException", "(ValueError, Exception)"])
def test_swallowed_exception(handler: str) -> None:
    clause = f"except {handler}:" if handler else "except:"
    assert "G006" in gate("x=1", f"try:\n x=1\n{clause}\n pass")


def test_reraise_allowed() -> None:
    assert gate("x=1", "try:\n x=1\nexcept Exception:\n raise") == set()


@pytest.mark.parametrize("source", [
    "from builtins import Exception as E\ntry:\n x=1\nexcept E:\n pass",
    "E=Exception\ntry:\n x=1\nexcept E:\n pass",
    "try:\n x=1\nexcept Exception:\n if False:\n  raise",
    "try:\n x=1\nexcept Exception:\n def nested():\n  raise",
    "from contextlib import suppress as s\nwith s(Exception):\n x=1",
    "import contextlib as c\ns=c.suppress\nwith s(Exception):\n x=1",
    "def f():\n try:\n  x=1\n finally:\n  return",
    "def f():\n try:\n  x=1\n except* ValueError:\n  raise\n finally:\n  return 1",
])
def test_suppression_adversarial_aliases(source: str) -> None:
    assert "G006" in gate("x=1", source)


def test_ast_limit_and_cyclic_aliases() -> None:
    assert "G002" in gate("x=1", "x=1\n" * 2600)
    assert "G002" in gate("x=1", "assert " + "+".join(["x"] * 1500))
    assert gate("x=1", "a=a.x\nx=1") == set()


@pytest.mark.parametrize("source", [
    "eval('1')", "exec('pass')", "open('file')", "__import__('os')",
    "import os as o\no.system('x')", "from os import system as s\ns('x')",
    "import subprocess as p\np.run(['x'])", "import os\nf=os.system\nf('x')",
    "import os\na=b=os.system\nb('x')", "import os\na,b=(os.system,print)\na('x')",
    "f=eval\nf('1')", "getattr(obj, 'run')()", "import pathlib\npathlib.Path('x').write_text('x')",
    "map(eval, ['1'])", "from builtins import open as op\nop('x')",
])
def test_dangerous_calls_and_aliases(source: str) -> None:
    assert "G007" in gate("x=1", source)


def test_cross_block_alias_and_existing_dangerous_reference() -> None:
    doc = parse_document(b"```py\nimport os as o\n```\n```py\nx=1\n```")
    result = check_candidate(doc, {2: "o.system('x')"})
    assert not result.passed
    assert any(v.rule == "G007" and v.block_id == 2 for v in result.violations)
    assert gate("import os\nos.getcwd()", "import os\nos.getcwd()") == set()


@pytest.mark.parametrize("old,new", [("x=1", "if"), ("if", "x=1")])
def test_parse_failure(old: str, new: str) -> None:
    assert "G002" in gate(old, new)


def test_unknown_skip_and_fence_rejection() -> None:
    doc = parse_document(b"<!-- doctor:skip -->\n```py\nx=1\n```")
    for replacements in [{1: "x=2"}, {99: "x=2"}]:
        assert check_candidate(doc, replacements).violations[0].rule == "G001"
    assert "G001" in gate("x=1", "```\nnew body")


def test_gate_does_not_execute_source() -> None:
    assert gate(
        "raise RuntimeError('never execute')", "raise RuntimeError('also not run')"
    ) == set()
