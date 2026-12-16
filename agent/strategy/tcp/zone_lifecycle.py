"""Zone integrity registry (orthogonal to TcpState setup lifecycle)."""

from __future__ import annotations

from dataclasses import dataclass, field

from agent.strategy.tcp.contract import ZoneIntegrity
from agent.strategy.tcp.tcp_zones import TcpZone


@dataclass
class ZoneLifecycleRegistry:
    """Tracks integrity per zone_id across setups."""

    _state: dict[str, str] = field(default_factory=dict)
    _interactions: dict[str, int] = field(default_factory=dict)

    def integrity(self, zone_id: str) -> str:
        return self._state.get(zone_id, ZoneIntegrity.HOLDING.value)

    def apply_zone(self, zone: TcpZone) -> TcpZone:
        state = self._state.get(zone.zone_id, zone.integrity)
        return TcpZone(
            zone_id=zone.zone_id,
            kind=zone.kind,
            low=zone.low,
            high=zone.high,
            center=zone.center,
            score=zone.score,
            pivot_index=zone.pivot_index,
            timeframe=zone.timeframe,
            zone_version=zone.zone_version,
            pivot_refs=zone.pivot_refs,
            provenance=zone.provenance,
            integrity=state,
            quality=zone.quality,
            relevance_score=zone.relevance_score,
        )

    def register_5m_interaction(self, zone_id: str) -> None:
        """5m touch — does not permanently break 1h structure."""
        self._interactions[zone_id] = self._interactions.get(zone_id, 0) + 1

    def update_on_1h_close(
        self,
        zone: TcpZone,
        *,
        close: float,
        buffer_atr: float,
        atr: float,
    ) -> str:
        """Authoritative structural break on 1h close beyond zone."""
        buf = buffer_atr * max(atr, 1e-9)
        current = self._state.get(zone.zone_id, zone.integrity)
        if zone.kind == "support":
            if close < zone.low - buf:
                current = ZoneIntegrity.BROKEN.value
            elif close <= zone.low + buf * 0.5:
                touches = self._interactions.get(zone.zone_id, 0)
                if touches >= 3:
                    current = ZoneIntegrity.WEAKENING.value
        else:
            if close > zone.high + buf:
                current = ZoneIntegrity.BROKEN.value
            elif close >= zone.high - buf * 0.5:
                touches = self._interactions.get(zone.zone_id, 0)
                if touches >= 3:
                    current = ZoneIntegrity.WEAKENING.value
        self._state[zone.zone_id] = current
        return current