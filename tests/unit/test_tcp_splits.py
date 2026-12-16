"""Chronological split helpers."""

import pandas as pd

from research.swinging.tcp_splits import splits_from_five_frame


def test_splits_cover_frame_without_overlap() -> None:
    times = pd.date_range("2024-01-01", periods=1000, freq="5min", tz="UTC")
    five = pd.DataFrame({"time": times, "close": 1.0})
    splits = splits_from_five_frame(five, train_frac=0.6, val_frac=0.2)
    assert splits["train"].bar_end_idx < splits["validation"].bar_start_idx
    assert splits["validation"].bar_end_idx < splits["oos"].bar_start_idx
    assert splits["oos"].bar_end_idx == len(five) - 1