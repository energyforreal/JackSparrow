"""TCP setup execution ledger."""

from agent.strategy.tcp.setup_execution_ledger import (
    clear_setup_ledger,
    is_setup_executed,
    mark_setup_executed,
)


def test_setup_ledger_tracks_one_execution() -> None:
    clear_setup_ledger()
    assert is_setup_executed("BTCUSD", "setup-1") is False
    mark_setup_executed("BTCUSD", "setup-1")
    assert is_setup_executed("BTCUSD", "setup-1") is True
    assert is_setup_executed("BTCUSD", "setup-2") is False
    clear_setup_ledger("BTCUSD")
    assert is_setup_executed("BTCUSD", "setup-1") is False