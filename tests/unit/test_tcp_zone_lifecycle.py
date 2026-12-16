"""Zone integrity registry."""

from agent.strategy.tcp.contract import ZoneIntegrity
from agent.strategy.tcp.tcp_zones import TcpZone
from agent.strategy.tcp.zone_lifecycle import ZoneLifecycleRegistry


def _zone() -> TcpZone:
    return TcpZone(
        zone_id="z1",
        kind="support",
        low=100.0,
        high=102.0,
        center=101.0,
        score=2.0,
        pivot_index=0,
        timeframe="1h",
    )


def test_1h_close_below_support_marks_broken() -> None:
    reg = ZoneLifecycleRegistry()
    zone = _zone()
    state = reg.update_on_1h_close(zone, close=98.0, buffer_atr=0.05, atr=1.0)
    assert state == ZoneIntegrity.BROKEN.value


def test_5m_interaction_does_not_break_without_1h_close() -> None:
    reg = ZoneLifecycleRegistry()
    zone = _zone()
    reg.register_5m_interaction(zone.zone_id)
    reg.register_5m_interaction(zone.zone_id)
    applied = reg.apply_zone(zone)
    assert applied.integrity == ZoneIntegrity.HOLDING.value