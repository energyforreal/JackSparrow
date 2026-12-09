"""TCP v2 pattern detectors."""

import pandas as pd

from agent.strategy.tcp.candlestick_detector import detect_candle_confirmation
from agent.strategy.tcp.contract import TcpDirection
from agent.strategy.tcp.tcp_detector import pattern_hit_from_row
def test_pattern_hit_from_row_bull_flag() -> None:
    row = {
        "time": pd.Timestamp("2024-01-01", tz="UTC"),
        "close": 100.0,
        "high": 102.0,
        "low": 98.0,
        "chp_bull_flag": 1.0,
    }
    hit = pattern_hit_from_row(row, "15m")
    assert hit is not None
    assert hit.name == "chp_bull_flag"
    assert hit.direction == TcpDirection.LONG.value


def test_bullish_engulfing_on_5m() -> None:
    times = pd.date_range("2024-01-01", periods=3, freq="5min", tz="UTC")
    frame = pd.DataFrame(
        {
            "time": times,
            "open": [100.0, 101.0, 99.0],
            "high": [101.0, 102.0, 103.0],
            "low": [99.0, 100.0, 98.5],
            "close": [100.5, 100.2, 102.5],
            "volume": [1.0, 1.0, 2.0],
        }
    )
    bar = frame.iloc[-1]
    result = detect_candle_confirmation(frame, bar, direction=TcpDirection.LONG.value)
    assert result.qualified is True
    assert result.pattern_name == "cdl_bull_engulfing"