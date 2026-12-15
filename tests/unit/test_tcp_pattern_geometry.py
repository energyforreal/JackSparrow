"""Pattern-specific geometry for TCP chart patterns."""

import numpy as np
import pandas as pd

from agent.strategy.tcp.pattern_geometry import geometry_for_pattern
from agent.strategy.tcp.chart_pattern_detector import detect_primary_chart_pattern


def _synthetic_flag_frame(*, bullish: bool, n: int = 35) -> pd.DataFrame:
    times = pd.date_range("2024-01-01", periods=n, freq="15min", tz="UTC")
    closes = np.linspace(100.0, 100.0, n)
    pole_end = n - 20
    if bullish:
        closes[:pole_end] = np.linspace(90.0, 110.0, pole_end)
        closes[pole_end:] = np.linspace(109.0, 107.0, n - pole_end)
    else:
        closes[:pole_end] = np.linspace(110.0, 90.0, pole_end)
        closes[pole_end:] = np.linspace(91.0, 93.0, n - pole_end)
    highs = closes + 0.8
    lows = closes - 0.8
    return pd.DataFrame(
        {
            "time": times,
            "open": closes,
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": np.full(n, 1000.0),
            "atr_14": np.full(n, 1.0),
        }
    )


def test_flag_geometry_uses_flag_segment_not_full_pole() -> None:
    frame = _synthetic_flag_frame(bullish=True)
    last = len(frame) - 1
    geom = geometry_for_pattern(
        frame,
        last,
        "chp_bull_flag",
        direction="LONG",
        strength=1.0,
    )
    pole_end = last - 20
    flag_high = float(frame.iloc[pole_end:last]["high"].max())
    assert geom.boundary_high == flag_high
    assert geom.metadata.get("fallback") is not True


def test_detect_primary_uses_geometry_metadata() -> None:
    frame = _synthetic_flag_frame(bullish=True)
    frame = frame.copy()
    for col in (
        "chp_bull_flag",
        "chp_bear_flag",
        "chp_asc_triangle",
        "chp_desc_triangle",
        "chp_sym_triangle",
        "chp_double_bottom",
        "chp_double_top",
        "chp_ihs_detected",
        "chp_hs_detected",
    ):
        frame[col] = 0.0
    frame.loc[frame.index[-1], "chp_bull_flag"] = 1.0
    frame.loc[frame.index[-1], "chp_bull_flag_strength"] = 2.0
    row = frame.iloc[-1]
    hit = detect_primary_chart_pattern(frame, row, timeframe="15m", lookback_bars=40)
    assert hit is not None
    assert hit.metadata.get("breakout_level") is not None
    assert hit.metadata.get("geometry_version") is not None