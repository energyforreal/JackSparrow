"""In-range TCP entry evaluation."""

import pandas as pd
import pytest

from agent.strategy.tcp.brackets import compute_tcp_brackets
from agent.strategy.tcp.contract import TcpParams, TcpSetup
from agent.strategy.tcp.tcp_entry import evaluate_consolidation_entry, latest_consolidation_entry
from agent.strategy.tcp.tcp_zones import TcpZone, resolve_setup_zone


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


def test_wick_into_support_qualifies_when_close_holds_above() -> None:
    """A 15m wick into support is an entry even when the close bounces."""
    params = TcpParams()
    bar = pd.Series(
        {
            "time": pd.Timestamp("2024-01-01T12:15:00", tz="UTC"),
            "open": 104.0,
            "high": 105.0,
            "low": 100.2,
            "close": 103.5,
            "volume": 10.0,
        }
    )
    result = evaluate_consolidation_entry(
        bar,
        direction="LONG",
        zone=_zone("support"),
        consolidation_high=106.0,
        consolidation_low=99.0,
        atr_15m=2.0,
        params=params,
    )
    assert result.qualified
    assert result.entry_price == 103.5


def test_close_at_deeper_support_still_qualifies() -> None:
    """Holding the 1h support below the 15m pattern low is still an entry."""
    params = TcpParams()
    deeper = TcpZone(
        zone_id="sup-1h-chart-96.00",
        kind="support",
        low=95.0,
        high=97.0,
        center=96.0,
        score=2.0,
        pivot_index=-1,
    )
    bar = pd.Series(
        {
            "time": pd.Timestamp("2024-01-01T12:30:00", tz="UTC"),
            "open": 98.0,
            "high": 98.4,
            "low": 95.8,
            "close": 96.4,
            "volume": 10.0,
        }
    )
    result = evaluate_consolidation_entry(
        bar,
        direction="LONG",
        zone=deeper,
        consolidation_high=110.0,
        consolidation_low=99.0,
        atr_15m=2.0,
        params=params,
    )
    assert result.qualified
    assert result.entry_price == 96.4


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


def test_wide_range_uses_the_max_stop_instead_of_rejecting() -> None:
    params = TcpParams(max_stop_atr=6.0, take_profit_r_multiple=2.0)
    resistance = TcpZone(
        zone_id="res-1h-chart-114.00",
        kind="resistance",
        low=114.0,
        high=116.0,
        center=115.0,
        score=2.0,
        pivot_index=-1,
    )
    brackets = compute_tcp_brackets(
        direction="LONG",
        entry=110.0,
        consolidation_high=112.0,
        consolidation_low=90.0,
        atr_5m=2.0,
        params=params,
        zones=[resistance],
    )
    assert brackets.valid
    assert brackets.stop_loss == pytest.approx(98.0)
    assert brackets.take_profit == pytest.approx(114.0)


def test_saved_zone_is_used_when_the_live_id_changed() -> None:
    setup = TcpSetup(
        setup_id="BTCUSD-LONG",
        symbol="BTCUSD",
        direction="LONG",
        zone_id="sup-15m-pattern-100.00",
        zone_low=98.0,
        zone_high=102.0,
    )
    fresh = TcpZone(
        zone_id="sup-15m-pattern-101.50",
        kind="support",
        low=99.0,
        high=103.0,
        center=101.5,
        score=2.0,
        pivot_index=-1,
    )
    restored = resolve_setup_zone([fresh], setup)
    assert restored is not None
    assert restored.zone_id == "sup-15m-pattern-100.00"
    assert restored.low == 98.0


def test_earlier_15m_touch_of_1h_support_is_the_entry() -> None:
    params = TcpParams()
    hourly = TcpZone(
        zone_id="sup-1h-chart-100.00",
        kind="support",
        low=99.0,
        high=101.0,
        center=100.0,
        score=2.0,
        pivot_index=-1,
    )
    saved = TcpZone(
        zone_id="sup-15m-pattern-110.00",
        kind="support",
        low=109.0,
        high=111.0,
        center=110.0,
        score=2.0,
        pivot_index=-1,
    )
    times = pd.date_range("2024-01-01", periods=3, freq="15min", tz="UTC")
    frame = pd.DataFrame(
        {
            "time": times,
            "open": [106.0, 104.0, 103.8],
            "high": [107.0, 105.0, 104.2],
            "low": [105.0, 99.8, 102.8],
            "close": [105.5, 103.4, 103.4],
            "volume": [1.0, 1.0, 1.0],
        }
    )
    result = latest_consolidation_entry(
        frame,
        direction="LONG",
        zones=[hourly, saved],
        saved_zone=saved,
        consolidation_high=108.0,
        consolidation_low=102.0,
        atr_15m=2.0,
        params=params,
        since="2024-01-01T00:00:00+00:00",
    )
    assert result.qualified
    assert result.entry_price == 103.4