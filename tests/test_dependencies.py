"""R4.3: inspect the project environment, not the user's global packages."""

import importlib.metadata
import json
import subprocess
import sys
import tomllib
from pathlib import Path

BANNED = {
    "torch",
    "transformers",
    "sentence-transformers",
    "chromadb",
    "faiss",
    "sqlite-vec",
    "faiss-cpu",
    "faiss-gpu",
    "pymilvus",
    "milvus",
    "sentence_transformers",
}


def test_installed_and_locked_dependencies_are_lightweight():
    installed = {
        d.metadata["Name"].lower().replace("_", "-") for d in importlib.metadata.distributions()
    }
    locked = {p["name"] for p in tomllib.loads(Path("uv.lock").read_text())["package"]}
    assert not installed & BANNED
    assert not locked & BANNED


def test_cli_import_does_not_load_workflow_or_heavy_modules():
    code = "import tutorial_doctor.cli,sys,json;print(json.dumps(sorted(sys.modules)))"
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=10
    )
    loaded = {name.split(".")[0] for name in json.loads(result.stdout)}
    assert not loaded & (BANNED | {"langgraph", "langchain_core", "langchain_openai", "ragas"})


def test_sqlite_saver_operates_without_vector_extension():
    from langgraph.checkpoint.sqlite import SqliteSaver

    with SqliteSaver.from_conn_string(":memory:") as saver:
        saver.setup()
        assert list(saver.list(None)) == []
