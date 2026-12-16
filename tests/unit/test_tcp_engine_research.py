"""Research plumbing: replay clock and injectable TcpParams."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

from agent.strategy.tcp.contract import TcpParams, TcpSetup, TcpState
from agent.strategy.tcp.engine import _advance_clock
from agent.strategy.tcp.tcp_entry import evaluate_breakout
from agent.strategy.tcp.tcp_state import setup_expired


def test_advance_clock_uses_decision_time_when_replaying() -> None:
    decision = pd.Timestamp("2023-06-01 12:00:00", tz="UTC")
    as_of = decision
    clock = _advance_clock(decision, as_of)
    assert clock == datetime(2023, 6, 1, 12, 0, tzinfo=timezone.utc)


def test_setup_ttl_respects_replay_clock_not_wall_clock() -> None:
    trend_ts = "2023-01-01T00:00:00+00:00"
    sim_now = datetime(2023, 1, 3, 0, 0, tzinfo=timezone.utc)
    setup = TcpSetup(
        setup_id="BTC-TCP-LONG-1",
        symbol="BTCUSD",
        direction="LONG",
        state=TcpState.TREND_IDENTIFIED.value,
        trend_bar_timestamp=trend_ts,
    )
    assert setup_expired(setup, now=sim_now, ttl_hours=24.0)
    assert not setup_expired(
        setup,
        now=sim_now - timedelta(hours=25),
        ttl_hours=48.0,
    )


def test_breakout_strength_param_changes_qualification() -> None:
    bar = pd.Series(
        {
            "time": pd.Timestamp("2024-01-01", tz="UTC"),
            "open": 105.0,
            "high": 106.0,
            "low": 104.5,
            "close": 105.08,
            "volume": 10.0,
        }
    )
    strict = TcpParams(breakout_buffer_atr=0.0, breakout_min_strength_atr=0.5)
    loose = TcpParams(breakout_buffer_atr=0.0, breakout_min_strength_atr=0.02)
    strict_result = evaluate_breakout(
        bar,
        direction="LONG",
        consolidation_high=105.0,
        consolidation_low=100.0,
        atr_5m=1.0,
        params=strict,
        volume_baseline=10.0,
    )
    loose_result = evaluate_breakout(
        bar,
        direction="LONG",
        consolidation_high=105.0,
        consolidation_low=100.0,
        atr_5m=1.0,
        params=loose,
        volume_baseline=10.0,
    )
    assert not strict_result.qualified
    assert loose_result.qualified