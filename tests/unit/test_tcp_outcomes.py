"""Outcome aggregation."""

from research.swinging.tcp_outcomes import aggregate_outcomes


def test_aggregate_outcomes_groups_reasons() -> None:
    rows = [
        {"state": "BREAKOUT_FAILED", "rejection_reason": "price_reentered_range", "direction": "LONG"},
        {"state": "EXPIRED", "rejection_reason": "max_age", "direction": "SHORT"},
    ]
    agg = aggregate_outcomes(rows)
    assert agg["rows"] == 2
    assert agg["by_rejection_reason"]["price_reentered_range"] == 1