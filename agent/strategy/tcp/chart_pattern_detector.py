"""Structured chart-pattern detection on closed OHLCV windows (15m primary)."""

from __future__ import annotations

from typing import Mapping

import pandas as pd

from agent.strategy.tcp.contract import PatternHit, TcpDirection
from agent.strategy.tcp.helpers import row_atr
from agent.strategy.tcp.pattern_geometry import geometry_for_pattern
from feature_store.pattern_features.chart_patterns import ChartPatternEngine

_CHART_COLUMN_MAP: dict[str, tuple[str, str, float]] = {
    "chp_bull_flag": ("chp_bull_flag", TcpDirection.LONG.value, "chp_bull_flag_strength"),
    "chp_bear_flag": ("chp_bear_flag", TcpDirection.SHORT.value, "chp_bear_flag_strength"),
    "chp_asc_triangle": ("chp_asc_triangle", TcpDirection.LONG.value, ""),
    "chp_desc_triangle": ("chp_desc_triangle", TcpDirection.SHORT.value, ""),
    "chp_sym_triangle": ("chp_sym_triangle", "NEUTRAL", ""),
    "chp_double_bottom": ("chp_double_bottom", TcpDirection.LONG.value, "chp_double_bottom_dist"),
    "chp_double_top": ("chp_double_top", TcpDirection.SHORT.value, "chp_double_top_dist"),
    "chp_ihs_detected": ("chp_ihs_detected", TcpDirection.LONG.value, ""),
    "chp_hs_detected": ("chp_hs_detected", TcpDirection.SHORT.value, ""),
}

_PRIORITY = (
    "chp_bull_flag",
    "chp_bear_flag",
    "chp_asc_triangle",
    "chp_desc_triangle",
    "chp_double_bottom",
    "chp_double_top",
    "chp_sym_triangle",
    "chp_ihs_detected",
    "chp_hs_detected",
)


def _ts_iso(frame: pd.DataFrame, index: int) -> str | None:
    if index < 0 or index >= len(frame):
        return None
    t = frame.iloc[index].get("time")
    if t is None:
        return None
    return pd.Timestamp(t).isoformat()


def _window_bounds(frame: pd.DataFrame, start: int, end: int) -> tuple[float, float]:
    segment = frame.iloc[start : end + 1]
    return float(segment["high"].max()), float(segment["low"].min())


def detect_chart_pattern_candidates(
    frame: pd.DataFrame,
    closed_row: Mapping[str, object] | pd.Series,
    *,
    timeframe: str = "15m",
    lookback_bars: int = 40,
) -> list[PatternHit]:
    """All geometrically valid chart patterns on the last closed bar."""
    if frame.empty or closed_row is None:
        return []
    position = int(getattr(closed_row, "name", len(frame) - 1))
    if position < 5:
        return []
    start = max(0, position - lookback_bars + 1)
    window = frame.iloc[start : position + 1].reset_index(drop=True)
    if len(window) < 10:
        return []
    engine = ChartPatternEngine()
    features = engine.compute_all(window)
    last_idx = len(features) - 1
    last_feat = features.iloc[last_idx]
    last_bar = window.iloc[last_idx]
    _ = row_atr(last_bar) or row_atr(closed_row) or 1.0
    end_ts = _ts_iso(window, last_idx)
    start_ts = _ts_iso(window, 0)
    candidates: list[PatternHit] = []
    for key in _PRIORITY:
        col, direction, strength_col = _CHART_COLUMN_MAP[key]
        if float(last_feat.get(col) or 0.0) <= 0.0:
            continue
        strength: float | None = None
        if strength_col and strength_col in last_feat.index:
            try:
                strength = float(last_feat[strength_col])
            except (TypeError, ValueError):
                strength = None
        geom = geometry_for_pattern(
            window,
            last_idx,
            key,
            direction=direction,
            strength=strength,
        )
        if geom.quality <= 0.0 or geom.boundary_high <= geom.boundary_low:
            continue
        meta = dict(geom.metadata)
        meta["bar_index"] = position
        meta["breakout_level"] = geom.breakout_level
        candidates.append(
            PatternHit(
                name=key,
                direction=direction,
                timeframe=timeframe,
                start_time=start_ts,
                end_time=end_ts,
                boundary_high=geom.boundary_high,
                boundary_low=geom.boundary_low,
                neckline=geom.neckline,
                quality=geom.quality,
                invalidation_price=geom.invalidation_price,
                breakout_status="pending",
                metadata=meta,
            )
        )
    return candidates


def select_primary_pattern(
    candidates: list[PatternHit],
    *,
    setup_direction: str | None = None,
) -> PatternHit | None:
    """Choose primary by confluence with setup direction and quality."""
    if not candidates:
        return None
    want = setup_direction
    scored: list[tuple[float, PatternHit]] = []
    for hit in candidates:
        if hit.direction == "NEUTRAL":
            continue
        score = hit.quality
        if want and hit.direction == want:
            score += 0.35
        scored.append((score, hit))
    if not scored:
        neutral = [h for h in candidates if h.name == "chp_sym_triangle"]
        return neutral[0] if neutral else None
    scored.sort(key=lambda row: row[0], reverse=True)
    return scored[0][1]


def detect_primary_chart_pattern(
    frame: pd.DataFrame,
    closed_row: Mapping[str, object] | pd.Series,
    *,
    timeframe: str = "15m",
    lookback_bars: int = 40,
    setup_direction: str | None = None,
) -> PatternHit | None:
    """Primary pattern from all valid candidates (no fixed priority break)."""
    candidates = detect_chart_pattern_candidates(
        frame, closed_row, timeframe=timeframe, lookback_bars=lookback_bars
    )
    return select_primary_pattern(candidates, setup_direction=setup_direction)