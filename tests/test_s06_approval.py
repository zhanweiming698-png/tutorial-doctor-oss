"""R5.1 persistence and binding checks using a real SQLite checkpoint."""

from pathlib import Path

import pytest
from langgraph.checkpoint.sqlite import SqliteSaver

from tutorial_doctor.binding import JobError, digest
from tutorial_doctor.graph import Binding, SavedJob, _approval_graph, _config, approve_job

JOB = "a" * 32
ORIGINAL = b"before"


def seed(checkpoint: Path, job: SavedJob, serialized: str | None = None) -> None:
    with SqliteSaver.from_conn_string(str(checkpoint)) as saver:
        graph = _approval_graph(saver)
        graph.invoke({"job": job.model_dump_json()}, _config(job.job_id))
        if serialized is not None:
            graph.update_state(_config(job.job_id), {"job": serialized}, as_node="__start__")


@pytest.mark.parametrize("decision", ["accepted", "rejected"])
def test_decision_survives_reopen(tmp_path, decision):
    doc = tmp_path / "tutorial.md"
    doc.write_bytes(ORIGINAL)
    checkpoint = tmp_path / "checkpoint.sqlite"
    job = SavedJob(
        schema_version=1, job_id=JOB,
        binding=Binding(candidate_id="fixture", doc_hash=digest(ORIGINAL),
                        repo_hash="fixture", patch_hash=digest(b"[]"),
                        repo_path=str(tmp_path), doc_path="tutorial.md", result_hash="fixture"),
        patch="[]", runs=[],
    )
    seed(checkpoint, job)
    saved = approve_job(checkpoint, JOB, decision)
    assert saved.approval.decision == decision
    assert saved.approval.binding == job.binding
    assert doc.read_bytes() == ORIGINAL
    with pytest.raises(JobError, match="not awaiting"):
        approve_job(checkpoint, JOB, decision)


@pytest.mark.parametrize("field,value,code", [
    ("patch", "[1]", 4),
    ("schema_version", 99, 2),
])
def test_bad_checkpoint(tmp_path, field, value, code):
    checkpoint = tmp_path / "checkpoint.sqlite"
    job = SavedJob(
        schema_version=1, job_id=JOB,
        binding=Binding(candidate_id="fixture", doc_hash=digest(ORIGINAL),
                        repo_hash="fixture", patch_hash=digest(b"[]"),
                        repo_path=str(tmp_path), doc_path="tutorial.md", result_hash="fixture"),
        patch="[]", runs=[],
    )
    seed(checkpoint, job, job.model_copy(update={field: value}).model_dump_json(warnings=False))
    with pytest.raises(JobError) as raised:
        approve_job(checkpoint, JOB, "accepted")
    assert raised.value.code == code


def git(repo, *args):
    import subprocess

    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def approved(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init")
    doc = repo / "tutorial.md"
    original = b"title\r\n\x60\x60\x60python\r\nvalue = 1\r\n\x60\x60\x60\r\nend"
    expected = original.replace(b"value = 1", b"value = 2")
    doc.write_bytes(original)
    git(repo, "add", ".")
    git(repo, "-c", "user.name=S06", "-c", "user.email=s06@example.invalid", "commit", "-m", "seed")
    from tutorial_doctor.binding import repo_hash

    patch = '[{"block_id":1,"new_source":"value = 2"}]'
    job = SavedJob(
        schema_version=1, job_id=JOB,
        binding=Binding(candidate_id="fixture", doc_hash=digest(original),
                        repo_hash=repo_hash(repo), patch_hash=digest(patch.encode()),
                        repo_path=str(repo.resolve()), doc_path=doc.name,
                        result_hash=digest(expected)),
        patch=patch, runs=[],
    )
    checkpoint = tmp_path / "checkpoint.sqlite"
    seed(checkpoint, job)
    approve_job(checkpoint, JOB, "accepted")
    return checkpoint, doc, original, expected


def test_apply_failure_and_repeat(approved, monkeypatch):
    from tutorial_doctor import binding
    from tutorial_doctor.graph import apply_job

    checkpoint, doc, original, expected = approved

    def fail(*args):
        raise PermissionError("injected replace failure")

    with monkeypatch.context() as patch:
        patch.setattr(binding.os, "replace", fail)
        with pytest.raises(JobError, match="writeback failed") as error:
            apply_job(checkpoint, JOB)
        assert error.value.code == 2
    assert doc.read_bytes() == original
    assert sorted(path.name for path in doc.parent.iterdir()) == [".git", doc.name]
    with SqliteSaver.from_conn_string(str(checkpoint)) as saver:
        state = _approval_graph(saver).get_state(_config(JOB))
    saved = SavedJob.model_validate_json(state.values["job"])
    assert (saved.write_state, saved.write_error) == ("prepared", "PermissionError")
    assert apply_job(checkpoint, JOB) == "applied"
    assert doc.read_bytes() == expected
    stat = doc.stat()
    assert apply_job(checkpoint, JOB) == "already_applied"
    assert doc.stat().st_mtime_ns == stat.st_mtime_ns


def test_apply_recovers_after_replace(approved, monkeypatch):
    from tutorial_doctor import binding
    from tutorial_doctor.graph import apply_job

    checkpoint, doc, _, expected = approved
    replace = binding.os.replace

    def interrupted(source, target):
        replace(source, target)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(binding.os, "replace", interrupted)
        with pytest.raises(KeyboardInterrupt):
            apply_job(checkpoint, JOB)
    assert doc.read_bytes() == expected
    assert apply_job(checkpoint, JOB) == "recovered"
    assert apply_job(checkpoint, JOB) == "already_applied"


def cli_apply(checkpoint):
    import subprocess
    import sys

    return subprocess.run(
        [sys.executable, "-c", "from tutorial_doctor.cli import app; app()",
         "apply", JOB, "--state-dir", str(checkpoint.parent)],
        capture_output=True, text=True, timeout=20,
    )


def test_concurrent_apply(approved, monkeypatch):
    from tutorial_doctor import binding
    from tutorial_doctor.graph import apply_job

    checkpoint, doc, original, expected = approved
    replace = binding.os.replace

    def competing(source, target):
        result = cli_apply(checkpoint)
        assert result.returncode == 4
        assert "job or document is locked" in result.stderr
        assert doc.read_bytes() == original
        replace(source, target)

    monkeypatch.setattr(binding.os, "replace", competing)
    assert apply_job(checkpoint, JOB) == "applied"
    assert doc.read_bytes() == expected


@pytest.mark.parametrize("when", ["before_check", "after_check"])
def test_k04_external_editor(approved, monkeypatch, when):
    from tutorial_doctor import binding
    from tutorial_doctor.graph import apply_job

    checkpoint, doc, original, expected = approved
    external = original + b" external edit"
    replace = binding.os.replace
    fingerprint = binding.repo_hash

    def edit_before_hash(*args, **kwargs):
        doc.write_bytes(external)
        return fingerprint(*args, **kwargs)

    def edit_after_checks(source, target):
        doc.write_bytes(external)
        replace(source, target)

    if when == "before_check":
        monkeypatch.setattr(binding, "repo_hash", edit_before_hash)
        with pytest.raises(JobError, match="repository changed before replace"):
            apply_job(checkpoint, JOB)
        assert doc.read_bytes() == external
    else:
        monkeypatch.setattr(binding.os, "replace", edit_after_checks)
        assert apply_job(checkpoint, JOB) == "applied"
        assert doc.read_bytes() == expected


@pytest.mark.parametrize("tamper", ["patch", "path", "version", "head", "rejected"])
def test_apply_refuses_tampering(approved, tamper):
    checkpoint, doc, original, _ = approved
    code = 4
    if tamper == "head":
        git(doc.parent, "-c", "user.name=S06", "-c", "user.email=s06@example.invalid",
            "commit", "--allow-empty", "-m", "new HEAD")
        reason = "repository binding changed"
    else:
        with SqliteSaver.from_conn_string(str(checkpoint)) as saver:
            graph = _approval_graph(saver)
            config = _config(JOB)
            job = SavedJob.model_validate_json(graph.get_state(config).values["job"])
            data = job.model_dump()
            if tamper == "patch":
                data["patch"] += " "
                reason = "candidate patch changed"
            elif tamper == "path":
                data["binding"]["doc_path"] = "../outside.md"
                reason = "approval binding changed"
            elif tamper == "rejected":
                data["approval"]["decision"] = "rejected"
                reason = "accepted approval required"
            else:
                del data["schema_version"]
                code, reason = 2, "incompatible checkpoint"
            import json

            graph.update_state(config, {"job": json.dumps(data)}, as_node="decide")
    result = cli_apply(checkpoint)
    assert result.returncode == code
    assert reason in result.stderr
    assert doc.read_bytes() == original


def test_apply_rejects_link_escape(approved, tmp_path):
    import os
    import subprocess

    checkpoint, doc, original, _ = approved
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / doc.name).write_bytes(original)
    original_repo = doc.parent
    backup = tmp_path / "repo-original"
    original_repo.rename(backup)
    if os.name == "nt":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(original_repo), str(outside)],
            capture_output=True, check=True,
        )
    else:
        original_repo.symlink_to(outside, target_is_directory=True)
    result = cli_apply(checkpoint)
    assert result.returncode == 4
    assert "repository path changed" in result.stderr
    assert (outside / doc.name).read_bytes() == original
    assert (backup / doc.name).read_bytes() == original


def test_windows_readonly_apply_can_retry(approved):
    import os
    import stat

    if os.name != "nt":
        pytest.skip("Windows read-only replacement semantics")
    checkpoint, doc, original, expected = approved
    doc.chmod(stat.S_IREAD)
    try:
        failed = cli_apply(checkpoint)
        assert failed.returncode == 2
        assert "writeback failed" in failed.stderr
        assert doc.read_bytes() == original
        assert sorted(path.name for path in doc.parent.iterdir()) == [".git", doc.name]
    finally:
        doc.chmod(stat.S_IREAD | stat.S_IWRITE)
    assert cli_apply(checkpoint).returncode == 0
    assert doc.read_bytes() == expected

@pytest.mark.parametrize("after_replace", [False, True])
def test_process_crash_at_writeback(approved, after_replace):
    import json
    import subprocess
    import sys

    checkpoint, doc, original, expected = approved
    worker = """
import os
import sys
from pathlib import Path
from tutorial_doctor import graph

replace = graph.replace_document

def crash(*args):
    if sys.argv[3] == 'True':
        replace(*args)
    os._exit(77)

graph.replace_document = crash
graph.apply_job(Path(sys.argv[1]), sys.argv[2])
"""
    crash = subprocess.run(
        [sys.executable, "-c", worker, str(checkpoint), JOB, str(after_replace)],
        capture_output=True, timeout=20,
    )
    assert crash.returncode == 77, crash.stderr
    assert doc.read_bytes() == (expected if after_replace else original)
    resumed = cli_apply(checkpoint)
    assert resumed.returncode == 0, resumed.stderr
    assert json.loads(resumed.stdout)["status"] == ("recovered" if after_replace else "applied")
    assert doc.read_bytes() == expected
    timestamp = doc.stat().st_mtime_ns
    repeated = cli_apply(checkpoint)
    assert repeated.returncode == 0, repeated.stderr
    assert json.loads(repeated.stdout)["status"] == "already_applied"
    assert doc.stat().st_mtime_ns == timestamp
