"""Check the public documentation layout and local Markdown links."""

import re
from pathlib import Path

root = Path(__file__).resolve().parents[1]
required = (
    "README.md", "README.zh-CN.md", "LICENSE", "SECURITY.md", "CONTRIBUTING.md",
    "THIRD_PARTY_NOTICES.md", "docs/USAGE.md", "docs/ARCHITECTURE.md",
    "docs/VALIDATION.md", "docs/ROADMAP.md",
)
errors = [f"Missing {name}" for name in required if not (root / name).is_file()]
documents = list(root.glob("*.md")) + list((root / "docs").rglob("*.md"))
documents += list((root / "benchmarks").rglob("README.md"))
for doc in documents:
    content = doc.read_text(encoding="utf-8")
    for target in re.findall(r"\]\(([^)]+)\)", content):
        if "://" in target or target.startswith("#"):
            continue
        if not (doc.parent / target.split("#")[0]).is_file():
            errors.append(f"{doc.relative_to(root)}: missing link {target}")
if errors:
    raise SystemExit("\n".join(errors))
print(f"PASS: {len(documents)} public documents, local links, required publication files")
