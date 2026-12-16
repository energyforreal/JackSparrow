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
        "candle_confirmed": True,
        "require_candle_confirm": True,
        "spec_version": "tcp-v2.2",
        "primary_pattern": {"name": "chp_bull_flag"},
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


def test_tcp_authority_skips_mtf_floor_when_approved() -> None:
    reason = algorithmic_entry_reject(
        decision_path=ALGO_DECISION_PATH,
        signal="BUY",
        algo_score=40.0,
        algo_signal_validated=False,
        tcp=_approved_tcp(),
        tcp_authority=True,
    )
    assert reason is None


def test_breakout_requires_closed_bar_flag() -> None:
    tcp = _approved_tcp()
    tcp["breakout_bar_closed"] = False
    ok, reason = validate_tcp_entry(tcp, signal="BUY")
    assert not ok
    assert reason == "tcp_breakout_not_closed"