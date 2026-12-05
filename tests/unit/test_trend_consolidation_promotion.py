"""Promotion guardrails for viability profiles."""

from __future__ import annotations

from research.swinging.trend_consolidation_promotion import (
    PromotionCriteria,
    pick_promotable_profile,
)
from research.swinging.trend_consolidation_sweep import pick_best_viability


def test_promotion_rejects_low_train_trades() -> None:
    crit = PromotionCriteria(min_train_trades=30)
    ok, failures = crit.evaluate(
        {
            "train_trades": 11,
            "train_expectancy": 0.2,
            "train_profit_factor": 2.0,
            "sealed_trades": 0,
        }
    )
    assert ok is False
    assert any("train_trades" in item for item in failures)


def test_promotion_accepts_strong_train() -> None:
    crit = PromotionCriteria(min_train_trades=30)
    ok, failures = crit.evaluate(
        {
            "train_trades": 35,
            "train_expectancy": 0.05,
            "train_profit_factor": 1.4,
            "sealed_trades": 3,
            "sealed_expectancy": 0.0,
        }
    )
    assert ok is True
    assert failures == []


def test_pick_promotable_profile_ignores_ineligible_leader() -> None:
    rows = [
        {
            "profile": "bad",
            "train_trades": 50,
            "train_expectancy": -0.01,
            "train_profit_factor": 0.9,
            "rank": 1,
        },
        {
            "profile": "good",
            "train_trades": 32,
            "train_expectancy": 0.08,
            "train_profit_factor": 1.3,
            "rank": 2,
        },
    ]
    best = pick_best_viability(rows)
    assert best is not None
    assert best["profile"] == "good"


def test_pick_promotable_returns_none_when_all_fail() -> None:
    rows = [
        {
            "profile": "a",
            "train_trades": 5,
            "train_expectancy": 0.1,
            "train_profit_factor": 2.0,
        },
    ]
    assert pick_promotable_profile(rows) is None