"""Chart patterns and candlesticks identify TCP trend and consolidation."""

import pandas as pd
import pytest

from agent.strategy.tcp.contract import (
    TcpParams,
    TcpSetup,
    build_tcp_decision_payload,
    tcp_setup_strength,
)
from agent.strategy.tcp.tcp_consolidation import detect_consolidation
from agent.strategy.tcp.tcp_detector import (
    classify_structure,
    detect_4h_trend,
    trend_invalidated,
)
from agent.strategy.tcp.tcp_zones import (
    TcpZone,
    bar_reaches_zone,
    chart_level_zones,
    pattern_range_zone,
    select_zone,
)


def _flat_frame(row: dict[str, object], n: int = 6) -> pd.DataFrame:
    frame = pd.DataFrame([row] * n)
    frame["ema_20"] = float(row["ema_20"])
    return frame


def _pullback_row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "time": pd.Timestamp("2024-06-01", tz="UTC"),
        "close": 100.0,
        "open": 99.0,
        "high": 101.0,
        "low": 98.0,
        "ema_20": 110.0,
        "ema_50": 120.0,
        "ema_200": 130.0,
        "adx_14": 12.0,
        "structure_bias": 0.0,
        "last_swing_dir": 0.0,
        "sr_at_support": 0.0,
        "sr_at_resistance": 0.0,
        "dist_to_support_atr": 5.0,
        "dist_to_resistance_atr": 5.0,
        "cdl_hammer": 0.0,
        "cdl_bull_score": 0.0,
        "cdl_bear_score": 0.0,
    }
    row.update(overrides)
    return row


def test_chart_pattern_at_support_identifies_long_without_ema_stack() -> None:
    """A 15m bull flag near support starts a long setup without an EMA stack."""
    row = _pullback_row(structure_bias=0.1, last_swing_dir=1.0)
    context = {
        "1h": {
            "sr_at_support": 1.0,
            "dist_to_support_atr": 0.2,
            "support_price": 99.5,
        },
        "15m": {
            "close": 100.0,
            "high": 101.0,
            "low": 99.0,
            "chp_bull_flag": 1.0,
        },
    }
    result = detect_4h_trend(_flat_frame(row), row, TcpParams(), context_rows=context)
    assert result.valid is True
    assert result.bias == "LONG"
    assert result.source == "chart_pattern"
    assert "15m:chp_bull_flag" in result.patterns


def test_bull_flag_identifies_long_without_a_candle() -> None:
    row = _pullback_row(chp_bull_flag=1.0, tl_uptrend_detected=1.0, structure_bias=0.15)
    context = {
        "15m": {
            "close": 100.0,
            "high": 101.0,
            "low": 99.0,
            "chp_bull_flag": 1.0,
            "structure_bias": 0.15,
        },
        "1h": {"structure_bias": 0.1},
    }
    result = detect_4h_trend(_flat_frame(row), row, TcpParams(), context_rows=context)
    assert result.valid is True
    assert result.bias == "LONG"
    assert result.source == "chart_pattern"
    assert any("chp_bull_flag" in name for name in result.patterns)


def test_primary_15m_pattern_wins_over_noise() -> None:
    """Only the primary 15m chart pattern names the setup direction."""
    row = _pullback_row(structure_bias=0.2, last_swing_dir=1.0)
    context = {
        "1h": {"tl_uptrend_detected": 1.0},
        "15m": {
            "close": 100.0,
            "high": 101.0,
            "low": 99.0,
            "chp_asc_triangle": 1.0,
            "cdl_hanging_man": 1.0,
        },
    }
    result = detect_4h_trend(_flat_frame(row), row, TcpParams(), context_rows=context)
    assert result.valid is True
    assert result.bias == "LONG"
    assert result.source == "chart_pattern"
    assert result.primary_pattern is not None
    assert result.primary_pattern.name == "chp_asc_triangle"


def test_lone_candle_without_chart_pattern_is_not_a_trend() -> None:
    row = _pullback_row(cdl_hammer=1.0)
    result = detect_4h_trend(_flat_frame(row), row, TcpParams(), context_rows={})
    assert result.valid is False
    assert result.bias is None
    assert result.invalidation == "no_primary_chart_pattern"


def test_opposing_choch_blocks_pattern_trend() -> None:
    row = _pullback_row(
        chp_double_bottom=1.0,
        last_choch_side=-1.0,
        bars_since_choch=1.0,
        bars_since_bos=4.0,
    )
    result = detect_4h_trend(_flat_frame(row), row, TcpParams(), context_rows={})
    assert result.valid is False
    assert result.invalidation == "tcp_trend_choch"


def test_pattern_trend_keeps_ema_pullback() -> None:
    row = _pullback_row(close=90.0, ema_50=100.0, ema_200=80.0)
    assert trend_invalidated(row, "long", ema_required=False) is None
    assert trend_invalidated(row, "long", ema_required=True) == "tcp_trend_ema_lost"


def test_triangle_does_not_bypass_compression_when_range_wide() -> None:
    n = 12
    times = pd.date_range("2024-01-01", periods=n, freq="15min", tz="UTC")
    frame = pd.DataFrame(
        {
            "time": times,
            "open": [100.0] * n,
            "high": [101.5] * n,
            "low": [98.5] * n,
            "close": [100.0] * n,
            "volume": [2.0] * n,
            "atr_14": [2.0] * n,
            "chp_sym_triangle": [0.0] * (n - 1) + [1.0],
        }
    )
    zone = TcpZone(
        zone_id="sup-chart",
        kind="support",
        low=99.0,
        high=101.0,
        center=100.0,
        score=3.0,
        pivot_index=1,
    )
    params = TcpParams(
        consolidation_bars=10,
        consolidation_range_atr_max=1.0,
        require_primary_pattern=False,
    )
    from agent.strategy.tcp.continuation_market import ImpulseResult, PullbackResult

    impulse = ImpulseResult(True, magnitude_atr=3.0)
    pullback = PullbackResult(True, depth_atr=0.5)
    rejected = detect_consolidation(
        frame,
        zone=zone,
        atr_15m=2.0,
        params=params,
        impulse=impulse,
        pullback=pullback,
    )
    assert rejected.qualified is False
    assert rejected.reason == "compression_failed"

    tight = frame.copy()
    tight["high"] = [100.4] * n
    tight["low"] = [99.6] * n
    qualified = detect_consolidation(
        tight,
        zone=zone,
        atr_15m=2.0,
        params=params,
        impulse=impulse,
        pullback=pullback,
    )
    assert qualified.qualified is True


def test_ascending_triangle_zone_is_the_recent_low() -> None:
    """Local triangle support is used when the major swing is far below."""
    n = 10
    times = pd.date_range("2024-01-01", periods=n, freq="15min", tz="UTC")
    lows = [90.0, 92.0, 96.8, 97.5, 97.0, 96.8, 97.2, 97.0, 96.9, 97.1]
    frame = pd.DataFrame(
        {
            "time": times,
            "open": [value + 0.4 for value in lows],
            "high": [value + 2.0 for value in lows],
            "low": lows,
            "close": [value + 1.0 for value in lows],
            "volume": [1.0] * n,
            "atr_14": [1.0] * n,
            "chp_asc_triangle": [0.0] * (n - 1) + [1.0],
            "tl_uptrend_detected": [0.0] * (n - 1) + [1.0],
        }
    )
    zone = pattern_range_zone(
        frame,
        frame.iloc[-1],
        timeframe="15m",
        direction="LONG",
        params=TcpParams(),
    )
    assert zone is not None
    assert zone.kind == "support"
    assert zone.center == pytest.approx(96.8)
    chosen = select_zone(
        [zone],
        "LONG",
        97.4,
        1.0,
        TcpParams(),
        bar_low=96.9,
        bar_high=99.0,
    )
    assert chosen is not None
    assert "pattern" in chosen.zone_id


def test_candle_inside_wider_chart_band_reaches_zone() -> None:
    """A 4h chart band is wider than 1h ATR proximity."""
    zone = TcpZone(
        zone_id="sup-4h-chart-1250.00",
        kind="support",
        low=1000.0,
        high=1500.0,
        center=1250.0,
        score=2.0,
        pivot_index=-1,
    )
    assert bar_reaches_zone(
        low=1590.0,
        high=1620.0,
        close=1600.0,
        zone=zone,
        atr=100.0,
        params=TcpParams(),
    )


def test_wick_into_support_selects_the_chart_zone() -> None:
    """A candle whose low tags support counts even when the close is above it."""
    row = {"support_price": 100.0, "resistance_price": 120.0, "atr_14": 2.0}
    params = TcpParams()
    zones = chart_level_zones(row, "1h", params)
    chosen = select_zone(
        zones,
        "LONG",
        104.0,
        2.0,
        params,
        bar_low=100.1,
        bar_high=104.5,
    )
    assert chosen is not None
    assert chosen.kind == "support"


def test_chart_support_zone_is_selectable_at_the_level() -> None:
    row = {"support_price": 100.0, "resistance_price": 110.0, "atr_14": 2.0}
    params = TcpParams()
    zones = chart_level_zones(row, "1h", params)
    chosen = select_zone(zones, "LONG", 100.2, 2.0, params)
    assert chosen is not None
    assert chosen.kind == "support"
    assert "chart" in chosen.zone_id


def test_payload_exposes_pattern_names_and_partial_strength() -> None:
    setup = TcpSetup(
        setup_id="BTCUSD-LONG",
        symbol="BTCUSD",
        direction="LONG",
        state="ZONE_APPROACHED",
        trend_bias="LONG",
        trend_source="candlestick",
        trend_patterns=["1h:cdl_hammer", "support"],
        zone_id="sup-1h-chart-100.00",
        zone_low=99.0,
        zone_high=101.0,
    )
    payload = build_tcp_decision_payload(
        setup,
        approved=False,
        trend_valid=True,
        consolidation_qualified=False,
        breakout_bar_closed=False,
    )
    assert payload["trend"]["bias"] == "LONG"
    assert payload["trend"]["source"] == "candlestick"
    assert payload["trend"]["patterns"] == ["1h:cdl_hammer", "support"]
    assert payload["zone"]["type"] == "SUPPORT"
    assert tcp_setup_strength("NO_SETUP") == 0.0
    assert tcp_setup_strength("ZONE_APPROACHED") == 45.0
    assert tcp_setup_strength("CONSOLIDATION_DETECTED") == 65.0


def test_structure_conflict_when_4h_and_1h_disagree() -> None:
    row_4h = {"structure_bias": 0.2}
    row_1h = {"structure_bias": -0.5}
    trend_class, conflict = classify_structure(row_4h, row_1h)
    assert conflict is True
    assert trend_class == "conflict"
