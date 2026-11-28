import json
import subprocess
import sys
from pathlib import Path

import pytest

FIXTURE = Path(__file__).resolve().parents[1] / "benchmarks/fixtures/mini_pay_sdk"


def run_eval(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", "from tutorial_doctor.cli import app; app()", "eval", *args],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=240,
    )


def test_eval_rejects_changed_manifest(tmp_path: Path) -> None:
    folder = tmp_path / "holdout"
    folder.mkdir()
    (folder / "manifest.json").write_text("{}")
    (tmp_path / "history.bundle").write_bytes(b"")
    result = run_eval("--split", "holdout", "--fixture-dir", str(tmp_path))
    assert result.returncode == 2
    assert "digest mismatch" in result.stderr
    assert not result.stdout


@pytest.mark.docker
def test_eval_collects_json_noninteractively() -> None:
    result = run_eval("--split", "dev", "--fixture-dir", str(FIXTURE))
    assert result.returncode == 2
    report = json.loads(result.stdout)
    assert report["status"] == "unverified"
    assert report["sample_denominator"] == len(report["samples"]) == 8
    assert report["api_requests"] == 0
    assert report["cost_cny"] == "0"
    for row in report["samples"]:
        assert row["docker_exit"] == 10
        assert row["failure"] is None
        assert row["expected_position_matches"]
        assert len(row["retrieved_context_ids"]) == 7
