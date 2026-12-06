"""Chart overlays stay available when the live path is the 30-minute forecast."""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
import pytest

from agent.strategy.chart_display import build_chart_overlays
from agent.strategy.decision_contract import ensure_trading_decision
from tests.unit.algo_fixtures import make_ohlcv


def test_build_chart_overlays_exports_1h_and_4h_zones() -> None:
    frames = {
        "5m": make_ohlcv(80, freq="5min", drift=0.2),
        "15m": make_ohlcv(80, freq="15min", drift=0.4),
        "1h": make_ohlcv(160, freq="1h", drift=0.5),
        "4h": make_ohlcv(80, freq="4h", drift=1.0),
    }
    overlays = build_chart_overlays(
        frames,
        decision_time=datetime(2024, 6, 1, tzinfo=timezone.utc),
    )
    assert {zone["timeframe"] for zone in overlays["support_zones"]} == {"1h", "4h"}
    assert {zone["timeframe"] for zone in overlays["resistance_zones"]} == {"1h", "4h"}
    assert isinstance(overlays["active_patterns"], list)
    for zone in overlays["support_zones"] + overlays["resistance_zones"]:
        assert zone["high"] > zone["low"]
        assert zone["low"] <= zone["price"] <= zone["high"]


def test_forecast_context_copies_overlays_onto_the_trading_decision() -> None:
    overlays = build_chart_overlays(
        {
            "1h": make_ohlcv(160, freq="1h", drift=0.5),
            "4h": make_ohlcv(80, freq="4h", drift=1.0),
        },
        decision_time=datetime(2024, 6, 1, tzinfo=timezone.utc),
    )
    result = {
        "symbol": "BTCUSD",
        "policy_verdict": {"signal": "HOLD", "confidence": 0.0, "reason_codes": []},
        "decision": {"signal": "HOLD", "confidence": 0.0},
        "market_context": {
            "decision_path": "algorithmic",
            "support_zones": overlays["support_zones"],
            "resistance_zones": overlays["resistance_zones"],
            "active_patterns": overlays["active_patterns"],
        },
        "reasoning": {},
    }
    decision = ensure_trading_decision(result)
    assert decision["decision_path"] == "algorithmic"
    assert len(decision["support_zones"]) == 2
    assert len(decision["resistance_zones"]) == 2


def test_build_chart_overlays_accepts_timestamp_column() -> None:
    frame = make_ohlcv(160, freq="1h", drift=0.4).rename(columns={"time": "timestamp"})
    overlays = build_chart_overlays(
        {"1h": frame},
        decision_time=pd.Timestamp("2024-06-01", tz="UTC"),
    )
    assert len(overlays["support_zones"]) == 1
    assert overlays["support_zones"][0]["timeframe"] == "1h"


def test_build_chart_overlays_empty_frames() -> None:
    overlays = build_chart_overlays({}, decision_time=datetime(2024, 6, 1, tzinfo=timezone.utc))
    assert overlays == {
        "support_zones": [],
        "resistance_zones": [],
        "active_patterns": [],
    }


@pytest.mark.asyncio
async def test_attach_chart_overlays_writes_context_without_4h_fetch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent.core.chart_overlays import attach_chart_overlays

    async def _fail_fetch(symbol: str) -> pd.DataFrame:
        raise AssertionError(f"4h fetch should not run for {symbol}")

    monkeypatch.setattr("agent.core.chart_overlays._load_4h_frame", _fail_fetch)
    context: dict = {"decision_path": "algorithmic"}
    await attach_chart_overlays(
        context,
        {
            "5m": make_ohlcv(80, freq="5min", drift=0.2),
            "15m": make_ohlcv(80, freq="15min", drift=0.3),
            "1h": make_ohlcv(160, freq="1h", drift=0.5),
            "4h": make_ohlcv(80, freq="4h", drift=1.0),
        },
        symbol="BTCUSD",
        decision_time=datetime(2024, 6, 1, tzinfo=timezone.utc),
    )
    assert len(context["support_zones"]) == 2
    assert len(context["resistance_zones"]) == 2
    assert isinstance(context["active_patterns"], list)
