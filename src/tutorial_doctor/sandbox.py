"""Run tutorial diagnostics exclusively in a restricted Docker container."""

import json
import subprocess
import tempfile
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Thread
from typing import BinaryIO

from .markdown import MAX_BLOCKS, MAX_BYTES, CodeBlock
from .sandbox_protocol import (
    MAX_LINE,
    UNSUPPORTED_EXIT,
    BlockResult,
    IncompatibleProtocol,
    ProtocolError,
    validate_records,
)

IMAGE = "tutorial-doctor-s03:restricted"
NAME = "tutorial-doctor-s03-runner"
LABEL = "org.tutorial-doctor.s03"


@dataclass(frozen=True)
class ExecutionDiagnostic:
    code: str
    path: str | None
    block_id: int | None
    lineno: int | None
    summary: str
    exc_type: str | None = None


@dataclass(frozen=True)
class RunResult:
    status: str
    block_results: tuple[BlockResult, ...] = ()
    container_id: str | None = None
    exit_code: int | None = None
    elapsed_ms: int = 0
    host_rss_peak_bytes: int | None = None
    detail: str = ""
    diagnostic: ExecutionDiagnostic | None = None


def _docker(*args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["docker", *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=5, check=True,
    )


def _read_records(stream: BinaryIO, lines: list[bytes], limit: int) -> None:
    with stream:
        for _ in range(limit + 1):
            line = stream.readline(MAX_LINE + 1)
            if not line:
                break
            lines.append(line)
            if len(line) > MAX_LINE:
                break


def _remove_container(container_id: str) -> None:
    try:
        _docker("rm", "-f", container_id)
    except (OSError, subprocess.SubprocessError):
        # The daemon may have completed removal before the client lost its response.
        existing = _docker(
            "container", "ls", "-aq", "--no-trunc", "--filter", f"id={container_id}",
        ).stdout.splitlines()
        if container_id.encode() in existing:
            _docker("rm", "-f", container_id)


class DockerBackend:
    def __init__(self, image: str = IMAGE) -> None:
        self.image = image

    def run(self, blocks: Sequence[CodeBlock], repo_snapshot: Path) -> RunResult:
        selected = [(block.id, block.source) for block in blocks if not block.skip]
        if not selected:
            return RunResult("passed")
        ids = [index for index, _ in selected]
        if (
            len(ids) > MAX_BLOCKS or len(set(ids)) != len(ids)
            or sum(len(source.encode()) for _, source in selected) > MAX_BYTES
        ):
            return RunResult("protocol_error", detail="invalid block input")
        nonce = uuid.uuid4().hex
        started = time.monotonic()
        deadline = started + 20
        container_id = None
        result = RunResult("environment_error", detail="Docker unavailable or setup failed")
        try:
            root = repo_snapshot.resolve(strict=True)
            if not root.is_dir() or "," in str(root):
                return RunResult("environment_error", detail="invalid repository directory")
            image_metadata = _docker(
                "image", "inspect", "--format",
                '{{.Id}} {{index .Config.Labels "org.tutorial-doctor.protocol"}}', self.image,
            ).stdout.decode().split()
            if len(image_metadata) != 2 or image_metadata[1] not in {
                "restricted-v2", "restricted-v3",
            }:
                return RunResult("environment_error", detail="incompatible sandbox image")
            # The daemon reserves the fixed name atomically across host processes.
            # A stale reservation fails closed until that tool container is inspected.
            created = _docker(
                "create", "--pull=never", "-i", "--name", NAME, "--label", f"{LABEL}={nonce}",
                "--user", "65534:65534", "--network", "none", "--read-only",
                "--memory", "256m", "--memory-swap", "256m", "--cpus", "1",
                "--pids-limit", "32", "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=64m",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                "--log-driver", "none", "--workdir", "/repo",
                "--mount", f"type=bind,source={root},target=/repo,readonly",
                image_metadata[0],
            )
            container_id = created.stdout.decode().strip()
            version = int(image_metadata[1][-1])
            result = self._execute(container_id, selected, nonce, deadline, version)
        except (OSError, subprocess.SubprocessError):
            pass
        finally:
            if container_id is None:
                try:
                    matching = _docker(
                        "container", "ls", "-aq", "--no-trunc",
                        "--filter", f"label={LABEL}={nonce}",
                    ).stdout.splitlines()
                    if len(matching) == 1:
                        container_id = matching[0].decode()
                except (OSError, subprocess.SubprocessError):
                    pass
            if container_id is not None:
                try:
                    _remove_container(container_id)
                except (OSError, subprocess.SubprocessError):
                    result = RunResult("environment_error", detail="container cleanup failed")
        return replace(
            result, container_id=container_id, elapsed_ms=int((time.monotonic() - started) * 1000),
        )

    @staticmethod
    def _execute(
        container_id: str, blocks: list[tuple[int, str]], nonce: str, deadline: float, version: int
    ) -> RunResult:
        lines: list[bytes] = []
        with tempfile.TemporaryFile() as request:
            request.write(json.dumps({"blocks": blocks, "nonce": nonce}).encode())
            request.seek(0)
            with subprocess.Popen(
                ["docker", "start", "-ai", container_id], stdin=request,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            ) as process:
                assert process.stdout is not None
                reader = Thread(
                    target=_read_records, args=(process.stdout, lines, len(blocks)), daemon=True,
                )
                reader.start()
                try:
                    process.wait(timeout=max(0, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    try:
                        _docker("kill", container_id)
                    except (OSError, subprocess.SubprocessError):
                        pass
                    finally:
                        process.kill()
                        process.wait(timeout=5)
                    return RunResult("timeout")
                finally:
                    reader.join(timeout=2)
                if reader.is_alive():
                    return RunResult("protocol_error", detail="Docker output did not close")
        state = json.loads(
            _docker("container", "inspect", "--format", "{{json .State}}", container_id).stdout
        )
        code = int(state["ExitCode"])
        if state["OOMKilled"]:
            return RunResult("oom", exit_code=code)
        if state["Error"] or state["Status"] != "exited" or code == 11:
            return RunResult("environment_error", exit_code=code)
        try:
            records = validate_records(
                lines, [index for index, _ in blocks], nonce, code, version=version,
            )
        except IncompatibleProtocol:
            return RunResult("protocol_error", exit_code=code, detail="protocol_incompatible")
        except ProtocolError:
            return RunResult("protocol_error", exit_code=code)
        if code == UNSUPPORTED_EXIT:
            return RunResult("protocol_error", records, exit_code=code, detail="unsupported_syntax")
        if code:
            return RunResult("tutorial_error", records, exit_code=code)
        return RunResult("passed", records, exit_code=code)
