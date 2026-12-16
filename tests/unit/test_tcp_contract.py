"""TCP contract serialization."""

from agent.strategy.tcp.contract import (
    SetupKind,
    TcpSetup,
    TcpState,
    ZoneIntegrity,
    append_decision_event,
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


def test_decision_payload_zone_null_without_zone_id() -> None:
    setup = TcpSetup(setup_id="x", symbol="BTCUSD", direction="LONG")
    payload = build_tcp_decision_payload(
        setup,
        approved=False,
        trend_valid=False,
        consolidation_qualified=False,
        breakout_bar_closed=False,
    )
    assert payload["zone"]["low"] is None
    assert payload["zone"]["high"] is None


def test_decision_payload_accepts_dashboard() -> None:
    setup = TcpSetup(setup_id="x", symbol="BTCUSD", direction="LONG")
    mini = {"pipeline": [], "explanation": {"human_summary": "hold"}}
    payload = build_tcp_decision_payload(
        setup,
        approved=False,
        trend_valid=False,
        consolidation_qualified=False,
        breakout_bar_closed=False,
        dashboard=mini,
    )
    assert payload["dashboard"]["explanation"]["human_summary"] == "hold"


def test_setup_from_dict_backward_compatible() -> None:
    legacy = {"setup_id": "old", "symbol": "BTCUSD", "direction": "LONG"}
    setup = TcpSetup.from_dict(legacy)
    assert setup.setup_kind == SetupKind.TREND_CONTINUATION.value
    assert setup.zone_integrity == ZoneIntegrity.HOLDING.value
    assert setup.decision_events == []


def test_decision_payload_v22_nested_sections() -> None:
    setup = TcpSetup(
        setup_id="BTCUSD-TC-LONG-1",
        symbol="BTCUSD",
        direction="LONG",
        setup_kind=SetupKind.TREND_CONTINUATION.value,
        impulse_detected=True,
        pullback_detected=True,
        consolidation_tier="SHORT",
        zone_id="z1",
        zone_low=100.0,
        zone_high=101.0,
        location_class="ESTABLISHED_SUPPORT",
    )
    append_decision_event(setup, "L2", "zone_selected", zone_id="z1")
    payload = build_tcp_decision_payload(
        setup,
        approved=False,
        trend_valid=True,
        consolidation_qualified=True,
        breakout_bar_closed=False,
        candlestick_detail={"type": "cdl_hammer", "confirmation_valid": True},
    )
    assert payload["setup_kind"] == "TREND_CONTINUATION"
    assert payload["impulse"]["detected"] is True
    assert payload["consolidation"]["tier"] == "SHORT"
    assert payload["location"]["location_class"] == "ESTABLISHED_SUPPORT"
    assert len(payload["decision"]["events"]) == 1


def test_tcp_mtf_ready_state_breakout_only() -> None:
    assert tcp_mtf_ready_state("breakout") == TcpState.BREAKOUT_CONFIRMED.value
    assert (
        tcp_mtf_ready_state("breakout", retest_enabled=True)
        == TcpState.RETEST_CONFIRMED.value
    )