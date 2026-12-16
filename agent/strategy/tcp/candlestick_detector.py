"""5m candlestick confirmation for TCP entries (contextual score)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import pandas as pd

from agent.strategy.tcp.contract import TcpDirection
from agent.strategy.tcp.helpers import row_atr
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
    score: float = 0.0
    reason: str | None = None
    reason_codes: tuple[str, ...] = ()


def _bar_ts(bar: Mapping[str, object]) -> str | None:
    t = bar.get("time")
    if t is None:
        return None
    return pd.Timestamp(t).isoformat()


def _body_range_scores(bar: Mapping[str, object]) -> tuple[float, float]:
    o = float(bar.get("open") or 0.0)
    c = float(bar.get("close") or 0.0)
    h = float(bar.get("high") or c)
    low = float(bar.get("low") or c)
    span = max(h - low, 1e-9)
    body = abs(c - o) / span
    upper_wick = h - max(o, c)
    lower_wick = min(o, c) - low
    rejection = max(upper_wick, lower_wick) / span
    return min(1.0, body), min(1.0, rejection)


def detect_candle_confirmation(
    frame: pd.DataFrame,
    bar: Mapping[str, object] | pd.Series,
    *,
    direction: str,
    dist_to_zone_atr: float | None = None,
    structure_bias: float | None = None,
    volume_ratio: float | None = None,
    min_score: float = 0.55,
    candle_geometry_gate: bool = True,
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
    hit_name: str | None = None
    for name in names:
        if float(last.get(name) or 0.0) > 0.0:
            hit_name = name
            break
    if hit_name is None:
        return CandleConfirmResult(False, None, ts, reason="no_confirming_candle")

    body_score, rejection_score = _body_range_scores(bar)
    pattern_score = 0.35 + 0.35 * body_score + 0.15 * rejection_score
    codes: list[str] = ["pattern_hit"]
    if dist_to_zone_atr is not None:
        if dist_to_zone_atr <= 1.0:
            pattern_score += 0.15
            codes.append("near_zone")
        elif dist_to_zone_atr > 2.5:
            pattern_score -= 0.1
            codes.append("far_from_zone")
    bias = float(structure_bias or 0.0)
    want = 1.0 if direction == TcpDirection.LONG.value else -1.0
    if bias * want > 0.05:
        pattern_score += 0.1
        codes.append("trend_aligned")
    elif bias * want < -0.05:
        pattern_score -= 0.15
        codes.append("trend_against")
    if volume_ratio is not None and volume_ratio >= 1.1:
        pattern_score += 0.05
        codes.append("volume_expand")
    score = max(0.0, min(1.0, pattern_score))
    geometry_ok = body_score >= 0.15 or rejection_score >= 0.25
    at_zone = dist_to_zone_atr is None or dist_to_zone_atr <= 1.25
    trend_ok = bias * want > -0.1
    if candle_geometry_gate:
        qualified = geometry_ok and at_zone and trend_ok and hit_name is not None
        reason = None if qualified else "candle_geometry_failed"
        if qualified and score < float(min_score):
            qualified = True
    else:
        qualified = score >= float(min_score)
        reason = None if qualified else "candle_score_below_min"
    return CandleConfirmResult(
        qualified,
        hit_name,
        ts,
        score=score,
        reason=reason,
        reason_codes=tuple(codes),
    )