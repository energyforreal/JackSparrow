"""Zone relevance selection (Rel_z before Q_z)."""

from agent.strategy.tcp.contract import TcpDirection, TcpParams, ZoneIntegrity
from agent.strategy.tcp.tcp_zones import (
    TcpZone,
    _cluster_pivots,
    compute_zone_relevance,
    select_zone_relevant,
)


def test_cluster_merges_nearby_pivots() -> None:
    import numpy as np
    import pandas as pd

    frame = pd.DataFrame(
        {
            "low": [10.0, 10.1, 10.05],
            "high": [11.0, 11.1, 11.05],
        }
    )
    pivots = [(0, 10.0), (1, 10.08), (2, 10.05)]
    params = TcpParams(zone_cluster_alpha=1.0)
    clusters = _cluster_pivots(pivots, frame, atr=0.2, params=params, kind="support")
    assert len(clusters) == 1


def test_relevant_near_zone_beats_distant_high_score() -> None:
    params = TcpParams(zone_min_reactions=0.0, zone_proximity_atr=1.0)
    near = TcpZone(
        zone_id="near",
        kind="support",
        low=99.0,
        high=100.0,
        center=99.5,
        score=1.0,
        pivot_index=0,
    )
    far = TcpZone(
        zone_id="far",
        kind="support",
        low=50.0,
        high=51.0,
        center=50.5,
        score=10.0,
        pivot_index=1,
    )
    zones = [far, near]
    sel = select_zone_relevant(
        zones,
        TcpDirection.LONG.value,
        price=99.6,
        atr_1h=1.0,
        params=params,
        bar_low=99.4,
        bar_high=99.8,
    )
    assert sel.zone is not None
    assert sel.zone.zone_id == "near"


def test_broken_zone_excluded() -> None:
    params = TcpParams()
    broken = TcpZone(
        zone_id="b",
        kind="support",
        low=98.0,
        high=99.0,
        center=98.5,
        score=5.0,
        pivot_index=0,
        integrity=ZoneIntegrity.BROKEN.value,
    )
    rel = compute_zone_relevance(
        broken, direction=TcpDirection.LONG.value, price=98.5, atr=1.0, params=params
    )
    assert rel < 0