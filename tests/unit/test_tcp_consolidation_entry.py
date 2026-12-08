"""In-range TCP entry evaluation."""

import pandas as pd

from agent.strategy.tcp.contract import TcpParams
from agent.strategy.tcp.tcp_entry import evaluate_consolidation_entry
from agent.strategy.tcp.tcp_zones import TcpZone


def _zone(kind: str = "support") -> TcpZone:
    return TcpZone(
        zone_id="z1",
        kind=kind,
        low=98.0,
        high=102.0,
        center=100.0,
        score=2.0,
        pivot_index=10,
    )


def test_consolidation_entry_long_inside_range() -> None:
    params = TcpParams()
    bar = pd.Series(
        {
            "time": pd.Timestamp("2024-01-01", tz="UTC"),
            "open": 100.0,
            "high": 101.0,
            "low": 99.5,
            "close": 100.2,
            "volume": 10.0,
        }
    )
    result = evaluate_consolidation_entry(
        bar,
        direction="LONG",
        zone=_zone("support"),
        consolidation_high=101.0,
        consolidation_low=99.0,
        atr_15m=2.0,
        params=params,
    )
    assert result.qualified
    assert result.entry_price == 100.2


def test_consolidation_entry_rejects_close_below_range() -> None:
    params = TcpParams()
    bar = pd.Series(
        {
            "time": pd.Timestamp("2024-01-01", tz="UTC"),
            "open": 98.0,
            "high": 98.5,
            "low": 97.5,
            "close": 97.8,
            "volume": 10.0,
        }
    )
    result = evaluate_consolidation_entry(
        bar,
        direction="LONG",
        zone=_zone("support"),
        consolidation_high=101.0,
        consolidation_low=99.0,
        atr_15m=2.0,
        params=params,
    )
    assert not result.qualified
    assert result.reason == "below_consolidation_low"