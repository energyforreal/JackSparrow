"""TCP setup lifecycle types and decision payload contract."""

from __future__ import annotations

import enum
from dataclasses import asdict, dataclass, field
from typing import Any, Mapping

TCP_SPEC_VERSION = "tcp-v2.2"
TCP_STRATEGY_ID = "TCP"


class TcpState(str, enum.Enum):
    """TCP setup lifecycle states."""

    NO_SETUP = "NO_SETUP"
    TREND_IDENTIFIED = "TREND_IDENTIFIED"
    ZONE_APPROACHED = "ZONE_APPROACHED"
    CONSOLIDATION_DETECTED = "CONSOLIDATION_DETECTED"
    CANDLE_CONFIRMED = "CANDLE_CONFIRMED"
    BREAKOUT_CONFIRMED = "BREAKOUT_CONFIRMED"
    RETEST_WAIT = "RETEST_WAIT"
    RETEST_CONFIRMED = "RETEST_CONFIRMED"
    ENTRY_APPROVED = "ENTRY_APPROVED"
    INVALIDATED = "INVALIDATED"
    EXPIRED = "EXPIRED"
    BREAKOUT_FAILED = "BREAKOUT_FAILED"
    REJECTED = "REJECTED"
    CONSUMED = "CONSUMED"


ACTIVE_TCP_STATES = frozenset(
    {
        TcpState.TREND_IDENTIFIED,
        TcpState.ZONE_APPROACHED,
        TcpState.CONSOLIDATION_DETECTED,
        TcpState.CANDLE_CONFIRMED,
        TcpState.BREAKOUT_CONFIRMED,
        TcpState.RETEST_WAIT,
        TcpState.RETEST_CONFIRMED,
        TcpState.ENTRY_APPROVED,
    }
)

TERMINAL_TCP_STATES = frozenset(
    {
        TcpState.INVALIDATED,
        TcpState.EXPIRED,
        TcpState.BREAKOUT_FAILED,
        TcpState.REJECTED,
        TcpState.CONSUMED,
        TcpState.NO_SETUP,
    }
)


class TcpDirection(str, enum.Enum):
    LONG = "LONG"
    SHORT = "SHORT"


class SetupKind(str, enum.Enum):
    TREND_CONTINUATION = "TREND_CONTINUATION"


class ConsolidationTier(str, enum.Enum):
    SHORT = "SHORT"
    NORMAL = "NORMAL"
    EXTENDED = "EXTENDED"


class ZoneIntegrity(str, enum.Enum):
    HOLDING = "HOLDING"
    WEAKENING = "WEAKENING"
    BROKEN = "BROKEN"
    ROLE_REVERSAL_CANDIDATE = "ROLE_REVERSAL_CANDIDATE"
    FLIPPED = "FLIPPED"
    INACTIVE = "INACTIVE"


@dataclass(frozen=True)
class ZoneQualityComponents:
    """Historical zone quality Q_z (explanatory components)."""

    reaction_count: float = 0.0
    reaction_strength: float = 0.0
    recency: float = 0.0
    timeframe_importance: float = 0.0
    structural_confluence: float = 0.0
    damage: float = 0.0

    @property
    def quality_score(self) -> float:
        return max(
            0.0,
            self.reaction_count * 0.25
            + self.reaction_strength * 0.2
            + self.recency * 0.15
            + self.timeframe_importance * 0.15
            + self.structural_confluence * 0.15
            - self.damage * 0.2,
        )

    def to_dict(self) -> dict[str, float]:
        return {
            "reaction_count": self.reaction_count,
            "reaction_strength": self.reaction_strength,
            "recency": self.recency,
            "timeframe_importance": self.timeframe_importance,
            "structural_confluence": self.structural_confluence,
            "damage": self.damage,
            "quality_score": self.quality_score,
        }


def append_decision_event(setup: "TcpSetup", layer: str, event: str, **detail: Any) -> None:
    """Append one audit record to setup decision history."""
    from datetime import datetime, timezone

    setup.decision_events.append(
        {
            "layer": layer,
            "event": event,
            "ts": datetime.now(timezone.utc).isoformat(),
            **detail,
        }
    )


@dataclass
class TcpParams:
    """Tunable TCP thresholds (defaults match research starting hypotheses)."""

    adx_floor: float = 20.0
    ema_slope_lookback: int = 3
    pivot_lookback: int = 3
    zone_width_atr_alpha: float = 0.25
    zone_width_pct_beta: float = 0.001
    zone_min_reactions: int = 1
    consolidation_bars: int = 10
    consolidation_range_atr_max: float = 2.5
    consolidation_atr_ratio_max: float = 0.85
    consolidation_volume_ratio_max: float = 1.0
    zone_proximity_atr: float = 0.75
    breakout_buffer_atr: float = 0.05
    breakout_max_extension_atr: float = 1.25
    breakout_min_strength_atr: float = 0.02
    stop_buffer_atr: float = 0.2
    take_profit_r_multiple: float = 2.0
    max_stop_atr: float = 6.0
    setup_ttl_hours: float = 48.0
    entry_mode: str = "breakout"
    require_candle_confirm: bool = True
    require_primary_pattern: bool = True
    consolidation_volume_required: bool = False
    consolidation_range_mult: float = 1.0
    candle_confirm_min_score: float = 0.55
    breakout_min_volume_ratio: float = 0.0
    zone_cluster_alpha: float = 1.25
    consolidation_tier_short_bars: int = 5
    consolidation_tier_extended_bars: int = 18
    impulse_min_range_atr: float = 1.5
    pullback_max_depth_atr: float = 4.0
    candle_geometry_gate: bool = True


@dataclass(frozen=True)
class PatternHit:
    """Structured chart or candlestick pattern detection."""

    name: str
    direction: str
    timeframe: str
    start_time: str | None
    end_time: str | None
    boundary_high: float
    boundary_low: float
    neckline: float | None = None
    quality: float = 0.0
    invalidation_price: float | None = None
    breakout_status: str = "pending"
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "direction": self.direction,
            "timeframe": self.timeframe,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "boundary_high": self.boundary_high,
            "boundary_low": self.boundary_low,
            "neckline": self.neckline,
            "quality": self.quality,
            "invalidation_price": self.invalidation_price,
            "breakout_status": self.breakout_status,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> PatternHit:
        meta = data.get("metadata")
        return cls(
            name=str(data.get("name") or ""),
            direction=str(data.get("direction") or ""),
            timeframe=str(data.get("timeframe") or ""),
            start_time=data.get("start_time"),
            end_time=data.get("end_time"),
            boundary_high=float(data.get("boundary_high") or 0.0),
            boundary_low=float(data.get("boundary_low") or 0.0),
            neckline=(
                float(data["neckline"])
                if data.get("neckline") is not None
                else None
            ),
            quality=float(data.get("quality") or 0.0),
            invalidation_price=(
                float(data["invalidation_price"])
                if data.get("invalidation_price") is not None
                else None
            ),
            breakout_status=str(data.get("breakout_status") or "pending"),
            metadata=dict(meta) if isinstance(meta, Mapping) else {},
        )


@dataclass
class TcpSetup:
    """Persisted TCP setup snapshot."""

    setup_id: str
    symbol: str
    direction: str
    state: str = TcpState.NO_SETUP.value
    trend_bar_timestamp: str | None = None
    zone_id: str | None = None
    zone_low: float | None = None
    zone_high: float | None = None
    consolidation_start: str | None = None
    consolidation_end: str | None = None
    consolidation_high: float | None = None
    consolidation_low: float | None = None
    last_processed_5m_timestamp: str | None = None
    breakout_timestamp: str | None = None
    breakout_boundary: float | None = None
    entry_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    expiry_timestamp: str | None = None
    invalidation_reason: str | None = None
    trend_bias: str | None = None
    trend_source: str | None = None
    trend_patterns: list[str] = field(default_factory=list)
    consolidation_patterns: list[str] = field(default_factory=list)
    primary_pattern: dict[str, Any] | None = None
    confirmation_candles: list[str] = field(default_factory=list)
    continuation_ema_aligned: bool = False
    candle_confirmed: bool = False
    setup_kind: str = SetupKind.TREND_CONTINUATION.value
    zone_version: int = 1
    location_class: str | None = None
    zone_integrity: str = ZoneIntegrity.HOLDING.value
    consolidation_tier: str | None = None
    impulse_detected: bool = False
    impulse_magnitude_atr: float | None = None
    pullback_detected: bool = False
    pullback_depth_atr: float | None = None
    decision_events: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> TcpSetup:
        fields = {f.name for f in cls.__dataclass_fields__.values()}
        payload = {k: data[k] for k in fields if k in data}
        for key in (
            "trend_patterns",
            "consolidation_patterns",
            "confirmation_candles",
            "decision_events",
        ):
            value = payload.get(key)
            if value is None:
                payload[key] = []
            elif isinstance(value, str):
                payload[key] = [value]
            elif not isinstance(value, list):
                payload[key] = list(value)
        defaults = {
            "setup_kind": SetupKind.TREND_CONTINUATION.value,
            "zone_integrity": ZoneIntegrity.HOLDING.value,
            "zone_version": 1,
            "impulse_detected": False,
            "pullback_detected": False,
        }
        for dk, dv in defaults.items():
            if dk not in payload:
                payload[dk] = dv
        if payload.get("primary_pattern") is not None and not isinstance(
            payload["primary_pattern"], dict
        ):
            payload["primary_pattern"] = None
        return cls(**payload)


def tcp_setup_score_milestones() -> dict[str, float]:
    """Lifecycle point values exported for UI (not trading weights)."""
    return {
        TcpState.TREND_IDENTIFIED.value: 20.0,
        TcpState.ZONE_APPROACHED.value: 45.0,
        TcpState.CONSOLIDATION_DETECTED.value: 65.0,
        TcpState.CANDLE_CONFIRMED.value: 75.0,
        TcpState.BREAKOUT_CONFIRMED.value: 85.0,
        TcpState.RETEST_WAIT.value: 88.0,
        TcpState.RETEST_CONFIRMED.value: 92.0,
        TcpState.ENTRY_APPROVED.value: 100.0,
    }


def tcp_setup_strength(state: str) -> float:
    """Partial setup strength while TCP has not approved an entry.

    The number tracks how far chart, zone, and consolidation evidence has
    advanced. It is not a probability.
    """
    return tcp_setup_score_milestones().get(str(state or ""), 0.0)


def tcp_mtf_ready_state(
    entry_mode: str | None = None,
    *,
    retest_enabled: bool = False,
) -> str:
    """State required before MTF scoring may emit a directional TCP entry."""
    _ = entry_mode
    if retest_enabled:
        return TcpState.RETEST_CONFIRMED.value
    return TcpState.BREAKOUT_CONFIRMED.value


def build_tcp_decision_payload(
    setup: TcpSetup,
    *,
    approved: bool,
    trend_valid: bool,
    consolidation_qualified: bool,
    breakout_bar_closed: bool,
    entry_mode: str = "breakout",
    breakout_detail: Mapping[str, Any] | None = None,
    trend_reason: str | None = None,
    trend_patterns: list[str] | None = None,
    trend_source: str | None = None,
    consolidation_patterns: list[str] | None = None,
    primary_pattern: Mapping[str, Any] | None = None,
    continuation_ema_aligned: bool | None = None,
    candle_confirmed: bool | None = None,
    confirmation_candles: list[str] | None = None,
    pattern_quality: float | None = None,
    require_candle_confirm: bool | None = None,
    dashboard: Mapping[str, Any] | None = None,
    candlestick_detail: Mapping[str, Any] | None = None,
    zone_selection_detail: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Structured TCP metadata for market_context and trading_handler gate."""
    zone_type = "SUPPORT" if setup.direction == TcpDirection.LONG.value else "RESISTANCE"
    patterns = (
        list(trend_patterns)
        if trend_patterns is not None
        else list(setup.trend_patterns or [])
    )
    source = trend_source if trend_source is not None else (setup.trend_source or "")
    range_patterns = (
        list(consolidation_patterns)
        if consolidation_patterns is not None
        else list(setup.consolidation_patterns or [])
    )
    primary = (
        dict(primary_pattern)
        if primary_pattern is not None
        else (
            dict(setup.primary_pattern)
            if isinstance(setup.primary_pattern, dict)
            else None
        )
    )
    if primary:
        hit = PatternHit.from_dict(primary)
        primary = hit.to_dict()
    primary_name = str(primary.get("name") or "") if primary else ""
    candles = (
        list(confirmation_candles)
        if confirmation_candles is not None
        else list(setup.confirmation_candles or [])
    )
    ema_aligned = (
        continuation_ema_aligned
        if continuation_ema_aligned is not None
        else bool(setup.continuation_ema_aligned)
    )
    confirmed = (
        candle_confirmed if candle_confirmed is not None else bool(setup.candle_confirmed)
    )
    zone_low: float | None = None
    zone_high: float | None = None
    if setup.zone_id:
        zone_low = float(setup.zone_low) if setup.zone_low is not None else None
        zone_high = float(setup.zone_high) if setup.zone_high is not None else None

    cons_high: float | None = (
        float(setup.consolidation_high)
        if setup.consolidation_high is not None and setup.consolidation_high > 0
        else None
    )
    cons_low: float | None = (
        float(setup.consolidation_low)
        if setup.consolidation_low is not None and setup.consolidation_low > 0
        else None
    )

    candle_detail = dict(candlestick_detail or {})
    if not candle_detail and candles:
        candle_detail = {
            "type": candles[-1] if candles else "",
            "confirmation_valid": confirmed,
        }

    payload: dict[str, Any] = {
        "strategy": TCP_STRATEGY_ID,
        "spec_version": TCP_SPEC_VERSION,
        "setup_kind": setup.setup_kind or SetupKind.TREND_CONTINUATION.value,
        "entry_mode": str(entry_mode or "breakout").strip().lower(),
        "setup_id": setup.setup_id,
        "approved": approved,
        "state": setup.state,
        "direction": setup.direction,
        "impulse": {
            "detected": bool(setup.impulse_detected),
            "magnitude_atr": setup.impulse_magnitude_atr,
        },
        "pullback": {
            "detected": bool(setup.pullback_detected),
            "depth_atr": setup.pullback_depth_atr,
        },
        "trend": {
            "timeframe": "4h",
            "bias": setup.trend_bias or "",
            "valid": bool(trend_valid and setup.trend_bias),
            "source": source,
            "patterns": patterns,
            "reason": trend_reason or "",
            "continuation_ema_aligned": ema_aligned,
        },
        "location": {
            "zone_id": setup.zone_id,
            "zone_version": setup.zone_version,
            "location_class": setup.location_class or "",
            "integrity": setup.zone_integrity or ZoneIntegrity.HOLDING.value,
            "low": zone_low,
            "high": zone_high,
            "selection": dict(zone_selection_detail or {}),
        },
        "chart_pattern": {
            "primary": primary,
            "geometry_valid": bool(primary) and float(primary.get("quality") or 0) > 0,
            "name": primary_name,
        },
        "primary_pattern": primary,
        "pattern_quality": (
            float(pattern_quality)
            if pattern_quality is not None
            else float(primary.get("quality", 0.0) if primary else 0.0)
        ),
        "candlestick": candle_detail,
        "candle_confirmed": confirmed,
        "confirmation_candles": candles,
        "require_candle_confirm": (
            bool(require_candle_confirm) if require_candle_confirm is not None else True
        ),
        "zone": {
            "timeframe": "1h",
            "type": zone_type if setup.zone_id else "",
            "low": zone_low,
            "high": zone_high,
            "zone_id": setup.zone_id,
        },
        "consolidation": {
            "timeframe": "15m",
            "tier": setup.consolidation_tier or "",
            "high": cons_high,
            "low": cons_low,
            "upper_boundary": cons_high,
            "lower_boundary": cons_low,
            "qualified": consolidation_qualified,
            "patterns": range_patterns,
            "primary_pattern_name": primary_name,
        },
        "decision": {
            "status": "ENTRY_APPROVED" if approved else setup.state,
            "rejection_reason": setup.invalidation_reason,
            "events": list(setup.decision_events or []),
        },
        "breakout": dict(breakout_detail or {}),
        "breakout_bar_closed": breakout_bar_closed,
        "stop_loss": setup.stop_loss,
        "take_profit": setup.take_profit,
        "entry_price": setup.entry_price,
        "expiry_timestamp": setup.expiry_timestamp,
        "invalidation_reason": setup.invalidation_reason,
    }
    if dashboard is not None:
        payload["dashboard"] = dict(dashboard)
    return payload