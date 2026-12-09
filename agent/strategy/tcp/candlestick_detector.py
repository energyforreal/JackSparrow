"""5m candlestick confirmation for TCP entries."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import pandas as pd

from agent.strategy.tcp.contract import TcpDirection
from feature_store.pattern_features.candlestick_patterns import CandlestickPatternEngine

_BULL_CONFIRM = (
    "cdl_bull_engulfing",
    "cdl_hammer",
    "cdl_morning_star",
    "cdl_three_white_soldiers",
    "cdl_piercing",
    "cdl_inv_hammer",
    "cdl_dragonfly_doji",
)
_BEAR_CONFIRM = (
    "cdl_bear_engulfing",
    "cdl_shooting_star",
    "cdl_evening_star",
    "cdl_three_black_crows",
    "cdl_dark_cloud",
    "cdl_hanging_man",
    "cdl_gravestone_doji",
)


@dataclass(frozen=True)
class CandleConfirmResult:
    """Outcome of candlestick confirmation on one closed 5m bar."""

    qualified: bool
    pattern_name: str | None
    bar_timestamp: str | None
    reason: str | None = None


def _bar_ts(bar: Mapping[str, object]) -> str | None:
    t = bar.get("time")
    if t is None:
        return None
    return pd.Timestamp(t).isoformat()


def detect_candle_confirmation(
    frame: pd.DataFrame,
    bar: Mapping[str, object] | pd.Series,
    *,
    direction: str,
) -> CandleConfirmResult:
    """Return aligned bullish/bearish confirmation on the closed bar."""
    ts = _bar_ts(bar)
    if frame.empty or bar is None:
        return CandleConfirmResult(False, None, ts, reason="no_bar")
    position = int(getattr(bar, "name", len(frame) - 1))
    if position < 1:
        return CandleConfirmResult(False, None, ts, reason="warmup")
    window = frame.iloc[max(0, position - 4) : position + 1].reset_index(drop=True)
    features = CandlestickPatternEngine().compute_all(window)
    last = features.iloc[-1]
    names = _BULL_CONFIRM if direction == TcpDirection.LONG.value else _BEAR_CONFIRM
    for name in names:
        if float(last.get(name) or 0.0) > 0.0:
            return CandleConfirmResult(True, name, ts)
    return CandleConfirmResult(False, None, ts, reason="no_confirming_candle")