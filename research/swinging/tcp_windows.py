"""Calendar windows for TCP research replays."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterator

import pandas as pd

from agent.strategy.contract import RESOLUTIONS


def _to_utc(ts: datetime | pd.Timestamp | str | None) -> pd.Timestamp | None:
    if ts is None:
        return None
    stamp = pd.Timestamp(ts)
    if stamp.tzinfo is None:
        return stamp.tz_localize("UTC")
    return stamp.tz_convert("UTC")


def slice_frames_by_time(
    frames: dict[str, pd.DataFrame],
    *,
    start: datetime | pd.Timestamp | str | None = None,
    end: datetime | pd.Timestamp | str | None = None,
) -> dict[str, pd.DataFrame]:
    """Trim OHLCV frames to ``[start, end]`` on the 5m timeline."""
    start_ts = _to_utc(start)
    end_ts = _to_utc(end)
    five = frames["5m"]
    mask = pd.Series(True, index=five.index)
    if start_ts is not None:
        mask &= five["time"] >= start_ts
    if end_ts is not None:
        mask &= five["time"] <= end_ts
    if not mask.any():
        raise ValueError("No 5m bars in requested window")
    trimmed_five = five.loc[mask].reset_index(drop=True)
    end_bound = trimmed_five["time"].iloc[-1]
    start_bound = trimmed_five["time"].iloc[0]
    out: dict[str, pd.DataFrame] = {}
    for res in RESOLUTIONS:
        frame = frames[res]
        res_mask = (frame["time"] >= start_bound) & (frame["time"] <= end_bound)
        out[res] = frame.loc[res_mask].reset_index(drop=True)
    return out


@dataclass(frozen=True)
class WalkForwardFold:
    """One train/validation calendar split."""

    label: str
    train_start: pd.Timestamp
    train_end: pd.Timestamp
    val_start: pd.Timestamp
    val_end: pd.Timestamp


def iter_monthly_walk_forward(
    five: pd.DataFrame,
    *,
    train_months: int = 6,
    val_months: int = 1,
) -> Iterator[WalkForwardFold]:
    """Yield rolling train/val folds on UTC month boundaries."""
    if five.empty:
        return
    times = pd.to_datetime(five["time"], utc=True)
    first = times.min().normalize()
    start = first.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = times.max()
    cursor = start
    fold_idx = 0
    while True:
        train_end = cursor + pd.DateOffset(months=train_months) - pd.Timedelta(minutes=5)
        val_start = cursor + pd.DateOffset(months=train_months)
        val_end = val_start + pd.DateOffset(months=val_months) - pd.Timedelta(minutes=5)
        if val_end > end:
            break
        if times[times <= train_end].empty or times[(times >= val_start) & (times <= val_end)].empty:
            cursor += pd.DateOffset(months=val_months)
            continue
        fold_idx += 1
        yield WalkForwardFold(
            label=f"fold_{fold_idx:02d}",
            train_start=cursor,
            train_end=train_end,
            val_start=val_start,
            val_end=val_end,
        )
        cursor += pd.DateOffset(months=val_months)


def window_metadata(frames: dict[str, pd.DataFrame]) -> dict[str, str]:
    """ISO range for report artifacts."""
    five = frames["5m"]
    return {
        "start": pd.Timestamp(five["time"].iloc[0]).isoformat(),
        "end": pd.Timestamp(five["time"].iloc[-1]).isoformat(),
        "bars_5m": str(len(five)),
    }