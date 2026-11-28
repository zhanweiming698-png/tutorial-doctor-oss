import subprocess
from html.parser import HTMLParser

import pytest

from tutorial_doctor.reporting import git_patch, render_report, stage_artifacts


def test_patch_applies_to_independent_copy(tmp_path):
    path = "中文 教程.md"
    original = "教程\r\n```python\r\nvalue = 1\r\n```\r\n尾".encode()
    revised = original.replace(b"value = 1", "value = '中文'".encode())
    target = tmp_path / path
    target.write_bytes(original)
    patch = tmp_path / "fix.patch"
    patch.write_bytes(git_patch(path, original, revised))
    for options in (["--check"], []):
        result = subprocess.run(
            ["git", "apply", *options, str(patch)], cwd=tmp_path, capture_output=True, timeout=10,
        )
        assert result.returncode == 0, result.stderr
    assert target.read_bytes() == revised


def test_report_escapes_every_section_and_redacts_known_credentials(monkeypatch):
    monkeypatch.setenv("TUTORIAL_DOCTOR_API_KEY", "fixture-unique-secret")
    marker = '</pre><img src="https://offline.invalid/probe"><script>probe()</script>'
    labels = ["Source", "Path", "Patch", "Log", "Model"]
    page = render_report({label: marker + " 中文 token=mock-secret fixture-unique-secret"
                          for label in labels}).decode()

    class Tags(HTMLParser):
        def handle_starttag(self, tag, attrs):
            assert tag not in {"img", "script", "link"}
            assert not any(name.startswith("on") or name == "src" for name, _ in attrs)

    Tags().feed(page)
    assert page.count("&lt;script&gt;probe()&lt;/script&gt;") == len(labels)
    assert "中文" in page
    assert "mock-secret" not in page
    assert "fixture-unique-secret" not in page


def test_artifact_publish_keeps_failed_transaction_invisible(tmp_path):
    destination = tmp_path / "job"
    with pytest.raises(OSError, match="checkpoint"):
        with stage_artifacts(destination, {}, b"patch", b"report", []):
            assert not destination.exists()
            raise OSError("checkpoint")
    assert list(tmp_path.iterdir()) == []
    with stage_artifacts(destination, {}, b"patch", b"report", []):
        assert not destination.exists()
    assert {path.name for path in destination.iterdir()} == {
        "fix.patch", "report.html", "cost_ledger.jsonl", "manifest.json",
    }
