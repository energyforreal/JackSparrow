"""Performance metrics for TCP backtests."""

from __future__ import annotations

from typing import Any, Mapping, Sequence


def expectancy_r(trades: Sequence[Mapping[str, Any]]) -> float:
    """Net expectancy per trade in R multiples."""
    if not trades:
        return 0.0
    rs = [float(t.get("r_multiple") or 0.0) for t in trades]
    return sum(rs) / len(rs)


def summarize_trades(trades: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Aggregate trade statistics."""
    n = len(trades)
    if n == 0:
        return {
            "trades": 0,
            "win_rate": 0.0,
            "expectancy_r": 0.0,
            "profit_factor": 0.0,
        }
    wins = [t for t in trades if float(t.get("r_multiple") or 0.0) > 0.0]
    losses = [t for t in trades if float(t.get("r_multiple") or 0.0) < 0.0]
    gross_win = sum(float(t.get("r_multiple") or 0.0) for t in wins)
    gross_loss = abs(sum(float(t.get("r_multiple") or 0.0) for t in losses))
    pf = gross_win / gross_loss if gross_loss > 0.0 else float("inf")
    return {
        "trades": n,
        "win_rate": len(wins) / n,
        "expectancy_r": expectancy_r(trades),
        "profit_factor": pf,
    }


def funnel_counts(counts: Mapping[str, int]) -> dict[str, int]:
    """Return funnel dict with stable key ordering for reports."""
    keys = (
        "trend_opportunities",
        "pullbacks",
        "zone_approaches",
        "zone_selection_rejects",
        "consolidations",
        "consolidation_short_tier",
        "pattern_confirmed",
        "consolidation_entries",
        "breakouts",
        "rejected_breakouts",
        "candle_confirmations",
        "entries_approved",
        "trades_executed",
        "missed_continuations",
    )
    return {key: int(counts.get(key, 0)) for key in keys}