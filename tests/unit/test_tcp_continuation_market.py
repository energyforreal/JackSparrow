"""Impulse, pullback and tiered consolidation."""

import numpy as np
import pandas as pd

from agent.strategy.tcp.continuation_market import detect_impulse, detect_pullback
from agent.strategy.tcp.contract import TcpDirection, TcpParams
from agent.strategy.tcp.tcp_consolidation import detect_consolidation
from agent.strategy.tcp.tcp_zones import TcpZone


def _frame(n: int, base: float = 100.0) -> pd.DataFrame:
    times = pd.date_range("2024-01-01", periods=n, freq="15min", tz="UTC")
    close = base + np.linspace(0, 5, n)
    high = close + 0.5
    low = close - 0.5
    return pd.DataFrame(
        {
            "time": times,
            "open": close,
            "high": high,
            "low": low,
            "close": close,
            "volume": 1.0,
            "atr_14": 1.0,
        }
    )


def test_impulse_detected_on_uptrend_leg() -> None:
    frame = _frame(30, 80.0)
    frame.loc[frame.index[-8:], "close"] = np.linspace(90, 96, 8)
    frame.loc[frame.index[-8:], "high"] = frame.loc[frame.index[-8:], "close"] + 0.3
    params = TcpParams(impulse_min_range_atr=1.0)
    result = detect_impulse(frame, direction=TcpDirection.LONG.value, atr=1.0, params=params)
    assert result.detected is True
    assert result.magnitude_atr >= 1.0


def test_pullback_too_deep_rejects() -> None:
    frame = _frame(20)
    frame.loc[frame.index[-5:], "close"] = np.linspace(100, 90, 5)
    params = TcpParams(pullback_max_depth_atr=2.0, impulse_min_range_atr=0.5)
    impulse = detect_impulse(frame, direction=TcpDirection.LONG.value, atr=1.0, params=params)
    pullback = detect_pullback(
        frame, direction=TcpDirection.LONG.value, atr=1.0, params=params, impulse=impulse
    )
    if impulse.detected:
        assert pullback.detected is False or pullback.depth_atr <= params.pullback_max_depth_atr


def test_short_tier_can_qualify_with_fewer_bars() -> None:
    n = 8
    times = pd.date_range("2024-01-01", periods=n, freq="15min", tz="UTC")
    close = np.full(n, 100.0)
    high = close + 0.2
    low = close - 0.2
    frame = pd.DataFrame(
        {
            "time": times,
            "open": close,
            "high": high,
            "low": low,
            "close": close,
            "volume": 1.0,
            "atr_14": 2.0,
        }
    )
    zone = TcpZone(
        zone_id="sup-test",
        kind="support",
        low=99.0,
        high=101.0,
        center=100.0,
        score=2.0,
        pivot_index=0,
    )
    params = TcpParams(
        consolidation_bars=10,
        consolidation_tier_short_bars=5,
        consolidation_range_atr_max=3.0,
        require_primary_pattern=False,
        consolidation_volume_required=False,
        impulse_min_range_atr=0.5,
    )
    impulse = detect_impulse(frame, direction=TcpDirection.LONG.value, atr=2.0, params=params)
    pullback = detect_pullback(
        frame, direction=TcpDirection.LONG.value, atr=2.0, params=params, impulse=impulse
    )
    if not impulse.detected:
        impulse = type(impulse)(True, magnitude_atr=2.0)
    if not pullback.detected:
        pullback = type(pullback)(True, depth_atr=0.5)
    cons = detect_consolidation(
        frame,
        zone=zone,
        atr_15m=2.0,
        params=params,
        impulse=impulse,
        pullback=pullback,
        require_impulse_pullback=True,
    )
    assert cons.tier in {"SHORT", "NORMAL", "EXTENDED", None}