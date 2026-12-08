"""5M breakout rules."""

import pandas as pd

from agent.strategy.tcp.contract import TcpParams
from agent.strategy.tcp.tcp_entry import evaluate_breakout


def test_wick_only_breakout_rejected() -> None:
    params = TcpParams()
    bar = pd.Series(
        {
            "time": pd.Timestamp("2024-01-01", tz="UTC"),
            "open": 100.0,
            "high": 110.0,
            "low": 99.0,
            "close": 100.5,
            "volume": 10.0,
        }
    )
    result = evaluate_breakout(
        bar,
        direction="LONG",
        consolidation_high=105.0,
        consolidation_low=98.0,
        atr_5m=1.0,
        params=params,
        volume_baseline=10.0,
    )
    assert not result.qualified
    assert result.reason == "close_inside_range"


def test_closed_breakout_long() -> None:
    params = TcpParams(breakout_buffer_atr=0.0)
    bar = pd.Series(
        {
            "time": pd.Timestamp("2024-01-01", tz="UTC"),
            "open": 105.0,
            "high": 107.0,
            "low": 104.0,
            "close": 106.5,
            "volume": 10.0,
        }
    )
    result = evaluate_breakout(
        bar,
        direction="LONG",
        consolidation_high=105.0,
        consolidation_low=100.0,
        atr_5m=2.0,
        params=params,
        volume_baseline=10.0,
    )
    assert result.qualified