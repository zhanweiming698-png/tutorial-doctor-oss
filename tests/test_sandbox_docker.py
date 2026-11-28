import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tutorial_doctor import sandbox
from tutorial_doctor.markdown import parse_document
from tutorial_doctor.sandbox import LABEL, NAME, DockerBackend

pytestmark = pytest.mark.docker


def run(repo: Path, *sources: str, image: str | None = None):
    # pytest creates this fixture root as 0700 on Linux. The runner uses UID 65534.
    if sys.platform != "win32":
        repo.chmod(0o755)
    blocks = parse_document(
        "".join(f"```python\n{source}\n```\n" for source in sources).encode()
    ).blocks
    backend = DockerBackend() if image is None else DockerBackend(image)
    result = backend.run(blocks, repo)
    if result.container_id:
        assert subprocess.run(
            ["docker", "container", "ls", "-aq", "--no-trunc",
             "--filter", f"id={result.container_id}"],
            capture_output=True, check=True, timeout=5,
        ).stdout == b""
    return result


def test_limits_import_shared_state_and_output(tmp_path: Path) -> None:
    (tmp_path / "sample_module.py").write_text("TOKEN = 41\n", encoding="utf-8")
    result = run(tmp_path, """
from sample_module import TOKEN
""", """
assert TOKEN + 1 == 42
i = 0
while i < 256:
    print('x' * 4095)
    print('y' * 4095, file="stderr")
    i = i + 1
""")
    assert result.status == "passed", result
    record = result.block_results[1]
    assert record.stdout == ("x" * 4095 + "\n") * 16 and record.stdout_truncated
    assert record.stderr == ("y" * 4095 + "\n") * 16 and record.stderr_truncated


def test_first_error_and_environment_classification(tmp_path: Path) -> None:
    (tmp_path / "sample_module.py").write_text("TOKEN = 41\n", encoding="utf-8")
    result = run(tmp_path, "value = 3", "assert value == 4", "raise RuntimeError()")
    assert result.status == "tutorial_error"
    assert [block.block_index for block in result.block_results] == [1, 2]
    assert result.block_results[-1].exc_type == "AssertionError"
    assert run(tmp_path, "from missing_s03_fixture import VALUE").status == "environment_error"
    assert run(tmp_path, "from sample_module import missing_symbol").status == "tutorial_error"
    assert run(tmp_path, "pass", image="tutorial-doctor-s03:missing").status == (
        "environment_error"
    )


def test_oom(tmp_path: Path) -> None:
    assert run(tmp_path, "allocation = 'x' * (512 * 1024 * 1024)").status == "oom"


@pytest.mark.parametrize(
    "source", ["print('x'.upper())", "if False:\n    import os", "print = 4\nprint(1)"]
)
def test_unsupported_syntax_fails_closed(tmp_path: Path, source: str) -> None:
    result = run(tmp_path, source)
    assert result.status == "protocol_error" and result.exit_code == 12


def test_repository_module_is_data(tmp_path: Path) -> None:
    (tmp_path / "sample_module.py").write_text("# module\nTOKEN = len('x')", encoding="utf-8")
    from tutorial_doctor.graph import check_document

    (tmp_path / "lesson.md").write_text(
        "```python\nfrom sample_module import TOKEN\n```\n", encoding="utf-8",
    )
    if sys.platform != "win32":
        tmp_path.chmod(0o755)
    result, _ = check_document(tmp_path, Path("lesson.md"))
    assert result.status == "protocol_error" and result.exit_code == 12
    assert result.diagnostic is not None
    assert (result.diagnostic.path, result.diagnostic.block_id, result.diagnostic.lineno) == (
        "sample_module.py", 1, 2,
    )


def test_json_like_user_output_is_data(tmp_path: Path) -> None:
    message = '{"schema_version": 2, "status": "passed"}'
    result = run(tmp_path, f"print({message!r})", "assert False")
    assert result.status == "tutorial_error"
    assert result.block_results[0].stdout == message + "\n"
    assert result.block_results[1].status == "tutorial_error"


@pytest.mark.parametrize("operation", ["create", "rm"])
def test_lost_docker_response(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    docker = sandbox._docker

    def lose_response(*args: str) -> subprocess.CompletedProcess[bytes]:
        response = docker(*args)
        if args[0] == operation:
            raise subprocess.TimeoutExpired(args, 5)
        return response

    monkeypatch.setattr(sandbox, "_docker", lose_response)
    result = run(tmp_path, "print('fixture')")
    assert result.container_id is not None
    assert result.status == ("environment_error" if operation == "create" else "passed")


def test_timeout_and_cross_process_exclusion(tmp_path: Path) -> None:
    script = (
        "from pathlib import Path; from tutorial_doctor.sandbox import DockerBackend; "
        "from tutorial_doctor.markdown import parse_document; "
        "blocks = parse_document(b'```py\\nwhile True: pass\\n```\\n').blocks; "
        "print(DockerBackend().run(blocks, Path.cwd()).status)"
    )
    with subprocess.Popen(
        [sys.executable, "-c", script], cwd=tmp_path, stdout=subprocess.PIPE,
    ) as worker:
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            existing = subprocess.check_output(
                ["docker", "ps", "-q", "--filter", f"label={LABEL}"], timeout=5,
            ).splitlines()
            if existing:
                break
            time.sleep(0.15)
        stdout, _ = worker.communicate(timeout=30) if not existing else (b"", None)
        assert len(existing) == 1, stdout
        try:
            container = json.loads(subprocess.check_output(
                ["docker", "inspect", existing[0].decode()], timeout=5,
            ))[0]
            config = container["HostConfig"]
            assert container["Config"]["User"] == "65534:65534"
            assert config["NetworkMode"] == "none" and config["ReadonlyRootfs"]
            assert config["Memory"] == config["MemorySwap"] == 256 * 1024 * 1024
            assert config["NanoCpus"] == 10**9 and config["PidsLimit"] == 32
            assert config["Tmpfs"]["/tmp"] == "rw,noexec,nosuid,nodev,size=64m"
            repo = next(item for item in container["Mounts"] if item["Destination"] == "/repo")
            assert not repo["RW"]
            probe = subprocess.check_output(
                ["docker", "exec", existing[0].decode(), "/usr/local/bin/python", "-I", "-c",
                 "from pathlib import Path; import os; "
                 "group = Path('/sys/fs/cgroup'); "
                 "print(os.getuid(), *sorted(os.listdir('/sys/class/net'))); "
                 "print(*( (group / name).read_text().strip() for name in "
                 "('memory.max', 'memory.swap.max', 'cpu.max', 'pids.max'))); "
                 "mounts = Path('/proc/self/mountinfo').read_text().splitlines(); "
                 "print(*(entry.split()[5] for entry in mounts "
                 "if entry.split()[4] in ('/', '/repo', '/tmp'))); "
                 "disk = os.statvfs('/tmp'); print(disk.f_blocks * disk.f_frsize)"],
                timeout=5,
            ).decode().splitlines()
            assert probe[:2] == ["65534 lo", "268435456 0 100000 100000 32"]
            options = [item.split(",") for item in probe[2].split()]
            assert sum("ro" in item for item in options) == 2
            assert any({"noexec", "nosuid", "nodev"} <= set(item) for item in options)
            assert probe[3] == "67108864"
            second = run(tmp_path, "print(1)")
            assert second.status == "environment_error" and second.container_id is None
        finally:
            stdout, _ = worker.communicate(timeout=30)
        assert stdout.strip() == b"timeout"
    assert subprocess.check_output(
        ["docker", "ps", "-aq", "--filter", f"name=^{NAME}$"], timeout=5,
    ) == b""


@pytest.mark.parametrize(("source", "exit_code", "code", "lineno", "exc_type"), [
    ("pass", 0, None, None, None),
    ("assert False, 'private lesson data'", 1, "tutorial_error", 12, "AssertionError"),
    ("async def route():\n    pass", 2, "unsupported_syntax", 12, "UnsupportedSyntax"),
    ("x = 'a' * (512 * 1024 * 1024)", 1, "oom", None, None),
    ("from absent_module import X", 2, "environment_error", None, None),
])
def test_check_diagnostic(tmp_path, source, exit_code, code, lineno, exc_type):
    if sys.platform != "win32":
        tmp_path.chmod(0o755)
    guide = tmp_path / "guide"
    guide.mkdir()
    (guide / "lesson.md").write_bytes((
        "# 中文\n\n```python\npass\n```\n\n<!-- doctor:skip -->\n"
        "```python\npass\n```\n```python\n"
        + source + "\n```\n"
    ).replace("\n", "\r\n").encode())
    process = subprocess.run(
        [sys.executable, "-c", "from tutorial_doctor.cli import app; app()",
         "check", "guide/lesson.md", "--repo", str(tmp_path)],
        capture_output=True, timeout=30,
    )
    assert process.returncode == exit_code, process.stdout + process.stderr
    report = json.loads(process.stdout)
    assert report["blocks"] == 2
    if code is None:
        assert report == {"status": "passed", "blocks": 2}
        return
    diagnostic = report["diagnostic"]
    assert diagnostic["code"] == code
    assert diagnostic["path"] == "guide/lesson.md"
    assert diagnostic["block_id"] == (3 if lineno else None)
    assert diagnostic["lineno"] == lineno
    assert diagnostic["exc_type"] == exc_type
    assert b"private lesson data" not in process.stdout
