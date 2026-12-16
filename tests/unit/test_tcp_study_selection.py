"""Validation shortlist helpers."""

from research.swinging.tcp_metrics import optimization_score
from research.swinging.tcp_study_selection import rank_on_validation


def test_rank_on_validation_orders_by_score() -> None:
    reports = [
        {
            "trial": 1,
            "params": {},
            "summary": {"trades": 5, "expectancy_r": 0.1, "max_drawdown_r": 2.0},
        },
        {
            "trial": 2,
            "params": {},
            "summary": {"trades": 5, "expectancy_r": 0.3, "max_drawdown_r": 1.0},
        },
    ]
    ranked = rank_on_validation(reports, min_trades=3, dd_penalty=0.25)
    assert ranked[0]["trial"] == 2
    assert ranked[0]["validation_score"] > ranked[1]["validation_score"]