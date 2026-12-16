"""Stage review safeguards."""

from research.swinging.tcp_stage_review import (
    assess_frequency_safeguards,
    assess_overfit,
)


def test_more_trades_lower_expectancy_flags_reject() -> None:
    flags = assess_frequency_safeguards(
        {"trades": 10, "expectancy_r": 0.2, "max_drawdown_r": 2.0},
        {"trades": 15, "expectancy_r": 0.1, "max_drawdown_r": 2.0},
        label="validation",
    )
    assert any(f["flag"] == "more_trades_lower_expectancy" for f in flags)


def test_train_up_val_down_flags_overfit() -> None:
    flags = assess_overfit(
        {"trades": 10, "expectancy_r": 0.1},
        {"trades": 10, "expectancy_r": 0.25},
        {"trades": 5, "expectancy_r": 0.1},
        {"trades": 5, "expectancy_r": 0.05},
    )
    assert any(f["flag"] == "train_up_validation_down" for f in flags)