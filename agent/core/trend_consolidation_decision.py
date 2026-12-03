"""Live trend-consolidation breakout and retest decisions.

Orders stay blocked unless ``ALGORITHMIC_ORDERS_ENABLED`` is true. The shared
execution engine authorizes placement after risk checks.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Dict, Mapping

import structlog

from agent.core.algorithmic_decision import load_algorithmic_frames
from agent.events.schemas import PolicyVerdict
from research.swinging.contract import RESOLUTIONS
from research.swinging.trend_consolidation_live import evaluate_trend_consolidation
from research.swinging.trend_consolidation_params import TCBR_DECISION_PATH, resolve_params

logger = structlog.get_logger()


def _reason_codes(trading_decision: Mapping[str, Any], watch_state: str) -> list[str]:
    reasons = list(trading_decision.get("reasons") or [])
    if trading_decision.get("valid"):
        reasons.append("trend_consolidation_qualified")
    elif str(trading_decision.get("signal") or "HOLD") == "HOLD":
        reasons.append(watch_state.lower())
    invalidation = trading_decision.get("invalidation")
    if isinstance(invalidation, list):
        for item in invalidation:
            text = str(item).strip()
            if text and text not in reasons:
                reasons.append(text)
    return reasons


async def evaluate_trend_consolidation_prediction(
    *,
    symbol: str,
    context: Dict[str, Any] | None,
    delta_client: Any,
    t0: float,
) -> Dict[str, Any]:
    """Run the TC-BR state machine on the latest closed multi-timeframe bars.

    Args:
        symbol: Trading symbol.
        context: Optional ``algo_frames`` override and ``as_of`` clock.
        delta_client: Unused. Kept for orchestrator call-shape parity.
        t0: ``perf_counter`` timestamp from the orchestrator.

    Returns:
        Orchestrator-shaped payload with ``trading_decision`` and policy verdict.
    """
    _ = delta_client
    context = context or {}
    issues: tuple[str, ...] = ()
    try:
        supplied = context.get("algo_frames")
        if isinstance(supplied, Mapping) and all(name in supplied for name in RESOLUTIONS):
            frames = {name: supplied[name] for name in RESOLUTIONS}
        else:
            frames = await load_algorithmic_frames(symbol)
        as_of = context.get("as_of") or datetime.now(timezone.utc)
        params = context.get("tcbr_params")
        live = evaluate_trend_consolidation(
            frames,
            as_of=as_of,
            symbol=symbol,
            params=params if params is not None else resolve_params(),
        )
        trading_decision = live.trading_decision
        issues = live.data_issues
    except Exception as exc:
        logger.error(
            "trend_consolidation_decision_failed",
            symbol=symbol,
            error=str(exc),
            exc_info=True,
        )
        return {
            "symbol": symbol,
            "timestamp": datetime.now(timezone.utc),
            "error": str(exc),
            "error_code": "TREND_CONSOLIDATION_FAILED",
            "decision": {"signal": "HOLD", "confidence": 0.0, "position_size": 0.0},
        }

    signal = str(trading_decision.get("signal") or "HOLD")
    score = float(trading_decision.get("score") or 0.0)
    confidence = float(trading_decision.get("confidence") or 0.0)
    reasons = _reason_codes(trading_decision, live.watch_state)
    risk = trading_decision.get("risk") if isinstance(trading_decision.get("risk"), dict) else {}
    entry = trading_decision.get("entry")
    execution_plan = {
        "atr_14": None,
        "stop_loss": risk.get("stop_loss"),
        "take_profit": risk.get("take_profit"),
        "entry": entry,
        "sl_tp_source": "trend_consolidation",
    }
    market_context = {
        "decision_path": TCBR_DECISION_PATH,
        "algo_score": score,
        "algo_quality": trading_decision.get("score_bucket"),
        "algo_components": trading_decision.get("score_breakdown") or {},
        "invalidation": trading_decision.get("invalidation"),
        "algo_signal_validated": bool(trading_decision.get("valid")),
        "tcbr_state": live.watch_state,
        "tcbr_setup_id": trading_decision.get("setup_id"),
        "candle_timestamp": trading_decision.get("candle_timestamp"),
        "timeframes": trading_decision.get("market_context"),
        "decision_id": trading_decision.get("decision_id"),
        "support_zones": trading_decision.get("support_zones") or [],
        "resistance_zones": trading_decision.get("resistance_zones") or [],
        "active_patterns": trading_decision.get("active_patterns") or [],
        "execution_plan": execution_plan,
        "data_issues": list(issues),
        "tcbr_diag": dict(trading_decision.get("tcbr_diag") or {}),
    }
    if issues:
        reasons.append("tcbr_data_issues")
    conclusion = (
        f"trend_consolidation {live.watch_state} "
        f"signal={signal} score={score:.1f} "
        f"valid={bool(trading_decision.get('valid'))}"
    )
    verdict = PolicyVerdict(
        signal=signal,
        confidence=confidence,
        position_size=0.0,
        reason_codes=reasons,
        adopted_ml_candidate=False,
    )
    result = {
        "symbol": symbol,
        "timestamp": datetime.now(timezone.utc),
        # Non-fatal feed warnings live in market_context.data_issues only.
        "error": None,
        "model_predictions": [],
        "market_context": market_context,
        "reasoning": {
            "chain_id": trading_decision.get("decision_id"),
            "steps": [
                {
                    "step": "trend_consolidation_live",
                    "score": score,
                    "watch_state": live.watch_state,
                    "valid": trading_decision.get("valid"),
                    "decision_id": trading_decision.get("decision_id"),
                }
            ],
            "conclusion": conclusion,
            "final_confidence": confidence,
            "signal_strength": confidence,
        },
        "decision": {
            "signal": signal,
            "position_size": 0.0,
            "confidence": confidence,
            "reasoning": conclusion,
            "policy_reason_codes": list(verdict.reason_codes),
        },
        "policy_verdict": verdict.model_dump(mode="json"),
        "trading_decision": trading_decision,
        "inference_latency_ms": (time.perf_counter() - t0) * 1000.0,
    }
    diag = market_context["tcbr_diag"]
    logger.info(
        "trend_consolidation_decision_complete",
        symbol=symbol,
        signal=signal,
        decision_id=trading_decision.get("decision_id"),
        score=score,
        watch_state=live.watch_state,
        valid=trading_decision.get("valid"),
        decision_path=TCBR_DECISION_PATH,
        trend_state=diag.get("trend_state"),
        aligned=diag.get("aligned"),
        strength=diag.get("strength"),
        structural_bias=diag.get("structural_bias"),
        last_bos_bars=diag.get("last_bos_bars"),
        h4_misses=diag.get("h4_misses"),
        h1_misses=diag.get("h1_misses"),
        h1_misses_if_4h=diag.get("h1_misses_if_4h"),
        data_issues=list(issues),
    )
    return result