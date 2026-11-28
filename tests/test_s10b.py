"""R7.2 CLI and HTTP transport regression tests."""

import json

import pytest

from tutorial_doctor import llm


@pytest.mark.parametrize("status, code", [(401, "model_authentication"), (429, "model_rate_limit")])
def test_http_failure_keeps_reservation(tmp_path, monkeypatch, status, code):
    def reject(request, **kwargs):
        assert len(request.data) <= 8192
        assert json.loads(request.data)["model"] == llm.DEEPSEEK_MODEL
        raise llm_http_error(status)

    monkeypatch.setattr(llm, "urlopen", reject)
    ledger = llm.BudgetLedger(tmp_path / "budget.sqlite", {llm.DEEPSEEK_MODEL: llm.DEEPSEEK_PRICE})
    gateway = llm.DeepSeekGateway(ledger, "fixture-key")
    with pytest.raises(OSError) as error:
        gateway.propose("request", "{}")
    assert error.value.code == code
    assert [event["kind"] for event in ledger.events("request")] == ["reserved", "uncertain"]


def llm_http_error(status):
    from urllib.error import HTTPError

    return HTTPError("https://api.deepseek.com", status, "fixture", {}, None)


@pytest.mark.docker
@pytest.mark.parametrize(
    "mode",
    [
        "default",
        "allowed",
        "timeout",
        "unknown",
        "budget",
        "large",
        "green",
        "missing_key",
        "private",
    ],
)
def test_cli_deepseek_cross_process(tmp_path, monkeypatch, mode):
    import subprocess
    import sys

    from tutorial_doctor.binding import digest

    repo = tmp_path / "repo"
    repo.mkdir()
    state = tmp_path / "state"
    state.mkdir()
    doc = repo / "tutorial.md"
    original = (
        b"```python\nprevious_marker = 1\n```\n"
        b"```python\nAlice_Smith = 123456 # private@example.invalid\nvalue = 1\n"
        b"assert value == 2, 'raw_error_marker'\n```\n"
    )
    if mode == "large":
        original = original.replace(b"value = 1", b"value = 1\n" * 850 + b"value = 1")
    if mode == "green":
        original = original.replace(b"value = 1", b"value = 2")
    if mode == "private":
        original = original.replace(b"value = 1", b"API_TOKEN = 'token_opaque'\nvalue = 1")
    doc.write_bytes(original)
    (repo / "allowed.py").write_text("value = 2\n", encoding="utf-8")
    (repo / "private.py").write_text("value = 3\n", encoding="utf-8")
    for args in [
        ("init",),
        ("add", "."),
        (
            "-c",
            "user.name=S10",
            "-c",
            "user.email=s10@example.invalid",
            "commit",
            "-m",
            "seed",
        ),
    ]:
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    if mode in {"green", "missing_key"}:
        monkeypatch.delenv("TUTORIAL_DOCTOR_API_KEY", raising=False)
    else:
        monkeypatch.setenv("TUTORIAL_DOCTOR_API_KEY", "fixture-key")
    monkeypatch.setenv("TD_TEST_MODE", mode)
    ledger = llm.BudgetLedger(state / "budget.sqlite", {llm.DEEPSEEK_MODEL: llm.DEEPSEEK_PRICE})
    if mode == "budget":
        ledger.reserve("historical", llm.DEEPSEEK_MODEL, llm.Usage(6_000_000, 0))
    launch = """
import io
import json
import os
from pathlib import Path
from tutorial_doctor import llm
from tutorial_doctor.cli import app

def transport(request, **kwargs):
    with Path("requests.jsonl").open("ab") as stream:
        stream.write(request.data + b"\\n")
    mode = os.environ["TD_TEST_MODE"]
    if mode == "timeout":
        raise TimeoutError("private transport details")
    candidate = {"replacements": [{"block_id": 2, "new_source":
        "td_name_0 = td_name_1 # private@example.invalid\\ntd_name_2 = td_name_4\\n"
        "assert td_name_2 == td_name_4, td_name_5"}],
        "rationale": "fixture", "citations": []}
    response = {"choices": [{"message": {"content": json.dumps(candidate)}}]}
    if mode not in {"unknown", "private"}:
        response["usage"] = {"prompt_tokens": 120, "completion_tokens": 30}
    return io.BytesIO(json.dumps(response).encode())
llm.urlopen = transport
llm.paid_ledger_path = lambda: Path.cwd() / "state" / "budget.sqlite"
app()
"""

    def run(expected, *args):
        command = [sys.executable, "-c", launch, *map(str, args)]
        if args[0] != "check":
            command.extend(["--state-dir", str(state)])
        result = subprocess.run(command, cwd=tmp_path, capture_output=True, timeout=85)
        assert result.returncode == expected, (result.stdout, result.stderr)
        return json.loads(result.stdout or result.stderr)

    allow = ["--allow-source", "allowed.py"] if mode == "allowed" else []
    if mode == "green":
        assert run(0, "check", doc, "--repo", repo)["status"] == "passed"
        assert run(0, "heal", doc, "--repo", repo, "--model", "deepseek")["status"] == "passed"
        assert run(0, "heal", doc, "--repo", repo)["status"] == "passed"
        assert not (tmp_path / "requests.jsonl").exists()
        assert ledger.committed_micro() == 0
        return
    errors = {
        "missing_key": "model_key_missing",
        "private": "model_usage_unknown",
        "timeout": "model_timeout",
        "unknown": "model_usage_unknown",
        "budget": "model_budget_denied",
        "large": "model_request_too_large",
    }
    assert run(1, "check", doc, "--repo", repo)["status"] == "tutorial_error"
    assert not (tmp_path / "requests.jsonl").exists()
    result = run(
        5 if mode == "budget" else 2 if mode in errors else 3,
        "heal",
        doc,
        "--repo",
        repo,
        "--model",
        "deepseek",
        *allow,
    )
    assert digest(doc.read_bytes()) == digest(original)
    if mode in errors:
        assert result["diagnostic"]["code"] == errors[mode]
        assert not (state / "checkpoint.sqlite").exists()
        assert not (tmp_path / ".runs").exists()
    requests = tmp_path / "requests.jsonl"
    if mode in {"budget", "large", "missing_key"}:
        assert not requests.exists()
        assert ledger.committed_micro() == (12_000_000 if mode == "budget" else 0)
        return
    (body,) = requests.read_bytes().splitlines()
    assert len(body) <= 8192
    payload = json.loads(json.loads(body)["messages"][1]["content"])
    assert set(payload) == {
        "schema",
        "instructions",
        "failed_block_id",
        "failed_source",
        "failure",
        "preceding_blocks",
        "evidence_status",
        "previous_attempt",
        *({"evidence"} if mode == "allowed" else ()),
    }
    assert payload["failed_block_id"] == 2
    assert payload["failure"]["type"] == "AssertionError"
    assert b"previous_marker" not in body
    assert b"Alice_Smith" not in body
    assert b"123456" not in body
    assert b"private@example.invalid" not in body
    assert b"raw_error_marker" not in body
    assert b"private.py" not in body
    assert b"fixture-key" not in body
    if mode == "private":
        assert payload["failed_source"] == "[source withheld]"
        assert b"token_opaque" not in body
    if mode == "allowed":
        assert {item["filepath"] for item in payload["evidence"]} == {"source_0.py"}
        assert b"allowed.py" not in body
    if mode in errors:
        assert ledger.committed_micro() == 40_960
        return
    from pathlib import Path

    manifest = json.loads((Path(result["artifacts"]) / "manifest.json").read_bytes())
    assert manifest["model"] == llm.DEEPSEEK_MODEL
    assert manifest["prompt_version"] == 7
    assert [run["exit_code"] for run in manifest["verification"]] == [10, 0]
    assert [event["kind"] for event in manifest["cost_events"]] == ["reserved", "settled"]
    assert ledger.committed_micro() == 480
    run(0, "approve", result["job_id"], "--accept")
    assert digest(doc.read_bytes()) == digest(original)
    run(0, "apply", result["job_id"])
    assert doc.read_bytes() == original.replace(b"value = 1", b"value = 2")
    run(0, "check", doc, "--repo", repo)
    assert requests.read_bytes().splitlines() == [body]
