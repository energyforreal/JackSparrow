"""TcpParams merge helper."""

from agent.strategy.tcp.contract import TcpParams
from agent.strategy.tcp.params import tcp_params_merge


def test_tcp_params_merge_updates_only_known_fields() -> None:
    base = TcpParams(adx_floor=20.0)
    merged = tcp_params_merge(base, {"adx_floor": 30.0, "unknown": 99})
    assert merged.adx_floor == 30.0
    assert merged.zone_proximity_atr == base.zone_proximity_atr