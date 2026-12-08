"""algorithmic_signal_fields includes TCP metadata from market_context."""

from backend.services.agent_event_subscriber import algorithmic_signal_fields


def test_rebuild_trading_decision_includes_tcp() -> None:
    tcp = {
        "strategy": "TCP",
        "state": "CONSOLIDATION_DETECTED",
        "direction": "LONG",
        "approved": False,
    }
    payload = {"symbol": "BTCUSD", "signal": "HOLD", "confidence": 0.0}
    market_context = {
        "decision_path": "algorithmic",
        "algo_score": 0.0,
        "tcp": tcp,
        "execution_plan": {"sl_tp_source": "tcp"},
    }
    out = algorithmic_signal_fields(payload, market_context)
    td = out["trading_decision"]
    assert td["tcp"] == tcp
    assert td["state"] == "CONSOLIDATION_DETECTED"