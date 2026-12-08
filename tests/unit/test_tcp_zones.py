"""1h zone pivot confirmation delay."""

import numpy as np
import pandas as pd

from agent.strategy.tcp.contract import TcpParams
from agent.strategy.tcp.tcp_zones import build_zones


def test_pivot_not_available_before_right_bars_close() -> None:
    """A swing low at index 5 with k=2 is omitted when the frame ends at index 6."""
    n = 7
    low = np.array([10.0, 9.0, 8.0, 7.0, 6.0, 5.0, 6.0])
    high = low + 2.0
    times = pd.date_range("2024-01-01", periods=n, freq="1h", tz="UTC")
    frame = pd.DataFrame(
        {
            "time": times,
            "open": low + 0.5,
            "high": high,
            "low": low,
            "close": low + 0.5,
            "volume": 1.0,
            "atr_14": 1.0,
        }
    )
    params = TcpParams(pivot_lookback=2)
    zones = build_zones(frame, params, max_age_bars=50)
    assert not any(z.center == 5.0 for z in zones)