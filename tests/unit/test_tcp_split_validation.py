"""Split coverage validation for chronological TCP baselines."""

from __future__ import annotations

import pandas as pd
import pytest

from research.swinging.tcp_splits import assert_splits_cover_frame, splits_from_five_frame


def _times(n: int) -> pd.DataFrame:
    start = pd.Timestamp("2026-01-01", tz="UTC")
    return pd.DataFrame(
        {
            "time": pd.date_range(start, periods=n, freq="5min", tz="UTC"),
            "open": 1.0,
            "high": 1.0,
            "low": 1.0,
            "close": 1.0,
            "volume": 1.0,
        }
    )


def test_assert_splits_cover_full_frame() -> None:
    five = _times(1000)
    splits = splits_from_five_frame(five, train_frac=0.6, val_frac=0.2)
    total = assert_splits_cover_frame(five, splits)
    assert total == 1000


def test_assert_splits_rejects_gap() -> None:
    five = _times(500)
    splits = splits_from_five_frame(five)
    bad = dict(splits)
    oos = bad["oos"]
    bad["oos"] = oos.__class__(
        label=oos.label,
        start=oos.start,
        end=oos.end,
        bar_start_idx=oos.bar_start_idx + 10,
        bar_end_idx=oos.bar_end_idx,
    )
    with pytest.raises(ValueError, match="must equal"):
        assert_splits_cover_frame(five, bad)