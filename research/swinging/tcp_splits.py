"""Chronological train / validation / OOS windows by 5m bar index."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class ChronologicalSplits:
    """Non-overlapping UTC windows derived from bar indices."""

    label: str
    start: pd.Timestamp
    end: pd.Timestamp
    bar_start_idx: int
    bar_end_idx: int


def splits_from_five_frame(
    five: pd.DataFrame,
    *,
    train_frac: float = 0.6,
    val_frac: float = 0.2,
) -> dict[str, ChronologicalSplits]:
    """Partition ``five`` into train, val, and sealed OOS (remainder)."""
    if five.empty:
        raise ValueError("empty 5m frame")
    times = pd.to_datetime(five["time"], utc=True)
    n = len(times)
    if n < 100:
        raise ValueError("insufficient bars for chronological splits")
    i_train_end = int(n * train_frac)
    i_val_end = int(n * (train_frac + val_frac))
    i_train_end = max(50, min(i_train_end, n - 2))
    i_val_end = max(i_train_end + 1, min(i_val_end, n - 1))

    def _slice(label: str, start_i: int, end_i: int) -> ChronologicalSplits:
        return ChronologicalSplits(
            label=label,
            start=times.iloc[start_i],
            end=times.iloc[end_i],
            bar_start_idx=start_i,
            bar_end_idx=end_i,
        )

    return {
        "train": _slice("train", 0, i_train_end - 1),
        "validation": _slice("validation", i_train_end, i_val_end - 1),
        "oos": _slice("oos", i_val_end, n - 1),
    }


def split_window_iso(split: ChronologicalSplits) -> dict[str, str]:
    bar_count = split.bar_end_idx - split.bar_start_idx + 1
    return {
        "label": split.label,
        "start": split.start.isoformat(),
        "end": split.end.isoformat(),
        "bar_start_idx": str(split.bar_start_idx),
        "bar_end_idx": str(split.bar_end_idx),
        "bars_5m": str(bar_count),
    }


def assert_splits_cover_frame(
    five: pd.DataFrame,
    splits: dict[str, ChronologicalSplits],
) -> int:
    """Ensure train/val/oos partitions are chronological and span all bars."""
    n = len(five)
    if n == 0:
        raise ValueError("empty 5m frame for split validation")
    names = ("train", "validation", "oos")
    total = 0
    prev_end = -1
    for name in names:
        if name not in splits:
            raise ValueError(f"missing split {name!r}")
        spec = splits[name]
        if spec.bar_start_idx <= prev_end:
            raise ValueError(f"overlapping split at {name}")
        span = spec.bar_end_idx - spec.bar_start_idx + 1
        if span <= 0:
            raise ValueError(f"empty split {name}")
        total += span
        prev_end = spec.bar_end_idx
    if total != n:
        raise ValueError(
            f"split bars ({total}) must equal full 5m frame ({n}); "
            "check parquet row count vs stale manifest fingerprint"
        )
    if prev_end != n - 1:
        raise ValueError(f"last split ends at {prev_end}, expected {n - 1}")
    return total