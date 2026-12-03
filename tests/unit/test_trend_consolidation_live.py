"""Live TC-BR evaluation and orchestrator wiring."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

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


@pytest.mark.asyncio
async def test_tcbr_data_issues_do_not_set_fatal_error() -> None:
    """Feed warnings must not block DecisionReady via top-level error."""
    from agent.core.trend_consolidation_decision import evaluate_trend_consolidation_prediction
    from research.swinging.trend_consolidation_live import LiveEvaluation

    trading_decision = {
        "signal": "BUY",
        "valid": True,
        "score": 80.0,
        "confidence": 0.8,
        "decision_id": "tc-test-1",
        "score_breakdown": {},
        "invalidation": [],
        "risk": {"stop_loss": 90_000.0, "take_profit": 95_000.0},
        "entry": 92_000.0,
    }
    live = LiveEvaluation(
        trading_decision=trading_decision,
        watch_state="QUALIFIED",
        data_issues=("stale_5m",),
        tcbr_diag={"trend_state": "TREND_UP"},
    )
    freq = {"5m": "5min", "15m": "15min", "1h": "1h", "4h": "4h"}
    frames = {name: make_ohlcv(80, freq=freq[name]) for name in freq}

    with patch(
        "agent.core.trend_consolidation_decision.evaluate_trend_consolidation",
        return_value=live,
    ):
        result = await evaluate_trend_consolidation_prediction(
            symbol="BTCUSD",
            context={"algo_frames": frames},
            delta_client=None,
            t0=0.0,
        )

    assert result["error"] is None
    assert result["market_context"]["data_issues"] == ["stale_5m"]
    assert result["decision"]["signal"] == "BUY"
    assert "tcbr_data_issues" in result["policy_verdict"]["reason_codes"]


@pytest.mark.asyncio
async def test_orchestrator_emits_decision_ready_with_tcbr_data_issues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agent.core.mcp_orchestrator import MCPOrchestrator
    from agent.events.schemas import DecisionReadyEvent, ModelPredictionRequestEvent

    published: list = []

    async def _capture(event) -> None:
        published.append(event)

    monkeypatch.setattr("agent.core.mcp_orchestrator.event_bus.publish", _capture)

    orchestrator = MCPOrchestrator()
    orchestrator._initialized = True

    orchestrator.process_prediction_request = AsyncMock(
        return_value={
            "symbol": "BTCUSD",
            "timestamp": datetime.now(timezone.utc),
            "error": None,
            "market_context": {
                "decision_path": TCBR_DECISION_PATH,
                "data_issues": ["stale_5m"],
                "algo_score": 80.0,
                "algo_signal_validated": True,
                "closed_bar_index": 1,
            },
            "reasoning": {
                "chain_id": "tc-test-1",
                "steps": [],
                "conclusion": "test",
                "final_confidence": 0.8,
                "signal_strength": 0.8,
            },
            "decision": {"signal": "BUY", "confidence": 0.8, "position_size": 0.0},
            "policy_verdict": {
                "signal": "BUY",
                "confidence": 0.8,
                "position_size": 0.0,
                "reason_codes": ["trend_consolidation_qualified", "tcbr_data_issues"],
                "adopted_ml_candidate": False,
            },
            "trading_decision": {"decision_id": "tc-test-1", "valid": True, "score": 80.0},
            "model_predictions": [],
        }
    )

    event = ModelPredictionRequestEvent(
        source="test",
        payload={"symbol": "BTCUSD", "context": {}},
    )
    await orchestrator._handle_prediction_request(event)

    decision_events = [e for e in published if isinstance(e, DecisionReadyEvent)]
    assert len(decision_events) == 1
    assert decision_events[0].payload["signal"] == "BUY"