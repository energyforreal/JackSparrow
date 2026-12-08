"""TCP setup lifecycle types and decision payload contract."""

from __future__ import annotations

import enum
from dataclasses import asdict, dataclass, field
from typing import Any, Mapping

TCP_SPEC_VERSION = "tcp-v1"
TCP_STRATEGY_ID = "TCP"


class TcpState(str, enum.Enum):
    """TCP setup lifecycle states."""

    NO_SETUP = "NO_SETUP"
    TREND_IDENTIFIED = "TREND_IDENTIFIED"
    ZONE_APPROACHED = "ZONE_APPROACHED"
    CONSOLIDATION_DETECTED = "CONSOLIDATION_DETECTED"
    CONSOLIDATION_ENTRY_READY = "CONSOLIDATION_ENTRY_READY"
    BREAKOUT_CONFIRMED = "BREAKOUT_CONFIRMED"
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
        TcpState.CONSOLIDATION_ENTRY_READY,
        TcpState.BREAKOUT_CONFIRMED,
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
    entry_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    expiry_timestamp: str | None = None
    invalidation_reason: str | None = None
    trend_bias: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> TcpSetup:
        fields = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: data[k] for k in fields if k in data})


def tcp_mtf_ready_state(entry_mode: str) -> str:
    """State required before MTF scoring may emit a directional TCP entry."""
    if str(entry_mode or "breakout").strip().lower() == "consolidation":
        return TcpState.CONSOLIDATION_ENTRY_READY.value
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
) -> dict[str, Any]:
    """Structured TCP metadata for market_context and trading_handler gate."""
    zone_type = "SUPPORT" if setup.direction == TcpDirection.LONG.value else "RESISTANCE"
    return {
        "strategy": TCP_STRATEGY_ID,
        "spec_version": TCP_SPEC_VERSION,
        "entry_mode": str(entry_mode or "breakout").strip().lower(),
        "setup_id": setup.setup_id,
        "approved": approved,
        "state": setup.state,
        "direction": setup.direction,
        "trend": {
            "timeframe": "4h",
            "bias": setup.trend_bias or "",
            "valid": trend_valid,
        },
        "zone": {
            "timeframe": "1h",
            "type": zone_type,
            "low": float(setup.zone_low or 0.0),
            "high": float(setup.zone_high or 0.0),
            "zone_id": setup.zone_id,
        },
        "consolidation": {
            "timeframe": "15m",
            "high": float(setup.consolidation_high or 0.0),
            "low": float(setup.consolidation_low or 0.0),
            "qualified": consolidation_qualified,
        },
        "breakout": dict(breakout_detail or {}),
        "breakout_bar_closed": breakout_bar_closed,
        "stop_loss": setup.stop_loss,
        "take_profit": setup.take_profit,
        "entry_price": setup.entry_price,
        "expiry_timestamp": setup.expiry_timestamp,
        "invalidation_reason": setup.invalidation_reason,
    }