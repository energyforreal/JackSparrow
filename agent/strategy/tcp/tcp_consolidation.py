"""15M consolidation detection near a structural zone (tcp-v2.1 strict qualification)."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from agent.strategy.tcp.chart_pattern_detector import detect_primary_chart_pattern
from agent.strategy.tcp.contract import ConsolidationTier, PatternHit, TcpDirection, TcpParams
from agent.strategy.tcp.continuation_market import ImpulseResult, PullbackResult
from agent.strategy.tcp.tcp_detector import pattern_hit_from_row
from agent.strategy.tcp.tcp_zones import TcpZone, bar_reaches_zone

_RANGE_CHART = (
    "chp_sym_triangle",
    "chp_asc_triangle",
    "chp_desc_triangle",
    "chp_bull_flag",
    "chp_bear_flag",
)
_INDECISION = (
    "cdl_doji",
    "cdl_long_legged_doji",
    "cdl_spinning_top",
    "cdl_dragonfly_doji",
    "cdl_gravestone_doji",
)
_REJECTION = (
    "cdl_hammer",
    "cdl_inv_hammer",
    "cdl_shooting_star",
    "cdl_hanging_man",
    "cdl_bull_engulfing",
    "cdl_bear_engulfing",
    "cdl_tweezer_bottom",
    "cdl_tweezer_top",
)


@dataclass(frozen=True)
class ConsolidationResult:
    """Qualified compression range adjacent to the active zone."""

    qualified: bool
    high: float
    low: float
    start_time: str | None
    end_time: str | None
    range_atr: float
    reason: str | None = None
    patterns: tuple[str, ...] = ()
    tier: str | None = None


def _candle_overlap_ratio(window: pd.DataFrame) -> float:
    overlaps: list[float] = []
    for i in range(1, len(window)):
        prev = window.iloc[i - 1]
        cur = window.iloc[i]
        overlap_high = min(float(prev["high"]), float(cur["high"]))
        overlap_low = max(float(prev["low"]), float(cur["low"]))
        overlap = max(0.0, overlap_high - overlap_low)
        span = min(
            float(prev["high"]) - float(prev["low"]),
            float(cur["high"]) - float(cur["low"]),
        )
        if span > 0.0:
            overlaps.append(overlap / span)
    if not overlaps:
        return 0.0
    return float(sum(overlaps) / len(overlaps))


def _column_max(window: pd.DataFrame, name: str) -> float:
    if name not in window.columns:
        return 0.0
    series = pd.to_numeric(window[name], errors="coerce").fillna(0.0)
    if series.empty:
        return 0.0
    return float(series.max())


def _window_patterns(window: pd.DataFrame) -> tuple[str, ...]:
    """Chart and candlestick names that mark a held range."""
    tail = window.iloc[-min(len(window), 8) :]
    found: list[str] = []
    for name in _RANGE_CHART:
        if _column_max(tail, name) > 0.0:
            found.append(name)
    indecision_bars = 0
    for name in _INDECISION:
        if name not in tail.columns:
            continue
        series = pd.to_numeric(tail[name], errors="coerce").fillna(0.0)
        indecision_bars += int((series > 0.0).sum())
    if indecision_bars >= 2:
        found.append("cdl_indecision")
    elif "cdl_indecision_score" in tail.columns:
        score = pd.to_numeric(tail["cdl_indecision_score"], errors="coerce").fillna(0.0)
        if float(score.mean()) >= 0.35:
            found.append("cdl_indecision")
    last = window.iloc[-1]
    for name in _REJECTION:
        try:
            flagged = float(last.get(name) or 0.0) > 0.0
        except (TypeError, ValueError):
            flagged = False
        if flagged and name not in found:
            found.append(name)
    return tuple(found)


def _pattern_aligned(pattern: PatternHit | None, setup_direction: str | None) -> bool:
    if pattern is None:
        return False
    if not setup_direction:
        return pattern.direction in (TcpDirection.LONG.value, TcpDirection.SHORT.value)
    return pattern.direction == setup_direction


def _tier_bar_counts(params: TcpParams) -> list[tuple[str, int]]:
    short_n = max(4, int(params.consolidation_tier_short_bars))
    normal_n = max(short_n + 1, int(params.consolidation_bars))
    extended_n = max(normal_n + 1, int(params.consolidation_tier_extended_bars))
    return [
        (ConsolidationTier.SHORT.value, short_n),
        (ConsolidationTier.NORMAL.value, normal_n),
        (ConsolidationTier.EXTENDED.value, extended_n),
    ]


def _evaluate_consolidation_window(
    frame: pd.DataFrame,
    window: pd.DataFrame,
    *,
    zone: TcpZone,
    atr_15m: float,
    params: TcpParams,
    primary_pattern: PatternHit | None,
    setup_direction: str | None,
    tier: str,
) -> ConsolidationResult:
    near_zone = False
    for _, bar in window.iterrows():
        if bar_reaches_zone(
            low=float(bar["low"]),
            high=float(bar["high"]),
            close=float(bar["close"]),
            zone=zone,
            atr=atr_15m,
            params=params,
        ):
            near_zone = True
            break
    if not near_zone:
        return ConsolidationResult(
            qualified=False,
            high=0.0,
            low=0.0,
            start_time=None,
            end_time=None,
            range_atr=0.0,
            reason="away_from_zone",
        )

    pattern_hit = primary_pattern
    if pattern_hit is None and not frame.empty:
        last_row = frame.iloc[-1]
        pattern_hit = detect_primary_chart_pattern(frame, last_row, timeframe="15m")
        if pattern_hit is None:
            pattern_hit = pattern_hit_from_row(last_row, "15m")

    if params.require_primary_pattern and not _pattern_aligned(pattern_hit, setup_direction):
        return ConsolidationResult(
            qualified=False,
            high=0.0,
            low=0.0,
            start_time=None,
            end_time=None,
            range_atr=0.0,
            reason="primary_pattern_missing",
        )

    if pattern_hit is not None:
        high = float(pattern_hit.boundary_high)
        low = float(pattern_hit.boundary_low)
        patterns = (pattern_hit.name,)
    else:
        high = float(window["high"].max())
        low = float(window["low"].min())
        patterns = _window_patterns(window)

    range_atr = (high - low) / atr_15m
    atr_series = (
        window["atr_14"]
        if "atr_14" in window.columns
        else window["close"].diff().abs().rolling(14).mean()
    )
    atr_series = pd.to_numeric(atr_series, errors="coerce")
    baseline = float(atr_series.mean()) if atr_series.notna().any() else atr_15m
    atr_ratio = float(atr_15m / baseline) if baseline > 0.0 else 1.0
    vol_mean = float(window["volume"].mean())
    vol_base = float(frame.iloc[-max(len(frame), 40) :]["volume"].mean())
    vol_ratio = vol_mean / vol_base if vol_base > 0.0 else 1.0
    overlap = _candle_overlap_ratio(window)

    range_cap = params.consolidation_range_atr_max * min(max(params.consolidation_range_mult, 1.0), 1.2)
    range_ok = range_atr <= range_cap
    compress_ok = atr_ratio <= params.consolidation_atr_ratio_max or overlap >= 0.35
    volume_ok = vol_ratio <= params.consolidation_volume_ratio_max
    compression_ok = range_ok and compress_ok
    volume_gate_ok = volume_ok if params.consolidation_volume_required else True

    qualified = compression_ok and volume_gate_ok
    start = pd.Timestamp(window["time"].iloc[0])
    end = pd.Timestamp(window["time"].iloc[-1])
    if qualified:
        reason = None
    elif not compression_ok:
        reason = "compression_failed"
    elif not volume_gate_ok:
        reason = "volume_failed"
    else:
        reason = "compression_failed"
    return ConsolidationResult(
        qualified=qualified,
        high=high,
        low=low,
        start_time=start.isoformat(),
        end_time=end.isoformat(),
        range_atr=range_atr,
        reason=reason,
        patterns=patterns,
        tier=tier,
    )


def detect_consolidation(
    frame: pd.DataFrame,
    *,
    zone: TcpZone,
    atr_15m: float,
    params: TcpParams,
    primary_pattern: PatternHit | None = None,
    setup_direction: str | None = None,
    impulse: ImpulseResult | None = None,
    pullback: PullbackResult | None = None,
    require_impulse_pullback: bool = True,
) -> ConsolidationResult:
    """Detect tiered compression near zone after impulse and pullback."""
    if len(frame) < 4 or atr_15m <= 0.0:
        return ConsolidationResult(
            qualified=False,
            high=0.0,
            low=0.0,
            start_time=None,
            end_time=None,
            range_atr=0.0,
            reason="insufficient_bars",
        )
    if require_impulse_pullback:
        if impulse is None or not impulse.detected:
            return ConsolidationResult(
                qualified=False,
                high=0.0,
                low=0.0,
                start_time=None,
                end_time=None,
                range_atr=0.0,
                reason=impulse.reason if impulse else "impulse_missing",
            )
        if pullback is None or not pullback.detected:
            return ConsolidationResult(
                qualified=False,
                high=0.0,
                low=0.0,
                start_time=None,
                end_time=None,
                range_atr=0.0,
                reason=pullback.reason if pullback else "pullback_not_started",
            )
    best_fail: ConsolidationResult | None = None
    for tier, n in _tier_bar_counts(params):
        if len(frame) < n:
            continue
        window = frame.iloc[-n:]
        result = _evaluate_consolidation_window(
            frame,
            window,
            zone=zone,
            atr_15m=atr_15m,
            params=params,
            primary_pattern=primary_pattern,
            setup_direction=setup_direction,
            tier=tier,
        )
        if result.qualified:
            return result
        best_fail = result
    return best_fail or ConsolidationResult(
        qualified=False,
        high=0.0,
        low=0.0,
        start_time=None,
        end_time=None,
        range_atr=0.0,
        reason="compression_failed",
    )