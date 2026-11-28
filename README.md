# Tutorial-Doctor

**Find broken Python examples in Markdown, propose a minimal patch, and verify it before a human approves the change.**

[简体中文](README.zh-CN.md) · [Usage](docs/USAGE.md) · [Architecture](docs/ARCHITECTURE.md) · [Contributing](CONTRIBUTING.md)

Tutorial-Doctor is an experimental command-line tool for maintainers of small, controlled Python tutorials. It combines source retrieval, optional AI suggestions, deterministic patch checks, real Docker verification, and persistent human approval.

**Version 0.1.0 is a restricted prototype, not a general Python execution engine or an autonomous documentation maintainer.** It supports a small Python subset; ordinary function calls, classes, packages, and framework applications are outside the current execution contract.

## Why this exists

Code changes while documentation stays behind. A renamed constant or an outdated value can quietly break a tutorial. Tutorial-Doctor checks executable Markdown blocks, collects relevant source evidence, and produces a reviewable patch instead of silently rewriting the document.

Use it for simple constant imports, scalar expressions, assertions, and examples whose expected behavior is explicit. For a few examples that need no repair suggestions, ordinary tests or doctest may be a simpler choice.

## What it does

- Parses fenced `python` / `py` blocks while preserving non-code bytes and original formatting.
- Executes blocks in order in one restricted Docker run, sharing scalar variables across blocks.
- Retrieves bounded source and Git evidence using AST analysis and BM25, without embeddings or a vector database.
- Uses offline mock responses by default; explicitly supports the DeepSeek gateway.
- Rejects removed/weakened assertions and other listed unsafe patch patterns.
- Re-runs the entire tutorial in a clean container after each accepted candidate; at most two candidates per job.
- Saves a standard patch and an offline HTML report, then pauses for approval.
- Separates approval from atomic application and binds both to document, repository, and patch hashes.
- Persists job state and an append-only cost ledger for recovery and request accounting.

```mermaid
flowchart LR
    A[Markdown] --> B[Docker baseline]
    B -->|passes| C[Done: no model request]
    B -->|tutorial fails| D[Retrieve evidence]
    D --> E[Suggest patch]
    E --> F[Deterministic gates]
    F --> G[Clean Docker rerun]
    G -->|passes| H[Human approval]
    H --> I[Separate atomic apply]
```

## Quick start

Prerequisites: **Python 3.12**, Git, [uv](https://docs.astral.sh/uv/), and Docker with a running **Linux container engine**. On Windows, Docker Desktop with its Linux engine is suitable. Initial dependency installation and base-image retrieval require network access; tutorial execution is offline.

```sh
git clone https://github.com/zhanweiming698-png/tutorial-doctor-oss.git
cd tutorial-doctor-oss
uv sync --locked --group dev
docker build --network none -t tutorial-doctor-s03:restricted docker
uv run --locked tutorial-doctor doctor
```

If the pinned base image is not cached, Docker must retrieve it before the build can complete. `--network none` restricts build steps; it does not make the initial image download offline.

### No-key demo on Windows

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/demo_s09.ps1
```

The script creates a temporary sample repository, verifies a failing tutorial, supplies a mock candidate, runs real Docker verification, explicitly approves and applies the patch, then verifies and reverses it. It makes **zero model API requests**. Temporary output paths are printed for inspection.

### Manual demo on Linux, macOS, or Windows

The included example deliberately starts with `value = 1` and `assert value == 2`. From the repository root:

```sh
uv run --locked tutorial-doctor check examples/tutorial.md --repo .
uv run --locked tutorial-doctor heal examples/tutorial.md --repo . --model mock --mock-response examples/mock-response.json --state-dir ../tutorial-doctor-demo-state
```

The expected exit codes are **1** (broken tutorial) and **3** (verified candidate waiting for approval). These are intentional, not installation failures. Follow the JSON `job_id` and `artifacts` fields, then use the review and approval commands in [Usage](docs/USAGE.md). `heal` does not change the original document.

## Supported scope

| Supported | Not supported |
|---|---|
| UTF-8 Markdown, at most 1 MiB / 20 executable blocks | Notebooks and other programming languages |
| Scalars, single-name assignments, arithmetic, comparisons | Lists, dictionaries, attribute access, arbitrary calls |
| `if`, `while`, `assert`, `pass`, built-in `print` | User-defined functions, classes, package imports |
| `from module import NAME`, including aliases | General Python SDKs, FastAPI, databases, GPU workloads |
| Flat modules containing scalar constants | Runtime dependency installation or network access |
| Related preceding-block evidence with explicit permission | Guaranteed semantic repair or adversarial-code isolation |

Place `<!-- doctor:skip -->` immediately before a Python fence to skip it. See [Usage](docs/USAGE.md) for parsing and execution limits.

## AI, privacy, and cost

`check` and offline mock repair make no model requests. Remote repair requires explicit `--model deepseek` and `TUTORIAL_DOCTOR_API_KEY` in the process environment. A healthy baseline makes no model requests.

The default remote payload contains the failing block, a redacted error summary, and candidate-format instructions. `--allow-source` permits evidence from selected repository-relative Python files; `--allow-preceding-blocks` permits related earlier blocks. Redaction is applied, but only authorize material you are permitted to send to the provider. The request body is capped at 8192 bytes.

The current gateway fixes its endpoint, model, and conservative CNY pricing in code. It uses a global ledger with a CNY 12 new-call stop threshold and CNY 15 hard ceiling. These are cumulative ledger limits, not a monthly subscription. Unknown usage remains reserved. Check provider availability and current pricing before enabling paid use; changing undocumented environment variables does not reconfigure these values. See [Security](SECURITY.md) and [Usage](docs/USAGE.md).

## Results and limitations

Earlier internal evaluation on 16 frozen synthetic drift samples reported **2/16 successful repairs** for both one-shot and two-attempt repair. This is narrow historical evidence, not a general success-rate claim. The public fixture has newly generated synthetic Git metadata; private logs and original development history are intentionally not distributed. No paid-model result has been re-certified for this public snapshot.

The strongest part of this prototype is its verification and approval workflow. Its main limitations are the narrow execution language, limited repair success, and the need for a maintainer to decide whether an old assertion is itself obsolete. Passing a finite set of gates is not proof of semantic equivalence.

See [Public validation](docs/VALIDATION.md) for checks of this export and [Roadmap](docs/ROADMAP.md) for possible future work.

## Development

```sh
python scripts/check_docs.py
uv run --locked pytest -q -m "not docker and not live_llm"
uv run --locked ruff check .
uv run --locked mypy src
uv run --locked pytest -q -m docker
```

Run Docker tests serially; do not use parallel pytest workers. CI runs deterministic checks and real Docker tests without API credentials. Public fixture history contains only two newly generated artificial SDK versions; it is not this project's development history.

## License

[MIT](LICENSE). Dependencies and the Docker base image retain their respective licenses; see [Third-party notices](THIRD_PARTY_NOTICES.md).
