import json
import subprocess
from pathlib import Path

import pytest

from tutorial_doctor.graph import heal
from tutorial_doctor.llm import BudgetLedger, MockGateway
from tutorial_doctor.sandbox import DockerBackend

pytestmark = pytest.mark.docker


@pytest.mark.parametrize(
    ("scenario", "status", "replies", "run_codes"),
    [
        ("green", "passed", [], [0]),
        ("repair", "verified", ["expected = 42\nassert VALUE == expected"], [10, 0]),
        ("gate", "verified", ["print(VALUE)", "expected = 42\nassert VALUE == expected"], [10, 0]),
        ("schema", "verified", ["", "expected = 42\nassert VALUE == expected"], [10, 0]),
        ("exhausted", "exhausted", [
            "expected = 40\nassert VALUE == expected", "expected = 39\nassert VALUE == expected",
        ], [10, 10, 10]),
        ("environment", "environment_error", [], [11]),
    ],
)
def test_s05_real_docker(
    tmp_path: Path, scenario: str, status: str, replies: list[str], run_codes: list[int],
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "fixture_sdk.py").write_text("VALUE = 42\n", encoding="utf-8")
    document = repo / "tutorial.md"
    module = "missing_s05_dependency" if scenario == "environment" else "fixture_sdk"
    expected = 42 if scenario == "green" else 41
    original = (
        f"```python\nfrom {module} import VALUE\n```\n"
        f"```python\nexpected = {expected}\nassert VALUE == expected\n```\n"
        "```python\nprint(VALUE)\n```\n"
    ).encode()
    document.write_bytes(original)
    ledger = BudgetLedger(tmp_path / "budget.db", {})
    prompts = []

    def respond(prompt: str) -> str:
        data = json.loads(prompt)
        evidence = [json.loads(line) for line in data["evidence_jsonl"].splitlines()]
        symbol = evidence[0]["symbol"]
        assert (symbol["id"], symbol["lineno"]) == ("fixture_sdk.py::VALUE", 1)
        reply = replies[len(prompts)]
        prompts.append(data)
        if not reply:
            return "{malformed"
        return json.dumps({
            "replacements": [{"block_id": 2, "new_source": reply}],
            "rationale": "Use the fixture constant",
            "citations": [{"symbol_id": symbol["id"], "filepath": symbol["filepath"], "lineno": 1}],
        })

    result = heal(repo, document, MockGateway(ledger, respond), DockerBackend())
    assert result.status == status
    assert len(prompts) == len(replies) == len(result.attempts)
    if prompts:
        assert "Preserve each original assertion condition" in prompts[0]["instructions"]
        assert prompts[0]["previous_attempt"] is None
    assert document.read_bytes() == original
    assert ledger.committed_micro() == 0
    runs = [result.baseline, *(a.reverify for a in result.attempts if a.reverify)]
    assert [run.exit_code for run in runs] == run_codes
    assert len({run.container_id for run in runs}) == len(runs)
    for run in runs:
        assert run.container_id
        assert subprocess.run(
            ["docker", "ps", "-aq", "--filter", f"id={run.container_id}"],
            capture_output=True, check=True, timeout=5,
        ).stdout == b""
        if run.exit_code == 0:
            assert [record.block_index for record in run.block_results] == [1, 2, 3]
            assert run.block_results[-1].stdout == "42\n"
        if run.exit_code == 10:
            assert [record.block_index for record in run.block_results] == [1, 2]
            assert run.block_results[-1].exc_type == "AssertionError"
    for number, attempt in enumerate(result.attempts, 1):
        assert attempt.round == number
        if scenario == "schema" and number == 1:
            assert attempt.rejection == "invalid model response"
            assert attempt.candidate is attempt.gate is attempt.reverify is None
            continue
        assert attempt.candidate is not None
        assert [e["kind"] for e in ledger.events(attempt.candidate.candidate_id)] == [
            "reserved", "settled",
        ]
    if scenario == "gate":
        first = result.attempts[0]
        assert first.gate is not None and not first.gate.passed and first.reverify is None
        assert "G003" in {violation.rule for violation in first.gate.violations}
        assert prompts[1]["previous_attempt"]["reason"] == "gate rejected"
        assert {"rule": "G003", "block_id": 2} in prompts[1]["previous_attempt"]["gate_violations"]
        assert prompts[1]["current_blocks"] == prompts[1]["original_blocks"]
    if scenario == "schema":
        assert prompts[1]["previous_attempt"]["reason"] == "invalid model response"
    if scenario == "exhausted":
        assert prompts[1]["previous_attempt"]["reason"] == "candidate failed Docker verification"
        assert prompts[1]["failure_type"] == "AssertionError"
        assert result.candidate is None
        assert prompts[1]["current_blocks"]["2"] == replies[0] + "\n"
    if status == "verified":
        assert result.candidate == result.attempts[-1].candidate
