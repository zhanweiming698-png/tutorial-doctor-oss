"""R5.1/R5.2 real Docker and independent CLI processes."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tutorial_doctor.binding import digest
from tutorial_doctor.llm import BudgetLedger

pytestmark = pytest.mark.docker


@pytest.mark.parametrize("decision", ["accept", "reject"])
def test_s06_cross_process(tmp_path, decision):
    repo = tmp_path / "repo"
    repo.mkdir()
    state = tmp_path / "state"
    doc = repo / "tutorial.md"
    original = "教程\r\n```python\r\nvalue = 1\r\nassert value == 2\r\n```\r\n尾".encode()
    expected = original.replace(b"value = 1", b"value = 2")
    doc.write_bytes(original)
    for args in (
        ("init",), ("add", "."),
        ("-c", "user.name=S06", "-c", "user.email=s06@example.invalid", "commit", "-m", "seed"),
    ):
        subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True, timeout=10)
    mock = tmp_path / "mock.json"
    mock.write_text(json.dumps({
        "replacements": [{"block_id": 1, "new_source": "value = 2\nassert value == 2"}],
        "rationale": "fixture", "citations": [],
    }), encoding="utf-8")
    base = [sys.executable, "-c", "from tutorial_doctor.cli import app; app()"]

    def run(code, *args, cwd=tmp_path):
        process = subprocess.run(
            [*base, *map(str, args), "--state-dir", str(state)],
            capture_output=True, text=True, timeout=75, cwd=cwd,
        )
        print(args[0], process.returncode, process.stdout.strip(), process.stderr.strip())
        assert process.returncode == code
        return json.loads(process.stdout or process.stderr)

    work = repo if decision == "reject" else tmp_path
    pending = run(3, "heal", doc, "--repo", repo, "--mock-response", mock, cwd=work)
    job = pending["job_id"]
    artifacts = Path(pending["artifacts"])
    assert artifacts.parent == (state if work == repo else work) / ".runs"
    manifest_file = artifacts / "manifest.json"
    manifest_bytes = manifest_file.read_bytes()
    manifest = json.loads(manifest_bytes)
    git_patch = (artifacts / "fix.patch").read_bytes()
    assert manifest["git_patch_hash"] == digest(git_patch)
    assert manifest["binding"] == pending["binding"]
    assert manifest["job_id"] == job
    assert (artifacts / "report.html").is_file()
    ledger_events = [
        json.loads(line) for line in (artifacts / "cost_ledger.jsonl").read_bytes().splitlines()
    ]
    assert [event["kind"] for event in ledger_events] == ["reserved", "settled"]
    assert [event["amount"] for event in ledger_events] == [0, 0]
    diff = subprocess.run(
        [*base, "diff", job, "--state-dir", str(state)], cwd=tmp_path,
        capture_output=True, timeout=30,
    )
    assert diff.returncode == 0
    assert diff.stdout == git_patch
    copy = tmp_path / "copy"
    copy.mkdir()
    (copy / doc.name).write_bytes(original)
    for args in (["--check"], []):
        subprocess.run(
            ["git", "apply", *args, str(artifacts / "fix.patch")], cwd=copy,
            capture_output=True, check=True, timeout=10,
        )
    assert (copy / doc.name).read_bytes() == expected
    for args, code in [
        (["doctor"], 0), (["check", str(doc), "--repo", str(repo)], 1),
        (["eval", "--split", "dev"], 2),
        *[([command, "--help"], 0) for command in (
            "doctor", "check", "heal", "diff", "approve", "apply", "eval",
        )],
    ]:
        process = subprocess.run(
            [*base, *args], cwd=tmp_path, capture_output=True, timeout=40,
        )
        assert process.returncode == code, (args, process.stderr)
    assert doc.read_bytes() == original
    assert pending["binding"]["doc_hash"] == digest(original)
    assert pending["binding"]["result_hash"] == digest(expected)
    assert [code for _, code in pending["runs"]] == [10, 0]
    assert len({container for container, _ in pending["runs"]}) == 2
    for container, _ in pending["runs"]:
        assert subprocess.check_output(
            ["docker", "ps", "-aq", "--filter", f"id={container}"], timeout=10,
        ) == b""

    assert run(4, "apply", job)["error"] == "accepted approval required"
    if decision == "reject":
        assert run(4, "approve", job, "--reject")["decision"] == "rejected"
        assert run(4, "apply", job)["error"] == "accepted approval required"
        assert doc.read_bytes() == original
        assert manifest_file.read_bytes() == manifest_bytes
        return
    assert run(0, "approve", job, "--accept")["decision"] == "accepted"
    assert manifest_file.read_bytes() == manifest_bytes
    assert doc.read_bytes() == original
    doc.write_bytes(original + b"changed")
    assert run(4, "apply", job)["error"] == "document binding changed"
    doc.write_bytes(original)
    other = repo / "untracked.py"
    other.write_text("VALUE = 42", encoding="utf-8")
    assert run(4, "apply", job)["error"] == "repository binding changed"
    other.unlink()
    assert run(0, "apply", job)["status"] == "applied"
    assert doc.read_bytes() == expected
    assert run(0, "apply", job)["status"] == "already_applied"
    assert manifest_file.read_bytes() == manifest_bytes
    assert run(0, "heal", doc, "--repo", repo)["status"] == "passed"
    ledger = BudgetLedger(state / "budget.sqlite", {})
    assert ledger.committed_micro() == 0
    assert [event["kind"] for event in ledger.events(pending["binding"]["candidate_id"])] == [
        "reserved", "settled",
    ]
