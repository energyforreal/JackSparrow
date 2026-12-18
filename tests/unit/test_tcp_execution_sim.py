"""Trade simulator fills, funding, and portfolio constraints."""

import pandas as pd
import pytest

from agent.strategy.tcp.setup_execution_ledger import ExecutedSetupRegistry
from research.swinging.tcp_execution_sim import (
    SimTrade,
    _resolve_intrabar,
    funding_cost_for_holding,
    simulate_trade_from_entry,
)


def test_mid_intrabar_uses_ambiguous_label() -> None:
    hit = _resolve_intrabar(
        direction="LONG",
        open_px=100.0,
        low=95.0,
        high=105.0,
        stop=96.0,
        take=104.0,
        mode="mid",
    )
    assert hit is not None
    reason, _ = hit
    assert reason == "ambiguous_intrabar"


def test_funding_events_only_while_holding() -> None:
    times = pd.date_range("2024-01-01", periods=6, freq="5min", tz="UTC")
    bar_times = pd.Series(times)
    idx = pd.to_datetime(
        ["2024-01-01 00:10:00+00:00", "2024-01-01 00:20:00+00:00"],
        utc=True,
    )
    events = pd.Series([0.001, 0.002], index=idx)
    cost = funding_cost_for_holding(
        bar_times=bar_times,
        entry_bar_idx=0,
        exit_bar_idx=4,
        funding_events=events,
    )
    assert cost == pytest.approx(0.003)


def test_sim_returns_exit_bar_for_portfolio_gate() -> None:
    times = pd.date_range("2024-01-01", periods=10, freq="5min", tz="UTC")
    five = pd.DataFrame(
        {
            "time": times,
            "open": [100.0] * 10,
            "high": [101.0] * 10,
            "low": [99.0] * 10,
            "close": [100.5] * 10,
            "volume": [1.0] * 10,
        }
    )
    reg = ExecutedSetupRegistry()
    first = simulate_trade_from_entry(
        five=five,
        entry_idx=0,
        direction="LONG",
        planned_entry=100.0,
        stop=98.0,
        take=105.0,
        setup_id="a",
        registry=reg,
    )
    assert isinstance(first, SimTrade)
    assert first.exit_bar_idx >= first.entry_bar_idx
    assert first.exit_bar_idx + 1 > 1