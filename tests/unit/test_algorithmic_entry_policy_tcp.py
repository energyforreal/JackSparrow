"""TCP gate in algorithmic entry policy."""

from agent.core.algorithmic_entry_policy import algorithmic_entry_reject, validate_tcp_entry
from agent.strategy.contract import ALGO_DECISION_PATH


def _approved_tcp() -> dict:
    return {
        "approved": True,
        "state": "ENTRY_APPROVED",
        "setup_id": "BTCUSD-LONG-1",
        "direction": "LONG",
        "breakout_bar_closed": True,
        "stop_loss": 49000.0,
        "take_profit": 52000.0,
        "entry_price": 50000.0,
    }


def test_validate_tcp_missing_metadata() -> None:
    ok, reason = validate_tcp_entry(None)
    assert not ok
    assert reason == "tcp_metadata_missing"


def test_tcp_required_rejects_without_metadata() -> None:
    reason = algorithmic_entry_reject(
        decision_path=ALGO_DECISION_PATH,
        signal="BUY",
        algo_score=80,
        tcp_required=True,
    )
    assert reason == "tcp_metadata_missing"


def test_approved_tcp_does_not_also_require_the_mtf_score_floor() -> None:
    reason = algorithmic_entry_reject(
        decision_path=ALGO_DECISION_PATH,
        signal="BUY",
        algo_score=37.5,
        algo_signal_validated=False,
        tcp=_approved_tcp(),
        tcp_required=True,
    )
    assert reason is None


def test_tcp_required_passes_with_valid_metadata() -> None:
    reason = algorithmic_entry_reject(
        decision_path=ALGO_DECISION_PATH,
        signal="BUY",
        algo_score=80,
        algo_signal_validated=True,
        tcp=_approved_tcp(),
        tcp_required=True,
    )
    assert reason is None


def test_consolidation_mode_skips_breakout_bar_requirement() -> None:
    tcp = {
        "approved": True,
        "state": "ENTRY_APPROVED",
        "setup_id": "BTCUSD-LONG-1",
        "direction": "LONG",
        "entry_mode": "consolidation",
        "breakout_bar_closed": False,
        "consolidation": {"qualified": True},
        "stop_loss": 49000.0,
        "take_profit": 52000.0,
        "entry_price": 50000.0,
    }
    ok, reason = validate_tcp_entry(tcp, signal="BUY")
    assert ok
    assert reason == "tcp_approved"


def test_consolidation_mode_requires_qualified_compression() -> None:
    tcp = {
        "approved": True,
        "state": "ENTRY_APPROVED",
        "setup_id": "BTCUSD-LONG-1",
        "direction": "LONG",
        "entry_mode": "consolidation",
        "breakout_bar_closed": False,
        "consolidation": {"qualified": False},
        "stop_loss": 49000.0,
        "take_profit": 52000.0,
        "entry_price": 50000.0,
    }
    ok, reason = validate_tcp_entry(tcp, signal="BUY")
    assert not ok
    assert reason == "tcp_consolidation_not_qualified"