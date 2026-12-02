"""Live TC-BR evaluation and orchestrator wiring."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pandas as pd
import pytest

from agent.core.algorithmic_entry_policy import algorithmic_entry_reject
from research.swinging.trend_consolidation_live import evaluate_trend_consolidation
from research.swinging.trend_consolidation_params import TCBR_DECISION_PATH
from tests.unit.swinging_fixtures import make_ohlcv


@pytest.mark.asyncio
async def test_mcp_orchestrator_tcbr_path(monkeypatch: pytest.MonkeyPatch) -> None:
    from agent.core.mcp_orchestrator import MCPOrchestrator

    monkeypatch.setenv("TRANSFORMER_DECISION_PATH", TCBR_DECISION_PATH)
    orchestrator = MCPOrchestrator()
    orchestrator._initialized = True
    orchestrator.model_registry = MagicMock()
    orchestrator.model_registry.models = {}

    async def _fake(**_kwargs):
        return {
            "symbol": "BTCUSD",
            "timestamp": datetime.now(timezone.utc),
            "error": None,
            "market_context": {"decision_path": TCBR_DECISION_PATH, "tcbr_state": "NO_SETUP"},
            "decision": {"signal": "HOLD", "confidence": 0.0, "position_size": 0.0},
            "policy_verdict": {"signal": "HOLD", "confidence": 0.0, "position_size": 0.0},
        }

    monkeypatch.setattr(
        "agent.core.trend_consolidation_decision.evaluate_trend_consolidation_prediction",
        _fake,
    )
    result = await orchestrator.process_prediction_request("BTCUSD", {})
    assert result["error"] is None
    assert result["market_context"]["decision_path"] == TCBR_DECISION_PATH


def test_tcbr_entry_policy_uses_min_total_score() -> None:
    reject = algorithmic_entry_reject(
        decision_path=TCBR_DECISION_PATH,
        signal="BUY",
        algo_score=70.0,
        algo_signal_validated=True,
        invalidation=[],
    )
    assert reject == "below_algorithmic_threshold"
    ok = algorithmic_entry_reject(
        decision_path=TCBR_DECISION_PATH,
        signal="BUY",
        algo_score=80.0,
        algo_signal_validated=True,
        invalidation=[],
    )
    assert ok is None


def test_evaluate_live_returns_hold_watch_payload() -> None:
    freq = {"5m": "5min", "15m": "15min", "1h": "1h", "4h": "4h"}
    empty = {name: make_ohlcv(80, freq=freq[name]) for name in ("5m", "15m", "1h", "4h")}
    live = evaluate_trend_consolidation(empty, as_of=pd.Timestamp("2024-06-01", tz="UTC"))
    assert live.trading_decision["decision_path"] == TCBR_DECISION_PATH
    assert live.trading_decision["signal"] == "HOLD"
    assert isinstance(live.trading_decision.get("support_zones"), list)
    assert isinstance(live.trading_decision.get("resistance_zones"), list)
    diag = live.trading_decision["tcbr_diag"]
    assert "h4_misses" in diag
    assert "h1_misses" in diag
    assert diag["trend_state"]
    assert live.tcbr_diag == diag


@pytest.mark.asyncio
async def test_prediction_hold_includes_tcbr_diag() -> None:
    from agent.core.trend_consolidation_decision import evaluate_trend_consolidation_prediction

    freq = {"5m": "5min", "15m": "15min", "1h": "1h", "4h": "4h"}
    frames = {name: make_ohlcv(80, freq=freq[name]) for name in ("5m", "15m", "1h", "4h")}
    result = await evaluate_trend_consolidation_prediction(
        symbol="BTCUSD",
        context={"algo_frames": frames, "as_of": pd.Timestamp("2024-06-01", tz="UTC")},
        delta_client=None,
        t0=0.0,
    )
    diag = result["market_context"]["tcbr_diag"]
    assert result["decision"]["signal"] == "HOLD"
    assert isinstance(diag["h4_misses"], list)
    assert isinstance(diag["h1_misses"], list)
    assert "data_issues" in diag