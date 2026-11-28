"""Collect reproducible retrieval inputs from canonical benchmark snapshots."""

import json
import os
import subprocess
from collections.abc import Iterator
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal

from .binding import JobError, digest
from .llm import (
    DEEPSEEK_MODEL,
    BudgetLedger,
    DeepSeekGateway,
    MockGateway,
    paid_ledger_path,
)
from .markdown import Document, parse_document
from .retrieval import build_index
from .sandbox import DockerBackend, RunResult

BUNDLE_HASH = "f1d473291813266f84c61dada729947ef10b20b1d2fce2c3c2e4ca450895a188"
MANIFEST_HASHES = {
    "dev": "aa06da1eb46d60ac42bb0a01254ad9ac11449fe6102e4ab74bfddfe4e16a3509",
    "holdout": "511cb91444a7ea59d69c50e9e5ee089a294ff8085ee16bbe40fc07be27ec4210",
}


def _replay(responses: Iterator[str], _: str) -> str:
    return next(responses)


def _compare(
    sample: dict[str, Any], document: Document, repo: Path, backend: DockerBackend,
    ledger: BudgetLedger, baseline: RunResult, live: DeepSeekGateway | None,
) -> dict[str, object]:
    from .graph import REPAIR_PROMPT_VERSION, _heal

    symbol, value = sample["expected_signature"].split(" = ", 1)
    block = document.executable[0]
    candidates = [
        f"from mini_pay_sdk import {symbol}\nassert {symbol} == {expected}"
        for expected in ("None", value)
    ]
    if sample["change"] == "rename":
        old_import, assertion = block.source.splitlines()
        old_symbol = old_import.split()[-1]
        candidates = [
            f"from mini_pay_sdk import {name} as {old_symbol}\n{assertion}"
            for name in (old_symbol, symbol)
        ]
    responses = [
        json.dumps({
            "replacements": [{
                "block_id": block.id,
                "new_source": source,
            }],
            "rationale": "Frozen mock candidate",
            "citations": [],
        })
        for source in candidates
    ]
    outcomes = {}
    arms: tuple[tuple[str, Literal[1, 2]], ...] = (("one_shot", 1), ("closed_loop", 2))
    for name, limit in arms:
        replay = iter(responses)
        result = _heal(
            repo, document, live or MockGateway(ledger, partial(_replay, replay)), backend,
            max_attempts=limit, baseline_run=baseline,
        )
        outcomes[name] = {
            "status": result.status, "success": result.candidate is not None,
            "baseline_exit": result.baseline.exit_code,
            "calls": sum(bool(ledger.events(key)) for key in result.request_ids),
            "ledger_events": {key: ledger.events(key) for key in result.request_ids},
            "attempts": [
                {"rejection": attempt.rejection,
                 "gate_passed": attempt.gate.passed if attempt.gate else None,
                 "gate_rules": [v.rule for v in attempt.gate.violations] if attempt.gate else [],
                 "docker_status": attempt.reverify.status if attempt.reverify else None,
                 "docker_exit": attempt.reverify.exit_code if attempt.reverify else None}
                for attempt in result.attempts
            ],
        }
    return {
        "source": "deepseek_api" if live else "mock-frozen-label-replay-v2",
        "model": DEEPSEEK_MODEL if live else "mock",
        "prompt_version": f"s05-repair-v{REPAIR_PROMPT_VERSION}",
        **({"max_output_tokens": 1024} if live else {"max_output_bytes": 1_048_576}),
        "retrieval": {"enabled": True, "token_budget": 2500},
        "success_criterion": "gate_passed_and_full_docker_passed",
        "outcomes": outcomes,
    }


def collect(
    split: Literal["dev", "holdout"], fixture: Path, *, mock_comparison: bool = False,
    state_dir: Path | None = None,
) -> dict[str, object]:
    if state_dir is not None:
        key = os.environ.get("TUTORIAL_DOCTOR_API_KEY", "")
        if not key or mock_comparison:
            raise JobError("live eval requires a key and excludes mock comparison", 2)
        if (state_dir / "budget.sqlite").resolve() != paid_ledger_path():
            raise JobError("live eval requires the global ledger directory", 2)
        live = DeepSeekGateway(key=key, repository=Path.cwd().resolve())
    else:
        live = None
    fixture = fixture.resolve()
    directory = fixture / split
    bundle = fixture / "history.bundle"
    manifest_bytes = (directory / "manifest.json").read_bytes()
    manifest_hash = digest(manifest_bytes)
    bundle_bytes = bundle.read_bytes()
    if manifest_hash != MANIFEST_HASHES[split] or digest(bundle_bytes) != BUNDLE_HASH:
        raise JobError("benchmark manifest or bundle digest mismatch", 2)
    manifest = json.loads(manifest_bytes)
    inputs = []
    for sample in manifest["samples"]:
        payload = (directory / sample["tutorial"]).read_bytes()
        if digest(payload) != sample["sha256"]:
            raise JobError(f"benchmark tutorial digest mismatch: {sample['id']}", 2)
        inputs.append((sample, parse_document(payload)))

    rows = []
    with TemporaryDirectory(prefix="tutorial-doctor-s08-") as temporary:
        root = Path(temporary)
        snapshot_bundle = root / "history.bundle"
        snapshot_bundle.write_bytes(bundle_bytes)
        repo = root / "sdk"
        version = manifest["versions"]["v2.0"]
        for command in (
            ["clone", "--quiet", "--config", "core.autocrlf=false",
             str(snapshot_bundle), str(repo)],
            ["-C", str(repo), "checkout", "--quiet", "--detach", version],
        ):
            result = subprocess.run(["git", *command], capture_output=True, timeout=30)
            if result.returncode:
                raise JobError("unable to check out frozen benchmark", 2)
        backend = DockerBackend()
        ledger = live.ledger if live else (
            BudgetLedger(root / "budget.sqlite", {}) if mock_comparison else None
        )
        index = build_index(repo)
        for sample, document in inputs:
            run = backend.run(document.executable, repo)
            row = {
                **sample, "baseline_status": run.status, "docker_exit": run.exit_code,
                "retrieved_context_ids": [], "reference_context_ids": [sample["expected_symbol"]],
                "context_tokens": None, "expected_position_matches": None,
                "failure": run.status,
                **({} if live else {"api_requests": 0, "cost_cny": "0"}),
            }
            if run.status == "tutorial_error":
                failed = run.block_results[-1]
                if failed.exc_type == sample["exception"]:
                    block = next(b for b in document.executable if b.id == failed.block_index)
                    evidence = index.search(block.source, failed.exc_type or "")
                    row.update(
                        retrieved_context_ids=[item.symbol.id for item in evidence.evidence],
                        context_tokens=evidence.context_tokens,
                        expected_position_matches=any(
                            item.symbol.id == sample["expected_symbol"]
                            and item.symbol.lineno == sample["expected_line"]
                            and item.symbol.signature == sample["expected_signature"]
                            for item in evidence.evidence
                        ),
                        failure=None,
                    )
                else:
                    row["failure"] = "unexpected_exception"
            if ledger is not None and row["failure"] is None:
                row["live_comparison" if live else "mock_comparison"] = _compare(
                    sample, document, repo, backend, ledger, run, live,
                )
            rows.append(row)
    return {
        "split": split, "manifest_sha256": manifest_hash, "bundle_sha256": BUNDLE_HASH,
        "sdk_versions": manifest["versions"], "sample_denominator": len(rows), "samples": rows,
        "status": "unverified",
        "unverified": ["IDBased", "one_shot", "closed_loop", "faithfulness"],
        "ledger_committed_micro_cny": live.ledger.committed_micro() if live else 0,
        **({} if live else {"api_requests": 0, "cost_cny": "0"}),
    }
