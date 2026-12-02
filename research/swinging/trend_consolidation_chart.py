"""Chart support and resistance for the TC-BR decision payload."""

from __future__ import annotations

from typing import Any, Mapping

import pandas as pd

from research.swinging.mtf_score import chart_structure_levels
from research.swinging.trend_consolidation_backtest import ReplayResult, _closed_row, _prepare
from research.swinging.trend_detector import TrendReading, invalidation_boundary


def _consolidation_band(
    *,
    direction: str,
    consolidation_low: float,
    consolidation_high: float,
    anchor: float,
) -> dict[str, float | str]:
    """Return a single 15m zone band hugging support or resistance."""
    return {
        "timeframe": "15m",
        "price": anchor,
        "low": float(consolidation_low),
        "high": float(consolidation_high),
    }


def chart_levels_for_replay(
    frames: Mapping[str, pd.DataFrame],
    result: ReplayResult,
    trend: TrendReading | None,
    *,
    consolidation_low: float | None = None,
    consolidation_high: float | None = None,
    direction: str | None = None,
) -> dict[str, list[dict[str, float | str]]]:
    """Build support and resistance overlays for the trading chart.

    Structural levels come from the last closed 1h and 4h bars. When a
    consolidation range is active, its band is drawn on the side that matches
    the setup direction at the structural anchor.

    Args:
        frames: Raw OHLCV keyed by resolution.
        result: Replay output with ``last_decision_time``.
        trend: Trend reading on the decision bar.
        consolidation_low: Frozen consolidation floor when present.
        consolidation_high: Frozen consolidation ceiling when present.
        direction: ``long`` or ``short``.

    Returns:
        Lists suitable for ``trading_decision`` support and resistance zones.
    """
    if result.last_decision_time is None:
        return {
            "support_zones": [],
            "resistance_zones": [],
            "structural_invalidation": None,
        }
    prepared = _prepare(frames)
    decision_time = result.last_decision_time
    rows: dict[str, Mapping[str, Any]] = {}
    h1 = _closed_row(prepared["1h"], "1h", decision_time)
    h4 = _closed_row(prepared["4h"], "4h", decision_time)
    if h1:
        rows["1h"] = h1
    if h4:
        rows["4h"] = h4
    levels = chart_structure_levels(rows)
    support = list(levels["support_zones"])
    resistance = list(levels["resistance_zones"])
    if (
        consolidation_low is not None
        and consolidation_high is not None
        and consolidation_high > consolidation_low
        and direction in ("long", "short")
        and trend is not None
    ):
        if direction == "long" and trend.support is not None and trend.support > 0.0:
            support.append(
                _consolidation_band(
                    direction=direction,
                    consolidation_low=consolidation_low,
                    consolidation_high=consolidation_high,
                    anchor=float(trend.support),
                )
            )
        elif direction == "short" and trend.resistance is not None and trend.resistance > 0.0:
            resistance.append(
                _consolidation_band(
                    direction=direction,
                    consolidation_low=consolidation_low,
                    consolidation_high=consolidation_high,
                    anchor=float(trend.resistance),
                )
            )
    boundary = None if trend is None else invalidation_boundary(trend)
    return {
        "support_zones": support,
        "resistance_zones": resistance,
        "structural_invalidation": boundary,
    }


def attach_chart_levels(
    decision: dict[str, Any],
    frames: Mapping[str, pd.DataFrame],
    result: ReplayResult,
    trend: TrendReading | None,
    *,
    direction: str | None = None,
) -> dict[str, Any]:
    """Merge structural and consolidation zones into a TC-BR decision dict."""
    cons_low = decision.get("consolidation_low")
    cons_high = decision.get("consolidation_high")
    try:
        low = float(cons_low) if cons_low is not None else None
        high = float(cons_high) if cons_high is not None else None
    except (TypeError, ValueError):
        low, high = None, None
    levels = chart_levels_for_replay(
        frames,
        result,
        trend,
        consolidation_low=low,
        consolidation_high=high,
        direction=direction,
    )
    decision["support_zones"] = levels["support_zones"]
    decision["resistance_zones"] = levels["resistance_zones"]
    decision["structural_invalidation"] = levels.get("structural_invalidation")
    return decision