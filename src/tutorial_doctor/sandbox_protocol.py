"""Structural checks for untrusted sandbox result records."""

import json
from collections.abc import Iterable, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

OUTPUT_LIMIT = 65536
MAX_LINE = 6 * (2 * OUTPUT_LIMIT + 4096 + 256) + 1024
TUTORIAL_ERROR_EXIT = 10
UNSUPPORTED_EXIT = 12


class ProtocolError(ValueError):
    """The records and the observed execution state do not agree."""


class IncompatibleProtocol(ProtocolError):
    """A record disagrees with the image protocol version."""


class BlockResult(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    schema_version: int
    run_nonce: str
    block_index: int
    status: Literal["passed", "tutorial_error", "unsupported_syntax"]
    exc_type: str | None
    exc_msg: str | None
    lineno: int | None
    module_path: str | None = None
    stdout: str
    stderr: str
    stdout_truncated: bool
    stderr_truncated: bool


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError("duplicate JSON key")
        result[key] = value
    return result


def _parse_line(line: bytes) -> BlockResult:
    if len(line) > MAX_LINE or not line.endswith(b"\n") or b"\n" in line[:-1]:
        raise ProtocolError("invalid result framing")
    try:
        payload = json.loads(line.decode("utf-8"), object_pairs_hook=_unique_object)
        block = BlockResult.model_validate(payload)
        fields = (
            (block.stdout, OUTPUT_LIMIT),
            (block.stderr, OUTPUT_LIMIT),
            (block.exc_type, 256),
            (block.exc_msg, 4096),
            (block.module_path, 512),
        )
        if any(value is not None and len(value.encode()) > limit for value, limit in fields):
            raise ProtocolError("result field exceeds byte limit")
    except ProtocolError:
        raise
    except (ValueError, RecursionError):
        raise ProtocolError("invalid result record") from None
    return block


def validate_records(
    lines: Iterable[bytes], block_ids: Sequence[int], nonce: str, exit_code: int,
    *, version: int = 2,
) -> tuple[BlockResult, ...]:
    """Check framing and consistency. The caller establishes execution provenance."""
    if len(block_ids) > 20 or len(set(block_ids)) != len(block_ids):
        raise ProtocolError("invalid expected block IDs")
    if exit_code not in (0, TUTORIAL_ERROR_EXIT, UNSUPPORTED_EXIT):
        raise ProtocolError("unexpected container exit")
    results: list[BlockResult] = []
    failed = False
    for index, line in enumerate(lines):
        if failed or index >= len(block_ids):
            raise ProtocolError("unexpected extra block result")
        block = _parse_line(line)
        if block.schema_version != version:
            raise IncompatibleProtocol("unexpected record version")
        if (block.run_nonce, block.block_index) != (nonce, block_ids[index]):
            raise ProtocolError("unexpected nonce or block ID")
        if ("module_path" in block.model_fields_set) != (version == 3):
            raise ProtocolError("invalid fields for record version")
        if block.status == "unsupported_syntax" and (
            version != 3 or block.exc_type != "UnsupportedSyntax"
        ):
            raise ProtocolError("invalid unsupported syntax record")
        if block.module_path is not None:
            name = block.module_path.removeprefix("src/").removesuffix(".py")
            if (
                block.status != "unsupported_syntax"
                or not block.module_path.endswith(".py")
                or not name.isidentifier()
            ):
                raise ProtocolError("invalid module path")
        failed = block.status != "passed"
        if failed:
            if not block.exc_type or block.exc_msg is None:
                raise ProtocolError("missing exception metadata")
            if block.lineno is not None and block.lineno < 1:
                raise ProtocolError("invalid exception line number")
        elif any(value is not None for value in (block.exc_type, block.exc_msg, block.lineno)):
            raise ProtocolError("unexpected exception metadata")
        results.append(block)
    terminal = results[-1].status if results else "passed"
    expected_exit = {"passed": 0, "tutorial_error": TUTORIAL_ERROR_EXIT,
                     "unsupported_syntax": UNSUPPORTED_EXIT}[terminal]
    if expected_exit != exit_code:
        raise ProtocolError("exit code and block status disagree")
    if not failed and len(results) != len(block_ids):
        raise ProtocolError("missing block result")
    return tuple(results)
