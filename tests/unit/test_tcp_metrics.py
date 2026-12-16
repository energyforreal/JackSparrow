"""TCP backtest metrics."""

from research.swinging.tcp_metrics import (
    expectancy_ci,
    max_drawdown_r,
    optimization_score,
    summarize_trades,
)


def test_max_drawdown_r_on_cumulative_equity() -> None:
    trades = [
        {"r_multiple": 2.0, "entry_time": "2024-01-01T00:00:00+00:00"},
        {"r_multiple": -3.0, "entry_time": "2024-01-02T00:00:00+00:00"},
        {"r_multiple": 1.0, "entry_time": "2024-01-03T00:00:00+00:00"},
    ]
    assert max_drawdown_r(trades) == 3.0


def test_expectancy_ci_requires_multiple_trades() -> None:
    assert expectancy_ci([{"r_multiple": 1.0}]) is None
    ci = expectancy_ci([{"r_multiple": 1.0}, {"r_multiple": -0.5}])
    assert ci is not None and ci["low"] < ci["high"]


def test_optimization_score_penalizes_low_trades_and_drawdown() -> None:
    rich = {"trades": 40, "expectancy_r": 0.3, "max_drawdown_r": 2.0}
    poor = {"trades": 5, "expectancy_r": 0.3, "max_drawdown_r": 2.0}
    assert optimization_score(rich) > optimization_score(poor)
    summary = summarize_trades(
        [
            {"r_multiple": 1.0, "direction": "LONG"},
            {"r_multiple": -0.5, "direction": "SHORT"},
        ]
    )
    assert summary["trades"] == 2
    assert summary["max_drawdown_r"] >= 0.0