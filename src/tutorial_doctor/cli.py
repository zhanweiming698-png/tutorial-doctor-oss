"""Thin command-line presentation layer."""

import json
import sqlite3
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Literal, Never

import typer

from tutorial_doctor.binding import JobError
from tutorial_doctor.diagnostics import collect_diagnostics
from tutorial_doctor.markdown import MarkdownError

app = typer.Typer(no_args_is_help=True, help="Verify and maintain Python tutorials.")


@app.callback()
def main() -> None:
    """Tutorial-Doctor CLI."""


@app.command()
def doctor() -> None:
    """Check local prerequisites without running tutorials or calling a model."""
    report = collect_diagnostics()
    typer.echo(json.dumps(report, ensure_ascii=True))
    if not report["ready"]:
        raise typer.Exit(code=2)


@app.command()
def check(doc: Path, repo: Annotated[Path, typer.Option()]) -> None:
    """Run tutorial blocks in Docker and report the result."""
    from .graph import check_document

    try:
        result, count = check_document(repo, doc)
    except (JobError, MarkdownError, OSError) as exc:
        _fail(exc)
    report: dict[str, object] = {"status": result.status, "blocks": count}
    if result.diagnostic is not None:
        report["diagnostic"] = asdict(result.diagnostic)
    typer.echo(json.dumps(report))
    raise typer.Exit(_status_code(result.status))


def _status_code(status: str) -> int:
    return {
        "passed": 0, "tutorial_error": 1, "timeout": 1, "oom": 1,
        "exhausted": 1, "budget_error": 5,
    }.get(status, 2)


@app.command()
def heal(
    doc: Path, repo: Annotated[Path, typer.Option()],
    state_dir: Annotated[Path, typer.Option(envvar="TUTORIAL_DOCTOR_STATE_DIR")],
    mock_response: Annotated[Path | None, typer.Option()] = None,
    model: Annotated[Literal["mock", "deepseek"], typer.Option()] = "mock",
    allow_source: Annotated[
        list[str] | None, typer.Option(help="Allow evidence from a repository-relative .py file.")
    ] = None,
    allow_preceding_blocks: Annotated[
        bool, typer.Option(help="Send related preceding blocks of this tutorial to DeepSeek.")
    ] = False,
) -> None:
    """Verify the tutorial and publish a passing candidate for approval."""
    from .graph import start_cli_job

    try:
        result, job, artifacts = start_cli_job(
            repo, doc, state_dir, model, mock_response, tuple(allow_source or ()),
            allow_preceding_blocks=allow_preceding_blocks,
        )
    except (JobError, MarkdownError, OSError, sqlite3.Error, UnicodeError) as exc:
        _fail(exc)
    if job is not None:
        typer.echo(json.dumps({"job_id": job.job_id, "runs": job.runs,
                               "artifacts": str(artifacts / job.job_id),
                               "binding": job.binding.model_dump()}))
        raise typer.Exit(3)
    report: dict[str, object] = {"status": result.status}
    if result.diagnostic_code is not None:
        report["diagnostic"] = {"code": result.diagnostic_code}
    if result.evidence_status:
        report["evidence_status"] = result.evidence_status
    typer.echo(json.dumps(report))
    raise typer.Exit(_status_code(result.status))


@app.command()
def diff(
    job: str,
    state_dir: Annotated[Path, typer.Option(envvar="TUTORIAL_DOCTOR_STATE_DIR")],
) -> None:
    """Write the verified Git patch to standard output."""
    from .graph import diff_job

    try:
        patch = diff_job(state_dir / "checkpoint.sqlite", job)
        sys.stdout.buffer.write(patch)
    except (JobError, OSError, sqlite3.Error) as exc:
        _fail(exc)


@app.command()
def eval(
    split: Annotated[Literal["dev", "holdout"], typer.Option(help="Frozen benchmark split.")],
    fixture_dir: Annotated[Path, typer.Option(help="Path to the frozen SDK fixture.")] = Path(
        "benchmarks/fixtures/mini_pay_sdk"
    ),
    mock_comparison: Annotated[
        bool, typer.Option(help="Run a fixed zero-API comparison through the Docker judge.")
    ] = False,
    live_state_dir: Annotated[Path | None, typer.Option(help="Enable paid DeepSeek eval.")] = None,
) -> None:
    """Collect frozen benchmark evidence in Docker and report unverified metrics."""
    from .graph import evaluate

    try:
        report = evaluate(
            split, fixture_dir, mock_comparison=mock_comparison, state_dir=live_state_dir,
        )
    except (JobError, MarkdownError, OSError, subprocess.TimeoutExpired) as exc:
        _fail(exc)
    typer.echo(json.dumps(report, ensure_ascii=True))
    raise typer.Exit(2)


@app.command()
def approve(
    job: str,
    state_dir: Annotated[Path, typer.Option(envvar="TUTORIAL_DOCTOR_STATE_DIR")],
    accept: bool = False, reject: bool = False,
) -> None:
    """Record a decision for a paused job."""
    from .graph import approve_job

    if accept == reject:
        _fail(JobError("specify exactly one of --accept and --reject", 2))
    try:
        saved = approve_job(state_dir / "checkpoint.sqlite", job,
                            "accepted" if accept else "rejected")
    except (JobError, OSError, sqlite3.Error) as exc:
        _fail(exc)
    assert saved.approval is not None
    typer.echo(saved.approval.model_dump_json())
    if reject:
        raise typer.Exit(4)


def _fail(exc: Exception) -> Never:
    message = str(exc) if isinstance(exc, (JobError, MarkdownError)) else "local I/O error"
    typer.echo(json.dumps({"error": message}), err=True)
    raise typer.Exit(exc.code if isinstance(exc, JobError) else 2)


@app.command()
def apply(
    job: str,
    state_dir: Annotated[Path, typer.Option(envvar="TUTORIAL_DOCTOR_STATE_DIR")],
) -> None:
    """Apply the authorized patch atomically."""
    from .graph import apply_job

    try:
        status = apply_job(state_dir / "checkpoint.sqlite", job)
    except (JobError, OSError, sqlite3.Error) as exc:
        _fail(exc)
    typer.echo(json.dumps({"status": status}))
