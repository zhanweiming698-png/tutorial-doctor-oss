"""Byte-preserving Git patches and offline audit artifacts."""

import json
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from difflib import diff_bytes, unified_diff
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory


def git_patch(path: str, original: bytes, revised: bytes) -> bytes:
    def quote(prefix: str) -> bytes:
        raw = (prefix + path).encode("utf-8")
        return b'"' + b"".join(
            bytes([byte]) if 32 <= byte < 127 and byte not in (34, 92)
            else f"\\{byte:03o}".encode("ascii")
            for byte in raw
        ) + b'"'

    def lines(data: bytes) -> list[bytes]:
        parts = data.split(b"\n")
        return [part + b"\n" for part in parts[:-1]] + ([parts[-1]] if parts[-1] else [])

    left, right = quote("a/"), quote("b/")
    body = diff_bytes(unified_diff, lines(original), lines(revised), left, right)
    return b"diff --git " + left + b" " + right + b"\n" + b"".join(
        line if line.endswith(b"\n") else line + b"\n\\ No newline at end of file\n"
        for line in body
    )


def render_report(sections: dict[str, str], patch: bytes | None = None) -> bytes:
    secret = os.environ.get("TUTORIAL_DOCTOR_API_KEY")

    def safe_text(value: str) -> str:
        if secret:
            value = value.replace(secret, "[redacted]")
        value = re.sub(
            r"(?i)(\b(?:api[_-]?key|token|password|secret)\s*[:=]\s*|\bbearer\s+)"
            r"""(?:"[^"\r\n]*"|'[^'\r\n]*'|[^\s,;]+)""",
            r"\1[redacted]", value,
        )
        return escape(value)

    content = "".join(
        f"<section><h2>{safe_text(title)}</h2><pre>{safe_text(value)}</pre></section>"
        for title, value in sections.items()
    )
    if patch is not None:
        patch_lines = patch.decode().split("\n")[3:]
        before = "\n".join(line for line in patch_lines if not line.startswith("+"))
        after = "\n".join(line for line in patch_lines if not line.startswith("-"))
        content += (
            '<div class="diff">'
            f"<section><h2>Before</h2><pre>{safe_text(before)}</pre></section>"
            f"<section><h2>After</h2><pre>{safe_text(after)}</pre></section></div>"
        )
    head = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy"
      content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Tutorial Doctor report</title>
<style>
  :root { color-scheme: light dark; background: #f4f5ef; color: #20261e;
    font: 16px/1.55 system-ui, sans-serif; }
  main { max-width: 67rem; margin: auto; padding: clamp(.75rem, 4vw, 3rem); }
  h1 { font-size: clamp(1.6rem, 4vw, 2.5rem); line-height: 1.2; }
  h2 { font-size: 1.08rem; margin: 0 0 .5rem; }
  section { margin-block: 1rem; padding: 1rem; border: 1px solid #bcc7b7;
    border-radius: .45rem; background: #fff; overflow-wrap: anywhere; }
  pre { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere;
    font: .9rem/1.65 ui-monospace, monospace; }
  .diff { display: grid; gap: 1rem; grid-template-columns: repeat(2, minmax(0, 1fr)); }
  @media (max-width: 42rem) { .diff { grid-template-columns: minmax(0, 1fr); } }
  @media (prefers-color-scheme: dark) {
    :root { background: #151a16; color: #edf2e9; }
    section { background: #212923; border-color: #536456; }
  }
</style>
<body><main><h1>Tutorial Doctor report</h1>
"""
    return (head + content + "</main></body>\n</html>\n").encode()


@contextmanager
def stage_artifacts(
    directory: Path, manifest: dict[str, object], patch: bytes, report: bytes,
    events: list[dict[str, object]],
) -> Iterator[None]:
    directory.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".staging-", dir=directory.parent) as staging:
        staged = Path(staging) / "job"
        staged.mkdir()
        (staged / "fix.patch").write_bytes(patch)
        (staged / "report.html").write_bytes(report)
        with (staged / "cost_ledger.jsonl").open("ab") as ledger:
            for event in events:
                ledger.write((json.dumps({**event, "event_id": event["seq"]}) + "\n").encode())
        with (staged / "manifest.json").open("xb") as target:
            target.write((json.dumps(manifest, ensure_ascii=True, indent=2) + "\n").encode())
        yield
        staged.rename(directory)
