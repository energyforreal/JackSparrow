"""Shared closed-bar helpers for TCP detectors."""

from __future__ import annotations

from typing import Any, Mapping

import pandas as pd

from agent.strategy.contract import BAR_MINUTES


def closed_rows_through(
    frame: pd.DataFrame,
    resolution: str,
    decision_time: pd.Timestamp,
) -> pd.DataFrame:
    """Return analysis rows whose bar close is at or before decision_time."""
    if frame.empty or "time" not in frame.columns:
        return frame.iloc[0:0]
    opens = pd.to_datetime(frame["time"], utc=True)
    closes = opens + pd.Timedelta(minutes=BAR_MINUTES[resolution])
    decision = pd.Timestamp(decision_time)
    if decision.tzinfo is None:
        decision = decision.tz_localize("UTC")
    else:
        decision = decision.tz_convert("UTC")
    mask = closes <= decision
    return frame.loc[mask]


def row_atr(row: Mapping[str, Any]) -> float:
    for key in ("atr_14", "atr"):
        try:
            value = float(row.get(key))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        if value > 0.0 and value == value:
            return value
    close = float(row.get("close") or 0.0)
    return max(abs(close) * 0.01, 1e-9)


def stamp(value: object) -> str | None:
    if value is None:
        return None
    iso = getattr(value, "isoformat", None)
    if callable(iso):
        return str(iso())
    return str(value)


def bar_close_time(open_time: pd.Timestamp, resolution: str) -> pd.Timestamp:
    opened = pd.Timestamp(open_time)
    if opened.tzinfo is None:
        opened = opened.tz_localize("UTC")
    return opened + pd.Timedelta(minutes=BAR_MINUTES[resolution])