"""R7.3 request and real Docker regression tests."""

import hashlib
import io
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tutorial_doctor import llm
from tutorial_doctor.cli import app
from tutorial_doctor.markdown import parse_document
from tutorial_doctor.retrieval import preceding_evidence

FIXTURES = Path(__file__).parent / "fixtures" / "s10c"


def test_reaching_definitions_and_failure_line():
    document = parse_document(
        b"```python\nvalue = 8\n```\n"
        b"```python\nother = 9\n```\n"
        b"```python\nvalue = 1\nprint(value, file='stderr')\n```\n"
        b"```python\nassert value == 2\nassert other == 9\n```\n"
    )
    result = preceding_evidence(document, 4, 1)
    assert [block.id for block in result.blocks] == [3]
    assert not result.diagnostics


def test_incomplete_static_evidence():
    document = parse_document(b"```python\nassert missing.attribute == 2\n```\n")
    result = preceding_evidence(document, 1, 1)
    assert not result.blocks
    assert result.diagnostics == ("dynamic_expression", "missing_definition")


@pytest.mark.docker
@pytest.mark.parametrize(
    "mode", ["rag", "student", "denied", "gate", "docker", "large", "body", "private"],
)
def test_cross_block_repair(tmp_path, monkeypatch, mode):
    scenario = "student" if mode == "student" else "rag"
    repo = shutil.copytree(FIXTURES / scenario, tmp_path / "repo")
    doc = next(repo.glob("*.md"))
    original = doc.read_bytes()
    if scenario == "rag":
        assert hashlib.sha256(original).hexdigest() == (
            "2c46759e21bbbf5361ac6a402904c5aaa9e9027896da562067ab6e73c7680457"
        )
    if mode in {"large", "body", "private"}:
        prelude = (
            b"padding = 9\n" * 280 if mode == "large"
            else b"API_TOKEN = 'private-fixture-value'\n"
        )
        original = original.replace(b"expected_k1 = 1.2", prelude + b"expected_k1 = 1.2")
        if mode == "body":
            original = original.replace(prelude, b"padding = 9\n" * 80).replace(
                b"assert BM25_K1", b"padding = 9\n" * 210 + b"assert BM25_K1",
            )
        doc.write_bytes(original)
    for args in [
        ["init"], ["add", "."],
        ["-c", "user.name=S10", "-c", "user.email=s10@example.invalid", "commit", "-m", "seed"],
    ]:
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TUTORIAL_DOCTOR_API_KEY", "fixture-key")
    monkeypatch.setattr(llm, "paid_ledger_path", lambda: tmp_path / "budget.sqlite")
    llm.BudgetLedger(tmp_path / "budget.sqlite", {llm.DEEPSEEK_MODEL: llm.DEEPSEEK_PRICE})
    requests = []

    def transport(request, **kwargs):
        requests.append(request.data)
        assert len(request.data) <= 8192
        for private in (b"1.2", b"1.5", b"FIRST_CHAPTER", b"private-fixture-value", b"API_TOKEN"):
            assert private not in request.data
        payload = json.loads(json.loads(request.data)["messages"][1]["content"])
        preceding = payload["preceding_blocks"]
        feedback = payload["previous_attempt"]
        if len(requests) == 1:
            assert feedback is None
        if mode in {"denied", "large", "body", "private"}:
            assert not preceding
            status = payload["evidence_status"]
            assert status["insufficient_cross_block_evidence"]
            assert status["token_truncated"] == (mode == "large")
            assert status["request_truncated"] == (mode == "body")
            candidate_id, replacement = 1, "expected_k1 = 1.5\n"
            if len(requests) == 2:
                assert feedback["reason"] == "invalid replacements or citations"
        else:
            prior, = preceding
            assert prior["block_id"] == 1
            assert prior["line"] == (7 if scenario == "student" else 4)
            source = prior["source"]
            target, _ = source.splitlines()[-1].split("=")
            if scenario == "student":
                updated = source.splitlines()[0].split()[3].rstrip(",")
            else:
                imported = payload["failed_source"].split()[1]
                updated = next(
                    item["signature"].split("=")[1].strip()
                    for item in payload["evidence"] if item["signature"].startswith(f"{imported} ")
                )
            candidate_id = 1
            replacement = "\n".join(source.splitlines()[:-1]) + f"\n{target.strip()} = {updated}\n"
            if mode == "gate":
                candidate_id, replacement = 2, "assert True\n"
                if len(requests) == 2:
                    assert {"rule": "G003", "block_id": 2} in feedback["gate_violations"]
            if mode == "docker":
                replacement = source
                if len(requests) == 2:
                    assert feedback["verification"]["exit_code"] == 10
                    assert feedback["verification"]["block_id"] == 2
                    assert feedback["verification"]["type"] == "AssertionError"
        proposal = {
            "replacements": [{"block_id": candidate_id, "new_source": replacement}],
            "rationale": "fixture",
            "citations": [],
        }
        return io.BytesIO(json.dumps({
            "choices": [{"message": {"content": json.dumps(proposal)}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 30},
        }).encode())

    monkeypatch.setattr(llm, "urlopen", transport)
    args = [doc.name, "--repo", str(repo)]
    runner = CliRunner()
    assert runner.invoke(app, ["check", *args]).exit_code == 1
    result = runner.invoke(app, [
        "heal", *args, "--state-dir", str(tmp_path / "state"),
        "--model", "deepseek",
        *([] if mode == "denied" else ["--allow-preceding-blocks"]),
        "--allow-source", "student_contract.py" if scenario == "student" else "text_constants.py",
    ], catch_exceptions=False)
    assert doc.read_bytes() == original
    if mode not in {"rag", "student"}:
        assert result.exit_code == 1, (result.output, result.exception)
        assert json.loads(result.stdout)["diagnostic"]["code"] == "repair_attempts_exhausted"
        assert len(requests) == 2
        assert not (tmp_path / "state" / "checkpoint.sqlite").exists()
        assert not (tmp_path / ".runs").exists()
        return
    assert result.exit_code == 3, result.output
    job = json.loads(result.stdout)
    assert [code for _, code in job["runs"]] == [10, 0]
    assert len(requests) == 1
    patch = (Path(job["artifacts"]) / "fix.patch").read_text(encoding="utf-8")
    assert "-assert " not in patch
    assert "+assert " not in patch
    expected = "+expected_k1 = 1.5" if scenario == "rag" else "+limit = MAX_SCORE_PAGE"
    assert expected in patch
