"""TCP contract serialization."""

from agent.strategy.tcp.contract import (
    TcpSetup,
    TcpState,
    build_tcp_decision_payload,
    tcp_mtf_ready_state,
)


def test_setup_round_trip() -> None:
    setup = TcpSetup(
        setup_id="BTCUSD-LONG-2024",
        symbol="BTCUSD",
        direction="LONG",
        zone_low=99.0,
        zone_high=101.0,
    )
    restored = TcpSetup.from_dict(setup.to_dict())
    assert restored.setup_id == setup.setup_id
    assert restored.zone_low == 99.0


def test_decision_payload_requires_approval_fields() -> None:
    setup = TcpSetup(setup_id="x", symbol="BTCUSD", direction="LONG")
    payload = build_tcp_decision_payload(
        setup,
        approved=True,
        trend_valid=True,
        consolidation_qualified=True,
        breakout_bar_closed=True,
    )
    assert payload["strategy"] == "TCP"
    assert payload["approved"] is True


def test_tcp_mtf_ready_state_breakout_only() -> None:
    assert tcp_mtf_ready_state("breakout") == TcpState.BREAKOUT_CONFIRMED.value
    assert (
        tcp_mtf_ready_state("breakout", retest_enabled=True)
        == TcpState.RETEST_CONFIRMED.value
    )