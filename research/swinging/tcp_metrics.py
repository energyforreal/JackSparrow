"""Performance metrics for TCP backtests."""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence


def expectancy_r(trades: Sequence[Mapping[str, Any]]) -> float:
    """Net expectancy per trade in R multiples."""
    if not trades:
        return 0.0
    rs = [float(t.get("r_multiple") or 0.0) for t in trades]
    return sum(rs) / len(rs)


def max_drawdown_r(trades: Sequence[Mapping[str, Any]]) -> float:
    """Peak-to-trough drawdown on cumulative R (trade-ordered)."""
    if not trades:
        return 0.0
    ordered = sorted(
        trades,
        key=lambda t: str(t.get("entry_time") or t.get("setup_id") or ""),
    )
    equity = 0.0
    peak = 0.0
    max_dd = 0.0
    for trade in ordered:
        equity += float(trade.get("r_multiple") or 0.0)
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
    return max_dd


def _side_stats(trades: Sequence[Mapping[str, Any]], direction: str) -> dict[str, Any]:
    subset = [
        t
        for t in trades
        if str(t.get("direction") or "").upper() == direction.upper()
    ]
    summary = summarize_trades(subset)
    summary["direction"] = direction.upper()
    return summary


def expectancy_ci(
    trades: Sequence[Mapping[str, Any]],
    *,
    z: float = 1.96,
) -> dict[str, float] | None:
    """Normal-approx 95% CI for per-trade R (informational only on small n)."""
    rs = [float(t.get("r_multiple") or 0.0) for t in trades]
    n = len(rs)
    if n < 2:
        return None
    mean = sum(rs) / n
    variance = sum((r - mean) ** 2 for r in rs) / (n - 1)
    se = math.sqrt(variance / n)
    return {"low": mean - z * se, "high": mean + z * se, "stderr_r": se}


def summarize_trades(trades: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Aggregate trade statistics."""
    n = len(trades)
    if n == 0:
        return {
            "trades": 0,
            "win_rate": 0.0,
            "expectancy_r": 0.0,
            "profit_factor": 0.0,
            "max_drawdown_r": 0.0,
            "total_r": 0.0,
        }
    wins = [t for t in trades if float(t.get("r_multiple") or 0.0) > 0.0]
    losses = [t for t in trades if float(t.get("r_multiple") or 0.0) < 0.0]
    gross_win = sum(float(t.get("r_multiple") or 0.0) for t in wins)
    gross_loss = abs(sum(float(t.get("r_multiple") or 0.0) for t in losses))
    pf = gross_win / gross_loss if gross_loss > 0.0 else float("inf")
    total_r = sum(float(t.get("r_multiple") or 0.0) for t in trades)
    ci = expectancy_ci(trades)
    payload = {
        "trades": n,
        "win_rate": len(wins) / n,
        "expectancy_r": expectancy_r(trades),
        "profit_factor": pf,
        "max_drawdown_r": max_drawdown_r(trades),
        "total_r": total_r,
    }
    if ci is not None:
        payload["expectancy_r_ci95"] = ci
    return payload


def summarize_trades_with_sides(
    trades: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Summary plus long/short breakdown."""
    base = summarize_trades(trades)
    base["long"] = _side_stats(trades, "LONG")
    base["short"] = _side_stats(trades, "SHORT")
    return base


def optimization_score(
    summary: Mapping[str, Any],
    *,
    min_trades: int = 30,
    dd_penalty: float = 0.25,
) -> float:
    """Primary objective: expectancy minus drawdown penalty and trade-count gate."""
    trades = int(summary.get("trades") or 0)
    expectancy = float(summary.get("expectancy_r") or 0.0)
    dd = float(summary.get("max_drawdown_r") or 0.0)
    score = expectancy - dd_penalty * dd
    if trades < min_trades:
        shortfall = min_trades - trades
        score -= 0.05 * shortfall
    return score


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
        "entries_blocked_open_position",
        "trades_executed",
        "missed_continuations",
    )
    return {key: int(counts.get(key, 0)) for key in keys}