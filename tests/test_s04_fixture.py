import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from tutorial_doctor.markdown import parse_document
from tutorial_doctor.sandbox import DockerBackend

FIXTURE = Path(__file__).resolve().parents[1] / "benchmarks/fixtures/mini_pay_sdk"


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), *args], timeout=15, text=True, encoding="utf-8",
    ).strip()


@pytest.fixture
def sdk(tmp_path: Path) -> Path:
    repo = tmp_path / "sdk"
    git(tmp_path, "clone", "--quiet", "--config", "core.autocrlf=false",
        str(FIXTURE / "history.bundle"), str(repo))
    return repo


def test_frozen_fixture_integrity(sdk: Path) -> None:
    assert git(sdk, "rev-parse", "v2.0^") == git(sdk, "rev-parse", "v1.0")
    assert git(sdk, "diff", "--name-only", "v1.0", "v2.0") == "mini_pay_sdk.py"
    ids = set()
    for split in ("dev", "holdout"):
        folder = FIXTURE / split
        manifest = json.loads((folder / "manifest.json").read_bytes())
        for tag in ("v1.0", "v2.0"):
            assert manifest["versions"][tag] == git(sdk, "rev-parse", tag)
        assert len(manifest["samples"]) == 8
        for number, sample in enumerate(manifest["samples"], 1):
            assert sample["id"] == f"{split}-{number:02}"
            assert sample["id"] not in ids
            ids.add(sample["id"])
            assert sample["tutorial"] == sample["id"] + ".md"
            payload = (folder / sample["tutorial"]).read_bytes()
            assert hashlib.sha256(payload).hexdigest() == sample["sha256"]


@pytest.mark.docker
def test_dev_drift_in_real_sandbox(sdk: Path) -> None:
    folder = FIXTURE / "dev"
    manifest = json.loads((folder / "manifest.json").read_bytes())
    backend = DockerBackend()
    for tag, expected in (("v1.0", "passed"), ("v2.0", "tutorial_error")):
        git(sdk, "checkout", "--quiet", "--detach", manifest["versions"][tag])
        for sample in manifest["samples"]:
            blocks = parse_document((folder / sample["tutorial"]).read_bytes()).executable
            result = backend.run(blocks, sdk)
            assert result.status == expected, (tag, sample["id"], result)
            assert len(result.block_results) == 1
            if tag == "v2.0":
                assert result.block_results[0].exc_type == sample["exception"], sample["id"]
