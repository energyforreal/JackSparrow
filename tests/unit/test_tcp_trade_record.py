"""Enriched trade records."""

from agent.strategy.tcp.contract import TcpParams, TcpSetup
from agent.strategy.tcp.tcp_entry import BreakoutResult
from research.swinging.tcp_execution_sim import SimTrade
from research.swinging.tcp_trade_record import build_trade_record


def test_build_trade_record_includes_pattern_fields() -> None:
    setup = TcpSetup(
        setup_id="X",
        symbol="BTCUSD",
        direction="LONG",
        primary_pattern={"name": "chp_double_bottom", "quality": 0.7},
        confirmation_candles=["cdl_hammer"],
        consolidation_tier="SHORT",
        stop_loss=98.0,
    )
    sim = SimTrade(
        setup_id="X",
        direction="LONG",
        entry=100.0,
        exit=102.0,
        r_multiple=1.0,
        exit_reason="take_profit_hit",
        entry_bar_idx=1,
        exit_bar_idx=2,
    )
    breakout = BreakoutResult(
        qualified=True,
        reason=None,
        bar_timestamp="t",
        boundary=99.0,
        close=100.5,
        volume_ratio=1.2,
        extension_atr=0.3,
    )
    row = build_trade_record(
        setup=setup,
        sim=sim,
        params=TcpParams(),
        entry_time="2024-01-01T00:00:00+00:00",
        atr_5m=2.0,
        breakout=breakout,
        candle_score=0.65,
    )
    assert row["chart_pattern"] == "chp_double_bottom"
    assert row["candle_pattern"] == "cdl_hammer"
    assert row["breakout_strength_atr"] == 0.3