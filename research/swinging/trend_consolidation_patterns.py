"""Chart and candlestick pattern helpers for the TC-BR live path."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

import pandas as pd

from research.swinging.mtf_score import (
    _BEAR_CANDLE,
    _BEAR_CHART,
    _BULL_CANDLE,
    _BULL_CHART,
    collect_active_patterns,
)

_CONSOLIDATION_CHART_LONG = (
    "chp_asc_triangle",
    "chp_bull_flag",
    "chp_double_bottom",
    "chp_ihs_detected",
)
_CONSOLIDATION_CHART_SHORT = (
    "chp_desc_triangle",
    "chp_bear_flag",
    "chp_double_top",
    "chp_hs_detected",
)
_BREAKOUT_CANDLE_LONG = ("cdl_bull_engulfing", "cdl_morning_star")
_BREAKOUT_CANDLE_SHORT = ("cdl_bear_engulfing", "cdl_evening_star")
_RETEST_CANDLE_LONG = ("cdl_hammer", "cdl_inv_hammer", "cdl_bull_engulfing")
_RETEST_CANDLE_SHORT = ("cdl_shooting_star", "cdl_hanging_man", "cdl_bear_engulfing")


def _flag(row: Mapping[str, Any], names: Sequence[str]) -> bool:
    for name in names:
        try:
            if float(row.get(name) or 0.0) > 0.0:
                return True
        except (TypeError, ValueError):
            continue
    return False


def _hits(row: Mapping[str, Any], names: Sequence[str]) -> tuple[str, ...]:
    return tuple(name for name in names if _flag(row, (name,)))


def consolidation_pattern_hits(row: Mapping[str, Any], direction: str) -> tuple[str, ...]:
    """Return 15m chart-pattern names that support a range at structure."""
    if direction == "long":
        return _hits(row, _CONSOLIDATION_CHART_LONG)
    return _hits(row, _CONSOLIDATION_CHART_SHORT)


def breakout_pattern_hits(candle: Mapping[str, Any], direction: str) -> tuple[str, ...]:
    """Candlestick names that can confirm a 15m breakout bar."""
    if direction == "long":
        return _hits(candle, _BREAKOUT_CANDLE_LONG)
    return _hits(candle, _BREAKOUT_CANDLE_SHORT)


def retest_pattern_hits(candle: Mapping[str, Any], direction: str) -> tuple[str, ...]:
    """Candlestick names that can confirm a 5m retest rejection."""
    if direction == "long":
        return _hits(candle, _RETEST_CANDLE_LONG)
    return _hits(candle, _RETEST_CANDLE_SHORT)


def pattern_labels_for_live(
    analysis: Mapping[str, pd.DataFrame],
    decision_time: pd.Timestamp | None,
) -> list[dict[str, Any]]:
    """Export recent pattern hits for the trading chart."""
    if decision_time is None:
        return []
    return collect_active_patterns(analysis, decision_time=decision_time)