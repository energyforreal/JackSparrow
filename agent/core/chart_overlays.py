"""Attach market-chart overlays to a live decision context.

The forecast path does not score structure. The chart still needs the same
support, resistance, and pattern markers the algorithmic path publishes.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Mapping

import pandas as pd
import structlog

from agent.strategy.chart_display import build_chart_overlays

logger = structlog.get_logger()

_OVERLAY_TTL_SECONDS = 60.0
_overlay_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_FRAME_PLAN = (
    ("5m", 300, 400),
    ("15m", 900, 300),
    ("1h", 3600, 250),
    ("4h", 14_400, 220),
)


def _usable(frame: Any) -> bool:
    return isinstance(frame, pd.DataFrame) and not frame.empty


async def _load_4h_frame(symbol: str) -> pd.DataFrame:
    """Return cached 4h candles, fetching the public series when needed."""
    from agent.core.market_frames import (
        _fetch_ohlcv_df,
        get_cached_ohlcv_frame,
        get_public_candle_client,
    )

    cached = get_cached_ohlcv_frame(symbol, "4h")
    if _usable(cached):
        return cached
    client = get_public_candle_client()
    return await _fetch_ohlcv_df(client, symbol, "4h", 14_400, 220)


async def attach_chart_overlays(
    market_context: dict[str, Any],
    frames: Mapping[str, pd.DataFrame],
    *,
    symbol: str,
    decision_time: datetime,
) -> None:
    """Write chart zones and pattern markers onto ``market_context``.

    A failure leaves the context unchanged so the forecast decision still
    publishes. 4h candles are loaded when the caller did not supply them.

    Args:
        market_context: Decision context copied onto the trading decision.
        frames: Closed OHLCV already loaded for the forecast, keyed by
            resolution.
        symbol: Instrument used for the 4h candle fetch.
        decision_time: Cutoff so a still-forming bar is excluded.
    """
    try:
        prepared = {name: frame for name, frame in frames.items() if _usable(frame)}
        if not _usable(prepared.get("4h")):
            prepared["4h"] = await _load_4h_frame(symbol)
        overlays = build_chart_overlays(prepared, decision_time=decision_time)
    except Exception as exc:
        logger.warning(
            "chart_overlays_failed",
            symbol=symbol,
            error=str(exc),
            exc_info=True,
        )
        return
    market_context["support_zones"] = overlays["support_zones"]
    market_context["resistance_zones"] = overlays["resistance_zones"]
    market_context["active_patterns"] = overlays["active_patterns"]
    logger.info(
        "chart_overlays_attached",
        symbol=symbol,
        support=len(overlays["support_zones"]),
        resistance=len(overlays["resistance_zones"]),
        patterns=len(overlays["active_patterns"]),
    )


async def chart_overlays_for_symbol(symbol: str) -> dict[str, Any]:
    """Return cached support, resistance, and pattern markers for ``symbol``.

    Loads 5m, 15m, 1h, and 4h candles from the public candle cache. The result
    is reused for one minute so chart timeframe changes do not recompute it.

    Args:
        symbol: Instrument, normally ``BTCUSD``.

    Returns:
        Zone and pattern lists. Empty lists when candles cannot be loaded.
    """
    now = time.monotonic()
    cached = _overlay_cache.get(symbol)
    if cached is not None and now - cached[0] < _OVERLAY_TTL_SECONDS:
        return cached[1]
    from agent.core.market_frames import _fetch_ohlcv_df, get_public_candle_client

    client = get_public_candle_client()
    frames: dict[str, pd.DataFrame] = {}
    for resolution, bar_seconds, count in _FRAME_PLAN:
        frames[resolution] = await _fetch_ohlcv_df(
            client,
            symbol,
            resolution,
            bar_seconds,
            count,
        )
    overlays = build_chart_overlays(frames, decision_time=datetime.now(timezone.utc))
    _overlay_cache[symbol] = (now, overlays)
    logger.info(
        "chart_overlays_computed",
        symbol=symbol,
        support=len(overlays["support_zones"]),
        resistance=len(overlays["resistance_zones"]),
        patterns=len(overlays["active_patterns"]),
    )
    return overlays
