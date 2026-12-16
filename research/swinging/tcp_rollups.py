"""Grouped performance views for enriched TCP trades."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Mapping, Sequence

from research.swinging.tcp_metrics import summarize_trades


def _month_key(entry_time: str | None) -> str:
    if not entry_time:
        return "unknown"
    return str(entry_time)[:7]


def trades_by_month(trades: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    buckets: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for trade in trades:
        buckets[_month_key(str(trade.get("entry_time") or ""))].append(trade)
    return {month: summarize_trades(items) for month, items in sorted(buckets.items())}


def trades_by_group(
    trades: Sequence[Mapping[str, Any]],
    key: str,
) -> dict[str, Any]:
    buckets: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for trade in trades:
        label = str(trade.get(key) or "unknown")
        buckets[label].append(trade)
    return {label: summarize_trades(items) for label, items in sorted(buckets.items())}


def build_trade_rollups(trades: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Monthly, pattern, tier, and exit-reason breakdowns."""
    return {
        "by_month": trades_by_month(trades),
        "by_chart_pattern": trades_by_group(trades, "chart_pattern"),
        "by_candle_pattern": trades_by_group(trades, "candle_pattern"),
        "by_consolidation_tier": trades_by_group(trades, "consolidation_tier"),
        "by_exit_reason": trades_by_group(trades, "exit_reason"),
        "by_direction": trades_by_group(trades, "direction"),
    }