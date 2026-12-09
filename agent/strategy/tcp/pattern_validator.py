"""Enforce TCP pattern hierarchy before entry qualification."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from agent.strategy.tcp.contract import PatternHit, TcpDirection, TcpParams, TcpSetup
from agent.strategy.tcp.candlestick_detector import CandleConfirmResult
from agent.strategy.tcp.tcp_entry import BreakoutResult
from agent.strategy.tcp.tcp_zones import TcpZone


@dataclass(frozen=True)
class PatternValidationResult:
    """Whether the setup satisfies the price-action hierarchy."""

    valid: bool
    reason: str | None = None
    pattern_quality: float = 0.0


def _direction_matches(setup_dir: str, pattern_dir: str) -> bool:
    if pattern_dir in {"", "NEUTRAL"}:
        return False
    want = TcpDirection.LONG.value if setup_dir == TcpDirection.LONG.value else TcpDirection.SHORT.value
    return pattern_dir == want


def _near_zone(price: float, zone: TcpZone | None, atr: float, params: TcpParams) -> bool:
    if zone is None:
        return True
    if zone.low <= price <= zone.high:
        return True
    dist = min(abs(price - zone.low), abs(price - zone.high))
    limit = params.zone_proximity_atr * max(atr, 1e-9)
    return dist <= limit


def validate_setup_hierarchy(
    setup: TcpSetup,
    *,
    primary: PatternHit | Mapping[str, Any] | None,
    zone: TcpZone | None,
    price: float,
    atr: float,
    params: TcpParams,
    structure_bias: float = 0.0,
) -> PatternValidationResult:
    """Chart pattern establishes setup; direction must match trade side."""
    if primary is None and not setup.primary_pattern:
        return PatternValidationResult(False, reason="missing_primary_chart_pattern")
    hit = primary
    if hit is not None and not isinstance(hit, PatternHit):
        hit = PatternHit.from_dict(hit) if isinstance(hit, Mapping) else None
    if hit is None and isinstance(setup.primary_pattern, dict):
        hit = PatternHit.from_dict(setup.primary_pattern)
    if hit is None:
        return PatternValidationResult(False, reason="missing_primary_chart_pattern")
    if not _direction_matches(setup.direction, hit.direction):
        return PatternValidationResult(False, reason="pattern_direction_mismatch")
    if not _near_zone(price, zone, atr, params):
        return PatternValidationResult(False, reason="pattern_away_from_zone")
    want_sign = 1.0 if setup.direction == TcpDirection.LONG.value else -1.0
    if structure_bias * want_sign < -0.2:
        return PatternValidationResult(False, reason="structure_opposes_setup")
    return PatternValidationResult(True, pattern_quality=float(hit.quality))


def validate_entry_trigger(
    *,
    require_candle: bool,
    candle: CandleConfirmResult | None,
    breakout: BreakoutResult | None,
    setup: TcpSetup,
) -> PatternValidationResult:
    """Candle confirmation then closed-candle breakout."""
    if require_candle:
        if not setup.candle_confirmed and (candle is None or not candle.qualified):
            return PatternValidationResult(False, reason="candle_confirm_required")
    if breakout is None or not breakout.qualified:
        return PatternValidationResult(False, reason="breakout_not_confirmed")
    return PatternValidationResult(True, pattern_quality=1.0)