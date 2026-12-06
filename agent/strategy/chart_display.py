"""Support, resistance, and pattern markers for the market chart.

These overlays are display-only. They do not change the forecast or the score.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

import pandas as pd

from feature_store.market_structure import add_market_structure_features
from agent.strategy.mtf_score import (
    _closed_row,
    chart_structure_levels,
    collect_active_patterns,
)
from agent.strategy.quality import normalize_ohlcv

_DISPLAY_RESOLUTIONS = ("5m", "15m", "1h", "4h")
_MAX_BARS = 320


def _analysis_frame(raw: pd.DataFrame) -> pd.DataFrame:
    """Return structure columns for the newest bars of one OHLCV frame."""
    work = normalize_ohlcv(raw)
    if work.empty:
        return work
    if len(work) > _MAX_BARS:
        work = work.tail(_MAX_BARS).reset_index(drop=True)
    return add_market_structure_features(work.copy()).reset_index(drop=True)


def build_chart_overlays(
    frames: Mapping[str, pd.DataFrame],
    *,
    decision_time: pd.Timestamp | datetime | None = None,
) -> dict[str, Any]:
    """Build support, resistance, and pattern markers from closed candles.

    Args:
        frames: OHLCV keyed by ``5m``, ``15m``, ``1h``, and ``4h``. Missing
            resolutions are skipped. ``time`` or ``timestamp`` is accepted.
        decision_time: Close cutoff. A still-forming bar is not used. Defaults
            to the current UTC time.

    Returns:
        ``support_zones``, ``resistance_zones``, and ``active_patterns``.
        Zones come from the last closed 1h and 4h bars. Patterns are rising
        edges on every supplied resolution.
    """
    when = pd.Timestamp(decision_time or datetime.now(timezone.utc))
    if when.tzinfo is None:
        when = when.tz_localize("UTC")
    else:
        when = when.tz_convert("UTC")

    analysis: dict[str, pd.DataFrame] = {}
    rows: dict[str, pd.Series] = {}
    for name in _DISPLAY_RESOLUTIONS:
        raw = frames.get(name)
        if not isinstance(raw, pd.DataFrame) or raw.empty:
            continue
        try:
            prepared = _analysis_frame(raw)
        except (TypeError, ValueError, KeyError):
            continue
        if prepared.empty:
            continue
        analysis[name] = prepared
        closed = _closed_row(prepared, name, when)
        if closed is not None:
            rows[name] = closed

    if not analysis:
        return {
            "support_zones": [],
            "resistance_zones": [],
            "active_patterns": [],
        }
    levels = chart_structure_levels(rows)
    patterns = collect_active_patterns(analysis, decision_time=when)
    return {
        "support_zones": levels["support_zones"],
        "resistance_zones": levels["resistance_zones"],
        "active_patterns": patterns,
    }
