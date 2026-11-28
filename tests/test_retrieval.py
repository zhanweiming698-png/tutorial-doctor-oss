import json
from pathlib import Path

import pytest
from test_s04_fixture import sdk as sdk_fixture

from tutorial_doctor.retrieval import SOURCE_LIMIT, TOKEN_LIMIT, build_index

sdk = sdk_fixture


def test_git_summary_matches_current_evidence(sdk: Path) -> None:
    index = build_index(sdk)
    assert index.stats.history_status == "git"
    result = index.search("from mini_pay_sdk import PAYMENT_ROUTE", "ImportError")
    first = result.evidence[0]
    assert first.symbol.id == "mini_pay_sdk.py::CHARGE_ROUTE"
    assert first.symbol.lineno == 4
    assert first.symbol.signature == "CHARGE_ROUTE = 'card'"
    assert first.git and first.git.previous_signature == "PAYMENT_ROUTE = 'card'"
    assert first.git.commit == "a80ccd26f0a9fcb018a3877d69fee685cee8c602"
    assert first.git.parent == "7b94604d8aaf6085a25f5e8d38a59e8b029c0b5a"
    assert result == build_index(sdk).search(
        "from mini_pay_sdk import PAYMENT_ROUTE", "ImportError",
    )


def test_uses_worktree_position_and_drops_stale_git_evidence(sdk: Path) -> None:
    source = sdk / "mini_pay_sdk.py"
    source.write_bytes(b"\n" + source.read_bytes())
    result = build_index(sdk).search("CHARGE_ROUTE", "ImportError")
    assert result.evidence[0].symbol.lineno == 5
    assert result.evidence[0].git is None


def test_nested_snapshot_does_not_use_ancestor_git_history(sdk: Path) -> None:
    snapshot = sdk / "snapshot"
    snapshot.mkdir()
    (snapshot / "mini_pay_sdk.py").write_bytes((sdk / "mini_pay_sdk.py").read_bytes())
    index = build_index(snapshot)
    assert index.stats.history_status == "source_only"
    result = index.search("CHARGE_ROUTE", "ImportError")
    assert result.evidence[0].symbol.id == "mini_pay_sdk.py::CHARGE_ROUTE"
    assert all(item.git is None for item in result.evidence)


def test_sources_only_and_skipped_files(tmp_path: Path) -> None:
    (tmp_path / "too_large.py").write_bytes(b" " * (SOURCE_LIMIT + 1))
    (tmp_path / "bad.py").write_bytes(b"def nope(")
    (tmp_path / "bad_encoding.py").write_bytes(b"\xff")
    (tmp_path / "bad_arguments.py").write_bytes(b"def invalid(x, x):\n    return x\n")
    prefix = b"LIMIT = 42\n#"
    (tmp_path / "valid.py").write_bytes(prefix + b"x" * (SOURCE_LIMIT - len(prefix)))
    assert (tmp_path / "valid.py").stat().st_size == SOURCE_LIMIT
    index = build_index(tmp_path)
    assert index.stats.history_status == "source_only"
    assert index.stats.files_indexed == 1
    assert index.stats.oversized == 1
    assert index.stats.syntax_errors == 3
    result = index.search("LIMIT", "NameError")
    assert [item.symbol.id for item in result.evidence] == ["valid.py::LIMIT"]
    assert result.evidence[0].git is None


def test_ast_functions_and_full_json_utf8_budget(tmp_path: Path) -> None:
    source = (
        "class 支付:\n"
        "    async def charge(self, value: int = 1, *, currency: str = '元') -> int:\n"
        "        '''支付金额'''\n"
        "        return value\n"
    )
    (tmp_path / "sdk.py").write_text(source, encoding="utf-8")
    for number in range(40):
        (tmp_path / f"sdk{number:02}.py").write_text(source, encoding="utf-8")
    index = build_index(tmp_path)
    query = "支付 charge 支付金额"
    result = index.search(query, "")
    assert 0 < result.context_tokens <= TOKEN_LIMIT
    assert result.context_tokens == len(result.context.encode("utf-8"))
    assert result.context_tokens > len(result.context)
    assert len(result.evidence) < 40
    decoded = [json.loads(line) for line in result.context.splitlines()]
    first = decoded[0]["symbol"]
    assert first["lineno"] == 2 and first["qualname"] == "支付.charge"
    assert first["signature"] == (
        "async def charge(self, value: int=1, *, currency: str='元') -> int"
    )
    assert first["doc_head"] == "支付金额"

    only = index.search(query, "", len(result.context.splitlines(keepends=True)[0].encode()))
    assert only.evidence == result.evidence[:1]
    smaller = index.search(query, "", only.context_tokens - 1)
    assert smaller.context_tokens < only.context_tokens
    assert only.evidence[0] not in smaller.evidence
    assert smaller.evidence[0].symbol.qualname == "支付"
    assert index.search(query, "", 0).context == ""
    with pytest.raises(ValueError, match="token budget"):
        index.search(query, "", TOKEN_LIMIT + 1)
