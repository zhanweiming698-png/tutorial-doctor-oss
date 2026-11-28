import subprocess
import sys
from pathlib import Path

import pytest

from tutorial_doctor.llm import MICRO, BudgetError, BudgetLedger, MockGateway, Price, Usage

PRICES = {"fixture": Price(MICRO, MICRO, "offline CNY fixture")}


def test_budget_reopen_and_idempotence(tmp_path: Path) -> None:
    path = tmp_path / "ledger.db"
    ledger = BudgetLedger(path, PRICES)
    with pytest.raises(BudgetError, match="unknown price"):
        ledger.reserve("unknown", "missing", Usage(1, 1))
    assert ledger.reserve("a", "fixture", Usage(8, 4))
    ledger.uncertain("a")
    ledger.uncertain("a")
    ledger = BudgetLedger(path, {"fixture": Price(1, 1, "new fixture")})
    assert ledger.committed_micro() == 12 * MICRO
    assert not ledger.reserve("a", "fixture", Usage(8, 4))
    with pytest.raises(BudgetError, match="budget limit"):
        ledger.reserve("retry", "fixture", Usage(1, 0))
    with pytest.raises(BudgetError, match="exceeds reservation"):
        ledger.settle("a", Usage(9, 0))
    ledger.settle("a", Usage(5, 1))
    ledger.settle("a", Usage(5, 1))
    with pytest.raises(BudgetError, match="conflicting settlement"):
        ledger.settle("a", Usage(4, 1))
    assert ledger.committed_micro() == 6 * MICRO
    assert [event["kind"] for event in ledger.events("a")] == ["reserved", "uncertain", "settled"]


def test_mock_dispatch_once(tmp_path: Path) -> None:
    ledger = BudgetLedger(tmp_path / "ledger.db", PRICES)
    calls: list[str] = []

    def responder(prompt: str) -> str:
        calls.append(prompt)
        return "{}"

    gateway = MockGateway(ledger, responder)
    assert gateway.propose("a", "prompt") == "{}"
    with pytest.raises(BudgetError, match="already recorded"):
        gateway.propose("a", "prompt")
    assert calls == ["prompt"]
    assert ledger.committed_micro() == 0


def test_disconnect_retains_reservation_and_prevents_redispatch(tmp_path: Path) -> None:
    path = tmp_path / "ledger.db"
    calls: list[str] = []

    def disconnect(prompt: str) -> str:
        calls.append(prompt)
        raise ConnectionError("offline transport disconnected")

    with pytest.raises(ConnectionError, match="offline transport"):
        MockGateway(BudgetLedger(path, {}), disconnect).propose("lost", "fixture")
    reopened = BudgetLedger(path, {})
    with pytest.raises(BudgetError, match="already recorded"):
        MockGateway(reopened, disconnect).propose("lost", "fixture")
    assert calls == ["fixture"]
    assert [event["kind"] for event in reopened.events("lost")] == ["reserved", "uncertain"]
    assert reopened.committed_micro() == 0


def test_cross_process_budget_and_restart(tmp_path: Path) -> None:
    path = tmp_path / "ledger.db"
    ledger = BudgetLedger(path, PRICES)
    worker = """
import sys
from pathlib import Path
from tutorial_doctor.llm import BudgetError, BudgetLedger, Price, Usage
ledger = BudgetLedger(Path(sys.argv[1]), {"fixture": Price(1000000, 1000000, "offline")})
print("ready", flush=True)
input()
try:
    ledger.reserve(sys.argv[2], "fixture", Usage(7, 0))
except BudgetError:
    sys.exit(5)
"""
    children = [
        subprocess.Popen(
            [sys.executable, "-c", worker, str(path), str(index)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        )
        for index in range(2)
    ]
    try:
        for child in children:
            assert child.stdout is not None
            assert child.stdout.readline().strip() == "ready"
        for child in children:
            assert child.stdin is not None
            child.stdin.write("\n")
            child.stdin.flush()
        assert sorted(child.wait(timeout=20) for child in children) == [0, 5]
        winner = str(next(index for index, child in enumerate(children) if child.returncode == 0))
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
            child.communicate()
    reopened = BudgetLedger(path, PRICES)
    assert reopened.committed_micro() == 7 * MICRO
    assert not reopened.reserve(winner, "fixture", Usage(7, 0))
    reopened.uncertain(winner)
    assert ledger.committed_micro() == 7 * MICRO
    reopened.settle(winner, Usage(3, 0))
    ledger.settle(winner, Usage(3, 0))
    assert ledger.committed_micro() == 3 * MICRO
