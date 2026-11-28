import json

import pytest

from tutorial_doctor.sandbox_protocol import ProtocolError, validate_records


def record(index: int, **changes: object) -> bytes:
    data: dict[str, object] = {
        "schema_version": 2,
        "run_nonce": "run-1",
        "block_index": index,
        "status": "passed",
        "exc_type": None,
        "exc_msg": None,
        "lineno": None,
        "stdout": "",
        "stderr": "",
        "stdout_truncated": False,
        "stderr_truncated": False,
    }
    if changes.get("schema_version") == 3:
        data["module_path"] = None
    data.update(changes)
    return json.dumps(data).encode() + b"\n"


def test_order_and_first_error() -> None:
    assert [r.block_index for r in validate_records(
        [record(1), record(3)], [1, 3], "run-1", 0
    )] == [1, 3]
    failure = record(1, status="tutorial_error", exc_type="ValueError", exc_msg="")
    assert validate_records([failure], [1, 3], "run-1", 10)[0].status == "tutorial_error"
    with pytest.raises(ProtocolError):
        validate_records([failure, record(3)], [1, 3], "run-1", 10)


@pytest.mark.parametrize(
    ("lines", "exit_code"),
    [
        ([record(1)], 0),
        ([record(1), record(3, schema_version=1)], 0),
        ([record(1), record(1)], 0),
        ([record(3), record(1)], 0),
        ([record(1), record(3)], 137),
        ([record(1), record(3)], 10),
        ([record(1), record(3, run_nonce="stale")], 0),
        ([record(1), record(3, stdout="中" * 21846)], 0),
        ([record(1), record(3, stderr="\ud800")], 0),
        ([record(1), record(3, block_index=True)], 0),
        ([record(1), record(3).replace(b'{', b'{"block_index": 3, ', 1)], 0),
        ([record(1), record(3).rstrip(b"\n")], 0),
    ],
)
def test_reject_inconsistent_records(lines: list[bytes], exit_code: int) -> None:
    with pytest.raises(ProtocolError):
        validate_records(lines, [1, 3], "run-1", exit_code)


def test_v3_unsupported_terminal_and_mixed_versions() -> None:
    from tutorial_doctor.sandbox_protocol import IncompatibleProtocol

    passed = record(1, schema_version=3)
    unsupported = record(
        3, schema_version=3, status="unsupported_syntax",
        exc_type="UnsupportedSyntax", exc_msg="unsupported", lineno=2,
    )
    assert validate_records(
        [passed, unsupported], [1, 3, 4], "run-1", 12, version=3,
    )[-1].lineno == 2
    for lines, exit_code in [
        ([passed], 12),
        ([passed, unsupported], 10),
        ([passed, unsupported.replace(b'UnsupportedSyntax', b'AssertionError')], 12),
        ([passed, unsupported.replace(b'"module_path": null', b'"module_path": "../x.py"')], 12),
        ([passed, unsupported, record(4, schema_version=3)], 12),
        ([passed, unsupported.replace(b'"lineno": 2', b'"lineno": 0')], 12),
    ]:
        with pytest.raises(ProtocolError):
            validate_records(lines, [1, 3, 4], "run-1", exit_code, version=3)
    with pytest.raises(IncompatibleProtocol):
        validate_records([record(1), unsupported], [1, 3], "run-1", 12, version=2)
    with pytest.raises(IncompatibleProtocol):
        validate_records([passed, record(3)], [1, 3], "run-1", 0, version=3)
    with pytest.raises(ProtocolError):
        validate_records([record(1)], [1, 3], "run-1", 12, version=2)
