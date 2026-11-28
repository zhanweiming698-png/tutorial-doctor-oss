"""S01 prerequisite behavior, including failure paths and credential redaction."""

import json
import subprocess
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from tutorial_doctor import diagnostics
from tutorial_doctor.cli import app


@pytest.mark.parametrize("configured", [False, True])
def test_doctor_mock_needs_no_key_and_never_prints_secret(monkeypatch, configured):
    monkeypatch.setattr(diagnostics, "docker_status", lambda: "ready")
    if configured:
        monkeypatch.setenv("TUTORIAL_DOCTOR_API_KEY", "S01-secret-not-for-output")
    else:
        monkeypatch.delenv("TUTORIAL_DOCTOR_API_KEY", raising=False)
    result = CliRunner().invoke(app, ["doctor"])
    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout)
    assert report["api_key_configured"] is configured
    assert report["peak_rss_bytes"] >= report["rss_bytes"] > 0
    assert "S01-secret" not in result.output


@pytest.mark.parametrize("state", ["missing", "timeout", "unavailable", "unsupported_engine"])
def test_doctor_environment_failure_is_nonzero(monkeypatch, state):
    monkeypatch.setattr(diagnostics, "docker_status", lambda: state)
    result = CliRunner().invoke(app, ["doctor"])
    assert result.exit_code == 2
    assert json.loads(result.stdout)["docker_status"] == state


def test_memory_limit_failure(monkeypatch):
    monkeypatch.setattr(diagnostics, "docker_status", lambda: "ready")
    monkeypatch.setattr(diagnostics, "RSS_LIMIT_BYTES", 1)
    result = CliRunner().invoke(app, ["doctor"])
    assert result.exit_code == 2
    assert not json.loads(result.stdout)["memory_ok"]


@pytest.mark.parametrize(
    "mode,expected",
    [
        ("missing", "missing"),
        ("timeout", "timeout"),
        ("error", "unavailable"),
        ("failed", "unavailable"),
        ("windows", "unsupported_engine"),
        ("linux", "ready"),
    ],
)
def test_docker_probe(monkeypatch, mode, expected):
    monkeypatch.setattr(
        diagnostics.shutil, "which", lambda _: None if mode == "missing" else "docker"
    )

    def run(args, **kwargs):
        assert args == ["docker", "info", "--format", "{{.OSType}}"]
        assert kwargs["timeout"] == 5
        assert kwargs.get("shell", False) is False
        if mode == "timeout":
            raise subprocess.TimeoutExpired(args, 5)
        if mode == "error":
            raise OSError("sensitive engine detail")
        return SimpleNamespace(returncode=1 if mode == "failed" else 0, stdout=mode.encode())

    monkeypatch.setattr(diagnostics.subprocess, "run", run)
    assert diagnostics.docker_status() == expected


def test_help_and_unknown_command():
    runner = CliRunner()
    assert runner.invoke(app, ["--help"]).exit_code == 0
    assert runner.invoke(app, ["unknown-command"]).exit_code == 2


@pytest.mark.parametrize(
    "peak,expected",
    [(150 * 1024 * 1024 - 1, 0), (150 * 1024 * 1024, 2), (150 * 1024 * 1024 + 1, 2)],
)
def test_real_memory_threshold(monkeypatch, peak, expected):
    monkeypatch.setattr(diagnostics, "docker_status", lambda: "ready")
    monkeypatch.setattr(diagnostics.sys, "platform", "win32")
    monkeypatch.setattr(
        diagnostics.psutil,
        "Process",
        lambda: SimpleNamespace(memory_info=lambda: SimpleNamespace(rss=peak, peak_wset=peak)),
    )
    result = CliRunner().invoke(app, ["doctor"])
    assert result.exit_code == expected


def test_unsupported_python(monkeypatch):
    monkeypatch.setattr(diagnostics, "docker_status", lambda: "ready")
    monkeypatch.setattr(diagnostics.sys, "version_info", (3, 11, 0))
    result = CliRunner().invoke(app, ["doctor"])
    assert result.exit_code == 2
    assert not json.loads(result.stdout)["python_supported"]
