"""TCP trading intelligence dashboard payload."""

from agent.strategy.tcp.contract import TcpParams, TcpSetup, TcpState
from agent.strategy.tcp.dashboard import build_tcp_dashboard


def _params() -> TcpParams:
    return TcpParams(zone_proximity_atr=0.75)


def test_trend_identified_zone_waiting() -> None:
    setup = TcpSetup(
        setup_id="s1",
        symbol="BTCUSD",
        direction="SHORT",
        state=TcpState.TREND_IDENTIFIED.value,
        trend_bias="SHORT",
        trend_patterns=["4h:chp_dt_detected"],
    )
    events = [
        (
            "tcp_zone_waiting",
            {
                "price": 100000.0,
                "nearest_low": 101000.0,
                "nearest_high": 101500.0,
                "distance": 1000.0,
                "zone_count": 2,
            },
        ),
    ]
    dash = build_tcp_dashboard(
        setup,
        params=_params(),
        events=events,
        price=100000.0,
        atr_1h=None,
    )
    pipeline = dash["pipeline"]
    assert pipeline[0]["status"] == "PASSED"
    assert pipeline[1]["status"] == "WAITING"
    assert pipeline[1]["reason_code"] == "ZONE_NOT_APPROACHED"
    assert pipeline[1]["observed"].get("distance_atr") is None
    assert pipeline[1]["observed"]["distance"] == 1000.0
    assert dash["next_expected_event"]["code"] == "WAIT_FOR_ZONE_APPROACH"
    outstanding = dash["explanation"]["outstanding_requirements"]
    assert len(outstanding) >= 1
    assert dash["setup_score"]["points"] == 20.0


def test_zone_waiting_distance_atr() -> None:
    setup = TcpSetup(
        setup_id="s1",
        symbol="BTCUSD",
        direction="SHORT",
        state=TcpState.TREND_IDENTIFIED.value,
        trend_bias="SHORT",
    )
    events = [
        ("tcp_zone_waiting", {"distance": 750.0}),
    ]
    dash = build_tcp_dashboard(
        setup,
        params=_params(),
        events=events,
        atr_1h=1000.0,
    )
    zone_stage = dash["pipeline"][1]
    assert zone_stage["observed"]["distance_atr"] == 0.75


def test_consolidation_waiting_diagnostics() -> None:
    setup = TcpSetup(
        setup_id="s1",
        symbol="BTCUSD",
        direction="LONG",
        state=TcpState.ZONE_APPROACHED.value,
        zone_id="z1",
        zone_low=99000.0,
        zone_high=99500.0,
    )
    events = [
        (
            "tcp_consolidation_waiting",
            {"reason": "compression_failed", "range_atr": 3.1, "patterns": []},
        ),
    ]
    dash = build_tcp_dashboard(
        setup,
        params=_params(),
        events=events,
        consolidation_qualified=False,
    )
    cons = dash["pipeline"][2]
    assert cons["status"] == "WAITING"
    assert cons["observed"]["range_atr"] == 3.1


def test_entry_approved_all_passed() -> None:
    setup = TcpSetup(
        setup_id="s1",
        symbol="BTCUSD",
        direction="LONG",
        state=TcpState.ENTRY_APPROVED.value,
        trend_bias="LONG",
        entry_price=100.0,
        stop_loss=95.0,
        take_profit=110.0,
    )
    dash = build_tcp_dashboard(
        setup,
        params=_params(),
        events=[],
        approved=True,
        signal="BUY",
        execution_authorized=False,
        confidence_qualified=True,
        signal_confidence=0.72,
    )
    assert all(stage["status"] == "PASSED" for stage in dash["pipeline"])
    assert dash["setup_score"]["points"] == 100.0
    assert dash["signal_confidence"]["qualified"] is True