"""Breakout retest evaluation."""

import pandas as pd

from agent.strategy.tcp.contract import TcpDirection, TcpParams
from agent.strategy.tcp.tcp_entry import evaluate_retest


def test_retest_long_touches_boundary_and_closes_above() -> None:
    bar = pd.Series(
        {
            "time": pd.Timestamp("2024-01-01", tz="UTC"),
            "open": 101.0,
            "high": 101.5,
            "low": 100.0,
            "close": 101.2,
        }
    )
    result = evaluate_retest(
        bar,
        direction=TcpDirection.LONG.value,
        breakout_boundary=100.5,
        atr_5m=1.0,
        params=TcpParams(),
    )
    assert result.qualified is True