"""Read-only prerequisite checks; no credentials or raw subprocess errors are emitted."""

import os
import shutil
import subprocess
import sys
from typing import TypedDict

import psutil

RSS_LIMIT_BYTES = 150 * 1024 * 1024


class Diagnostics(TypedDict):
    python_version: str
    python_supported: bool
    docker_status: str
    api_key_configured: bool
    rss_bytes: int
    peak_rss_bytes: int
    memory_ok: bool
    ready: bool


def docker_status() -> str:
    """Use a fixed, bounded read-only Docker command, never tutorial input."""
    executable = shutil.which("docker")
    if executable is None:
        return "missing"
    try:
        # Discard engine output: it is unnecessary and may contain local details.
        result = subprocess.run(
            [executable, "info", "--format", "{{.OSType}}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "timeout"
    except OSError:
        return "unavailable"
    if result.returncode != 0:
        return "unavailable"
    return "ready" if result.stdout.strip() == b"linux" else "unsupported_engine"


def collect_diagnostics() -> Diagnostics:
    """Report current and peak memory; a missing API key is valid for mock use."""
    docker = docker_status()
    process = psutil.Process()
    memory = process.memory_info()
    if sys.platform == "win32":
        peak = int(memory.peak_wset)
    else:
        import resource

        raw_peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        peak = int(raw_peak if sys.platform == "darwin" else raw_peak * 1024)
    # The OS high-water counter can lag the current RSS sample.
    peak = max(peak, memory.rss)
    supported = sys.version_info[:2] == (3, 12)
    memory_ok = peak < RSS_LIMIT_BYTES
    return {
        "python_version": ".".join(map(str, sys.version_info[:3])),
        "python_supported": supported,
        "docker_status": docker,
        "api_key_configured": bool(os.environ.get("TUTORIAL_DOCTOR_API_KEY")),
        "rss_bytes": memory.rss,
        "peak_rss_bytes": peak,
        "memory_ok": memory_ok,
        "ready": supported and docker == "ready" and memory_ok,
    }
