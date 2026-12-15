"""
Agent Event Subscriber - Bridges Redis Streams to WebSocket.

Subscribes to agent events from Redis Streams and broadcasts them to
frontend clients via WebSocket.
"""

import json
import asyncio
import time
import random
from typing import Dict, Any, Optional
from datetime import datetime, timezone
import structlog
from redis.asyncio import Redis
from redis.exceptions import ResponseError, BusyLoadingError, ConnectionError, TimeoutError

from backend.core.redis import get_redis
from backend.api.websocket.unified_manager import unified_websocket_manager
from backend.core.logging import log_error_with_context
from backend.services.trade_persistence_service import trade_persistence_service
from backend.core.websocket_messages import (
    create_signal_update, create_portfolio_update, create_trade_update,
    create_market_update, create_agent_state_update, create_model_update
)
from decimal import Decimal

from backend.core.enums import SignalType
from backend.services.fx_rate_service import update_usdinr_rate
from backend.core.config import settings as backend_settings
from backend.utils.futures_contract import unrealized_pnl_usd

logger = structlog.get_logger()


def _jacksparrow_ws_fields_from_predictions(
    model_predictions: Any,
    reasoning_chain: Any,
) -> Dict[str, Any]:
    """JackSparrow v43 fields for WebSocket signal payloads."""
    out: Dict[str, Any] = {}
    preds = model_predictions
    if preds is None and isinstance(reasoning_chain, dict):
        preds = reasoning_chain.get("model_predictions")
    if not isinstance(preds, list):
        return out
    best: Optional[tuple] = None
    best_score = -1.0
    for p in preds:
        if not isinstance(p, dict):
            continue
        ctx = p.get("context") or {}
        if not isinstance(ctx, dict) or ctx.get("format") not in (
            "jacksparrow_v43",
            "jacksparrow_ic_rule_based",
            "jacksparrow_transformer_btcusd_per_tf",
            "jacksparrow_transformer_btcusd_mtf",
        ):
            continue
        try:
            tanh_score = float(p.get("prediction", 0.0))
        except (TypeError, ValueError):
            tanh_score = 0.0
        pe_raw = ctx.get("path_edge")
        if pe_raw is None and ctx.get("format") in (
            "jacksparrow_transformer_btcusd_per_tf",
            "jacksparrow_transformer_btcusd_mtf",
        ):
            preds = ctx.get("transformer_continuous_preds")
            if isinstance(preds, dict):
                mfe = preds.get("mfe")
                mae = preds.get("mae")
                if mfe is not None and mae is not None:
                    pe_raw = float(mfe) - float(mae)
        er_raw = ctx.get("expected_return")
        try:
            pe_f = float(pe_raw) if pe_raw is not None else None
        except (TypeError, ValueError):
            pe_f = None
        try:
            er_f = float(er_raw) if er_raw is not None else None
        except (TypeError, ValueError):
            er_f = None
        rank = abs(pe_f) if pe_f is not None else (abs(er_f) if er_f is not None else abs(tanh_score))
        if rank >= best_score:
            best_score = rank
            best = (tanh_score, pe_f, er_f, ctx)
    if not best:
        return out
    tanh_score, pe_f, er_f, ctx = best
    # Legacy MCP field: tanh-compressed score (avoid using as primary economic signal)
    out["edge"] = tanh_score
    out["mcp_tanh_prediction"] = tanh_score
    if pe_f is not None:
        out["path_edge"] = pe_f
    elif ctx.get("path_edge") is not None:
        try:
            out["path_edge"] = float(ctx["path_edge"])
        except (TypeError, ValueError):
            pass
    if er_f is not None:
        out["expected_return"] = er_f
    thr = ctx.get("threshold")
    if thr is not None:
        try:
            out["threshold"] = float(thr)
        except (TypeError, ValueError):
            pass
    if ctx.get("regime") is not None:
        out["regime"] = ctx.get("regime")
    return out


def _v43_gate_reject_from_context(reasoning_chain: Any, market_context: Any) -> Optional[str]:
    if isinstance(market_context, dict):
        rj = market_context.get("v43_gate_reject")
        if rj:
            return str(rj)
    if not isinstance(reasoning_chain, dict):
        return None
    mc = reasoning_chain.get("market_context")
    if isinstance(mc, dict):
        rj = mc.get("v43_gate_reject")
        if rj:
            return str(rj)
    return None


# Transformer-MTF fields forwarded onto WS signal payloads (v0.2 gating UI).
_TRANSFORMER_PLAN_SCALAR_KEYS = (
    "long_edge",
    "short_edge",
    "winning_edge",
    "primary_tf",
    "transformer_vol_regime",
    "decision_path",
)
_TRANSFORMER_PLAN_OBJECT_KEYS = (
    "execution_plan",
    "multi_tf_predictions",
    "cross_tf_summary",
    "horizon_forecast",
    "tf_fusion_weights",
)
_MARKET_CONTEXT_EXCERPT_KEYS = (
    "trade_score",
    "strategy_candidate",
    "ml_validation",
    "market_structure",
    "execution_plan",
    "long_edge",
    "short_edge",
    "winning_edge",
    "primary_tf",
    "transformer_vol_regime",
    "decision_path",
    "tcp",
    "multi_tf_predictions",
    "cross_tf_summary",
    "horizon_forecast",
    "tf_fusion_weights",
    "path_edge",
    "threshold",
)


def _transformer_plan_ws_fields(market_context: Any) -> Dict[str, Any]:
    """Copy execution_plan + MTF stance fields from market_context onto the WS signal."""
    out: Dict[str, Any] = {}
    if not isinstance(market_context, dict):
        return out
    for key in _TRANSFORMER_PLAN_SCALAR_KEYS:
        value = market_context.get(key)
        if value is not None:
            out[key] = value
    for key in _TRANSFORMER_PLAN_OBJECT_KEYS:
        value = market_context.get(key)
        if value is not None:
            out[key] = value
    # Prefer top-level plan edges when execution_plan carries them but mctx omits.
    plan = market_context.get("execution_plan")
    if isinstance(plan, dict):
        out.setdefault("execution_plan", plan)
        for key in ("long_edge", "short_edge", "winning_edge", "primary_tf"):
            if key not in out and plan.get(key) is not None:
                out[key] = plan.get(key)
    return out


def algorithmic_signal_fields(payload: Any, market_context: Any) -> Dict[str, Any]:
    """Attach the shared decision so the dashboard can render an algorithmic verdict.

    A payload that already carries ``trading_decision`` is forwarded unchanged.
    Older events are rebuilt from market-context fields, with position size left
    at zero and execution left unauthorized.

    Args:
        payload: Decision-ready event payload.
        market_context: Reasoning market context, which may hold the score.

    Returns:
        A signal fragment containing ``trading_decision``, or an empty dict.
    """
    source = payload if isinstance(payload, dict) else {}
    existing = source.get("trading_decision")
    if isinstance(existing, dict) and existing.get("decision_path"):
        return {"trading_decision": existing}
    context = market_context if isinstance(market_context, dict) else {}
    path = context.get("decision_path")
    has_algo = any(
        context.get(key) is not None
        for key in ("algo_score", "timeframes", "invalidation", "decision_id")
    )
    if path not in ("algorithmic", "trend_consolidation") and not has_algo:
        return {}
    invalidation = context.get("invalidation")
    if isinstance(invalidation, list):
        reasons = [str(item) for item in invalidation if str(item)]
    else:
        text = str(invalidation or "")
        reasons = [] if not text or text == "below_threshold" else [text]
    plan = context.get("execution_plan")
    plan = plan if isinstance(plan, dict) else {}
    frames = context.get("timeframes")
    frames = frames if isinstance(frames, dict) else {}
    components = context.get("algo_components")
    components = components if isinstance(components, dict) else {}
    signal = str(source.get("signal") or "HOLD")
    directional = signal in {"BUY", "SELL", "STRONG_BUY", "STRONG_SELL"}
    tcp_raw = context.get("tcp")
    tcp = tcp_raw if isinstance(tcp_raw, dict) else None
    tcp_state = None
    if tcp is not None:
        tcp_state = tcp.get("state")
    trading_decision: Dict[str, Any] = {
        "decision_id": context.get("decision_id"),
        "decision_path": path or "algorithmic",
        "symbol": source.get("symbol") or "",
        "signal": signal,
        "confidence": source.get("confidence"),
        "score": context.get("algo_score"),
        "candle_timestamp": context.get("candle_timestamp"),
        "market_context": frames,
        "risk": {
            "stop_loss": plan.get("stop_loss"),
            "take_profit": plan.get("take_profit"),
            "position_size": 0.0,
        },
        "entry": plan.get("entry"),
        "support_zones": context.get("support_zones")
        if isinstance(context.get("support_zones"), list)
        else [],
        "resistance_zones": context.get("resistance_zones")
        if isinstance(context.get("resistance_zones"), list)
        else [],
        "active_patterns": context.get("active_patterns")
        if isinstance(context.get("active_patterns"), list)
        else [],
        "valid": directional and not reasons,
        "reasons": [],
        "invalidation": reasons,
        "execution_authorized": False,
        "score_breakdown": components,
    }
    if tcp is not None:
        trading_decision["tcp"] = tcp
        dash = tcp.get("dashboard")
        if isinstance(dash, dict) and isinstance(dash.get("explanation"), dict):
            trading_decision["decision_explanation"] = dash["explanation"]
    if tcp_state:
        trading_decision["state"] = tcp_state
    return {"trading_decision": trading_decision}


def _market_context_excerpt(market_context: Any) -> Dict[str, Any]:
    """Compact market_context subset for REST /signal/latest hydration."""
    excerpt: Dict[str, Any] = {}
    if not isinstance(market_context, dict):
        return excerpt
    for key in _MARKET_CONTEXT_EXCERPT_KEYS:
        value = market_context.get(key)
        if value is not None:
            excerpt[key] = value
    return excerpt


async def _cache_last_signal_redis(symbol: str, signal_data: Dict[str, Any]) -> None:
    """Persist latest broadcast signal for REST hydration on dashboard connect."""
    try:
        r = await get_redis(required=False)
        if not r:
            return
        key = f"jacksparrow:last_signal:{symbol}"
        await r.set(key, json.dumps(signal_data, default=str), ex=3600)
    except Exception as e:
        logger.warning("last_signal_redis_cache_failed", error=str(e), symbol=symbol)


async def _append_signal_edge_history_redis(symbol: str, signal_data: Dict[str, Any]) -> None:
    if signal_data.get("edge") is None:
        return
    try:
        r = await get_redis(required=False)
        if not r:
            return
        key = f"jacksparrow:v43:signal_history:{symbol}"
        entry = json.dumps(
            {
                "ts": signal_data.get("timestamp"),
                "edge": signal_data["edge"],
                "mcp_tanh_prediction": signal_data.get("mcp_tanh_prediction"),
                "path_edge": signal_data.get("path_edge"),
                "expected_return": signal_data.get("expected_return"),
                "signal": signal_data.get("signal"),
                "regime": signal_data.get("regime"),
            },
            default=str,
        )
        await r.lpush(key, entry)
        await r.ltrim(key, 0, 199)
    except Exception as e:
        logger.warning(
            "signal_audit_redis_push_failed",
            error=str(e),
        )


def _model_consensus_row(
    model_name: str,
    signal_value: Any,
    pred_confidence: float,
    prediction_value: Any,
    pred: Dict[str, Any],
) -> Dict[str, Any]:
    row: Dict[str, Any] = {
        "model_name": model_name,
        "signal": signal_value,
        "confidence": pred_confidence,
        "prediction": prediction_value,
    }
    pctx = pred.get("context") or {}
    if isinstance(pctx, dict) and pctx.get("format") in (
        "jacksparrow_v43",
        "jacksparrow_ic_rule_based",
        "jacksparrow_transformer_btcusd_per_tf",
    ):
        pe = pctx.get("path_edge")
        if pe is not None:
            try:
                row["path_edge"] = float(pe)
            except (TypeError, ValueError):
                pass
        er = pctx.get("expected_return")
        if er is not None:
            try:
                row["expected_return"] = float(er)
            except (TypeError, ValueError):
                pass
        if pctx.get("threshold") is not None:
            try:
                row["threshold"] = float(pctx["threshold"])
            except (TypeError, ValueError):
                pass
        if pctx.get("regime") is not None:
            row["regime"] = pctx.get("regime")
        row["edge"] = prediction_value
        row["mcp_tanh_prediction"] = prediction_value
    return row


def _map_consensus_signal_to_string(value: Any) -> str:
    """Map numeric consensus_signal (-1 to +1) to discrete SignalType string.
    
    Frontend expects signal as string (STRONG_BUY, BUY, HOLD, etc.), not numeric.
    """
    if isinstance(value, str) and SignalType.is_valid(value):
        return value
    if not isinstance(value, (int, float)):
        return "HOLD"
    pred_value = float(value)
    if abs(pred_value) < 0.2:
        return "HOLD"
    if pred_value > 0.6:
        return "STRONG_BUY"
    if pred_value > 0.2:
        return "BUY"
    if pred_value < -0.6:
        return "STRONG_SELL"
    return "SELL"


def _normalize_model_prediction_complete_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Unify legacy registry payloads with orchestrator result dict (mcp_orchestrator).

    Orchestrator uses model_predictions / models.predictions and nests consensus
    under models; registry uses top-level predictions + consensus_*.
    """
    models_section = payload.get("models")
    if not isinstance(models_section, dict):
        models_section = {}

    predictions = payload.get("predictions")
    if predictions is None:
        predictions = payload.get("model_predictions")
    if predictions is None:
        predictions = models_section.get("predictions")
    if not isinstance(predictions, list):
        predictions = []

    consensus_signal = payload.get("consensus_signal")
    if consensus_signal is None:
        consensus_signal = models_section.get("consensus_prediction")

    consensus_confidence = payload.get("consensus_confidence")
    if consensus_confidence is None:
        consensus_confidence = models_section.get("consensus_confidence")

    market_context = payload.get("market_context")
    if isinstance(market_context, dict):
        if consensus_signal is None:
            consensus_signal = market_context.get("consensus_signal")
        if consensus_confidence is None:
            consensus_confidence = market_context.get("consensus_confidence")

    if consensus_signal is None:
        consensus_signal = 0.0
    if consensus_confidence is None:
        consensus_confidence = 0.0

    symbol = payload.get("symbol", "BTCUSD")
    out: Dict[str, Any] = {
        "symbol": symbol,
        "predictions": predictions,
        "consensus_signal": consensus_signal,
        "consensus_confidence": float(consensus_confidence),
    }
    ts = payload.get("timestamp")
    if ts is not None:
        out["timestamp"] = ts
    for key in ("inference_latency_ms", "inference_source", "inference_mode", "model_version"):
        if key in payload and payload[key] is not None:
            out[key] = payload[key]
    return out


class AgentEventSubscriber:
    """Subscribes to agent events and broadcasts via WebSocket."""

    def __init__(
        self,
        stream_name: str = "trading_agent_events",
        consumer_group: str = "backend_websocket_bridge"
    ):
        """Initialize agent event subscriber.
        
        Args:
            stream_name: Redis stream name to subscribe to
            consumer_group: Consumer group name for Redis Streams
        """
        self.stream_name = stream_name
        self.consumer_group = consumer_group
        self.consumer_name = f"backend_ws_bridge_{id(self)}"
        self.running = False
        self._consuming_task: Optional[asyncio.Task] = None
        self._redis_client: Optional[Redis] = None
        self._consume_retry_count: int = 0
        self._portfolio_update_lock = asyncio.Lock()  # Lock for portfolio updates to prevent race conditions
        self._processed_events: set = set()  # Track processed event IDs for deduplication

    def _next_retry_delay(self) -> float:
        """Exponential backoff with jitter for stream consume retries."""
        self._consume_retry_count += 1
        base = min(8.0, 0.5 * (2 ** min(self._consume_retry_count, 5)))
        return base + random.uniform(0.0, 0.4)

    async def initialize(self):
        """Initialize Redis consumer group."""
        try:
            redis = await get_redis()
            if redis is None:
                logger.warning(
                    "agent_event_subscriber_redis_unavailable",
                    service="backend",
                    message="Redis unavailable, event subscription disabled"
                )
                return

            self._redis_client = redis

            # Create consumer group (ignore if already exists)
            try:
                await redis.xgroup_create(
                    name=self.stream_name,
                    groupname=self.consumer_group,
                    id="0",  # Start from beginning
                    mkstream=True  # Create stream if it doesn't exist
                )
                logger.info(
                    "agent_event_subscriber_consumer_group_created",
                    service="backend",
                    stream=self.stream_name,
                    group=self.consumer_group
                )
            except ResponseError as e:
                # Consumer group already exists, which is fine
                if "BUSYGROUP" not in str(e):
                    raise
                logger.debug(
                    "agent_event_subscriber_consumer_group_exists",
                    service="backend",
                    stream=self.stream_name,
                    group=self.consumer_group
                )

        except Exception as e:
            log_error_with_context(
                "agent_event_subscriber_initialize_error",
                error=e,
                component="agent_event_subscriber",
                stream=self.stream_name,
                group=self.consumer_group
            )
            # Don't raise - allow graceful degradation

    async def start(self):
        """Start consuming events from Redis Stream."""
        if self.running:
            logger.warning(
                "agent_event_subscriber_already_running",
                service="backend"
            )
            return

        if self._redis_client is None:
            redis_client = await get_redis()
            if redis_client is None:
                logger.warning(
                    "agent_event_subscriber_start_redis_unavailable",
                    service="backend",
                    message="Cannot start: Redis unavailable"
                )
                return
            self._redis_client = redis_client

        self.running = True
        self._consuming_task = asyncio.create_task(self._consume_loop())
        logger.info(
            "agent_event_subscriber_started",
            service="backend",
            stream=self.stream_name,
            consumer_group=self.consumer_group,
            consumer_name=self.consumer_name
        )

    async def stop(self):
        """Stop consuming events."""
        if not self.running:
            return

        self.running = False

        if self._consuming_task:
            self._consuming_task.cancel()
            try:
                await self._consuming_task
            except asyncio.CancelledError:
                pass

        logger.info(
            "agent_event_subscriber_stopped",
            service="backend",
            stream=self.stream_name
        )

    async def _consume_loop(self):
        """Main loop to read from Redis stream."""
        while self.running:
            try:
                if self._redis_client is None:
                    self._redis_client = await get_redis()
                    if self._redis_client is None:
                        await asyncio.sleep(1)
                        continue
                    self._consume_retry_count = 0
                    continue

                # Read pending messages first (in case of reconnection)
                pending = await self._redis_client.xpending_range(
                    name=self.stream_name,
                    groupname=self.consumer_group,
                    consumername=self.consumer_name,
                    min="-",
                    max="+",
                    count=10
                )

                # Process pending messages
                for msg in pending:
                    message_id = msg["message_id"]
                    try:
                        messages = await self._redis_client.xclaim(
                            name=self.stream_name,
                            groupname=self.consumer_group,
                            consumername=self.consumer_name,
                            min_idle_time=60000,  # 60 seconds
                            message_ids=[message_id]
                        )
                        for msg_id, msg_data in messages:
                            await self._process_message(msg_id, msg_data)
                    except Exception as e:
                        logger.warning(
                            "agent_event_subscriber_pending_message_error",
                            service="backend",
                            message_id=message_id,
                            error=str(e)
                        )

                # Read new messages from stream
                messages = await self._redis_client.xreadgroup(
                    groupname=self.consumer_group,
                    consumername=self.consumer_name,
                    streams={self.stream_name: ">"},  # Read new messages
                    count=10,  # Batch size
                    block=1000  # Block for 1 second
                )

                for stream_name, stream_messages in messages:
                    for message_id, message_data in stream_messages:
                        await self._process_message(message_id, message_data)
                # Successful poll cycle - reset retry backoff.
                self._consume_retry_count = 0

            except asyncio.CancelledError:
                logger.info(
                    "agent_event_subscriber_consume_loop_cancelled",
                    service="backend"
                )
                raise
            except BusyLoadingError as e:
                delay = self._next_retry_delay()
                logger.warning(
                    "agent_event_subscriber_redis_busy_loading",
                    service="backend",
                    stream=self.stream_name,
                    retry_delay_s=round(delay, 2),
                    error=str(e),
                    message="Redis is loading dataset in memory; waiting before retry",
                )
                await asyncio.sleep(delay)
            except (ConnectionError, TimeoutError) as e:
                delay = self._next_retry_delay()
                logger.warning(
                    "agent_event_subscriber_redis_connection_retry",
                    service="backend",
                    stream=self.stream_name,
                    retry_delay_s=round(delay, 2),
                    error=str(e),
                    message="Redis connection issue while consuming stream; reconnecting",
                )
                self._redis_client = await get_redis()
                await asyncio.sleep(delay)
            except Exception as e:
                delay = self._next_retry_delay()
                log_error_with_context(
                    "agent_event_subscriber_consume_loop_error",
                    error=e,
                    component="agent_event_subscriber",
                    stream=self.stream_name
                )
                await asyncio.sleep(delay)

    async def _process_message(self, message_id: str, message_data: Dict[str, bytes]):
        """Process a single message from the stream.
        
        Args:
            message_id: Message ID from Redis stream
            message_data: Raw message data from stream
        """
        try:
            # Decode message data
            decoded_data = {}
            for key, value in message_data.items():
                if isinstance(value, bytes):
                    decoded_data[key.decode("utf-8")] = value.decode("utf-8")
                else:
                    decoded_data[key] = value

            # Deserialize event JSON
            if "data" in decoded_data:
                event_dict = json.loads(decoded_data["data"])
            elif len(decoded_data) == 1:
                # If only one field, it's likely the serialized event
                first_key = list(decoded_data.keys())[0]
                event_dict = json.loads(decoded_data[first_key])
            else:
                # Use decoded_data directly
                event_dict = decoded_data

            # Extract event type
            event_type = event_dict.get("event_type")
            payload = event_dict.get("payload", {})
            
            # Log event receipt for debugging
            logger.debug(
                "agent_event_subscriber_event_received",
                service="backend",
                event_type=event_type,
                message_id=message_id
            )

            if not event_type:
                logger.warning(
                    "agent_event_subscriber_missing_event_type",
                    service="backend",
                    message_id=message_id
                )
                return

            # Dispatch to appropriate handler
            await self._handle_event(event_type, payload, event_dict)

            # Acknowledge message
            if self._redis_client:
                await self._redis_client.xack(
                    self.stream_name,
                    self.consumer_group,
                    message_id
                )

        except json.JSONDecodeError as e:
            logger.error(
                "agent_event_subscriber_json_decode_error",
                service="backend",
                message_id=message_id,
                error=str(e)
            )
        except Exception as e:
            log_error_with_context(
                "agent_event_subscriber_process_message_error",
                error=e,
                component="agent_event_subscriber",
                message_id=message_id
            )

    async def _handle_event(self, event_type: str, payload: Dict[str, Any], event_dict: Optional[Dict[str, Any]] = None):
        """Handle different event types with deduplication.
        
        Args:
            event_type: Type of event
            payload: Event payload
            event_dict: Full event dictionary (event_id/correlation_id at top level, not in payload)
        """
        # Extract event ID for deduplication - agent places event_id at top level, not in payload
        event_dict = event_dict or {}
        event_id = (
            event_dict.get("event_id")
            or event_dict.get("correlation_id")
            or payload.get("event_id")
            or payload.get("correlation_id")
        )
        
        # Check if event was already processed (deduplication)
        if event_id:
            # Use Redis SET to track processed events with TTL (5 minutes)
            redis = await get_redis()
            if redis:
                try:
                    # Check if event ID exists in processed events set
                    key = f"processed_event:{event_id}"
                    exists = await redis.exists(key)
                    if exists:
                        logger.debug(
                            "agent_event_subscriber_duplicate_event_skipped",
                            service="backend",
                            event_id=event_id,
                            event_type=event_type,
                            message="Event already processed, skipping duplicate"
                        )
                        return
                    
                    # Mark event as processed with 5 minute TTL
                    await redis.setex(key, 300, "1")
                except Exception as e:
                    # If Redis check fails, log but continue processing
                    logger.warning(
                        "agent_event_subscriber_dedup_check_failed",
                        service="backend",
                        event_id=event_id,
                        error=str(e),
                        message="Continuing with event processing despite deduplication check failure"
                    )
        
        try:
            # Log event processing for debugging
            logger.debug(
                "agent_event_subscriber_processing_event",
                service="backend",
                event_type=event_type,
                event_id=event_id or 'unknown',
                payload_keys=list(payload.keys()) if isinstance(payload, dict) else 'non-dict'
            )

            # Consolidated event routing - reduced from 8 handlers to 3 core handlers
            if event_type in ["decision_ready", "order_fill", "position_closed"]:
                await self._handle_trading_event(event_type, payload)
            elif event_type == "state_transition":
                await self._handle_system_event(event_type, payload)
            elif event_type in ["model_prediction_complete", "reasoning_complete", "market_tick"]:
                await self._handle_data_event(event_type, payload)
            else:
                # Some low-level events are expected but intentionally ignored by the backend bridge.
                # Log them at debug level to avoid noisy warnings while retaining observability.
                known_ignored_events = {
                    "candle_closed",
                    "feature_request",
                    "feature_computed",
                    "model_prediction_request",
                    "model_prediction",
                    "reasoning_request",
                    "price_fluctuation",
                    "risk_approved",
                    "evidence_ready",
                }
                if event_type in known_ignored_events:
                    logger.debug(
                        "agent_event_subscriber_ignored_event_type",
                        service="backend",
                        event_type=event_type,
                        event_id=event_id or 'unknown',
                        message="Ignoring low-level agent event type"
                    )
                else:
                    logger.warning(
                        "agent_event_subscriber_unknown_event_type",
                        service="backend",
                        event_type=event_type,
                        event_id=event_id or 'unknown',
                        message="Received unknown event type, ignoring"
                    )
            # Add more event handlers as needed

        except Exception as e:
            log_error_with_context(
                "agent_event_subscriber_handle_event_error",
                error=e,
                component="agent_event_subscriber",
                event_type=event_type,
                event_id=event_id
            )

    # Consolidated Event Handlers - Reduced from 8 individual handlers to 3

    async def _handle_order_fill(self, payload: Dict[str, Any]):
        """Handle OrderFillEvent - persist to DB and broadcast to frontend.
        
        Args:
            payload: OrderFillEvent payload (order_id, trade_id, symbol, side, quantity, fill_price, timestamp)
        """
        try:
            order_id = payload.get("order_id", "")
            trade_id = payload.get("trade_id", "")
            symbol = payload.get("symbol", "")
            side = payload.get("side", "")
            quantity = payload.get("quantity", 0.0)
            fill_price = payload.get("fill_price", 0.0)
            timestamp = payload.get("timestamp")
            
            logger.info(
                "agent_event_subscriber_order_fill_received",
                service="backend",
                order_id=order_id,
                trade_id=trade_id,
                symbol=symbol,
                side=side,
                quantity=quantity,
                fill_price=fill_price,
                message="AgentEventSubscriber received OrderFillEvent - starting persistence"
            )
            
            # Validate inputs
            if not trade_id:
                logger.error(
                    "agent_event_subscriber_missing_trade_id",
                    order_id=order_id,
                    symbol=symbol,
                    message="Trade ID is missing - cannot persist trade"
                )
                return
            
            if not symbol:
                logger.error(
                    "agent_event_subscriber_missing_symbol",
                    order_id=order_id,
                    trade_id=trade_id,
                    message="Symbol is missing - cannot persist trade"
                )
                return
            
            if quantity <= 0:
                logger.error(
                    "agent_event_subscriber_invalid_quantity",
                    order_id=order_id,
                    trade_id=trade_id,
                    symbol=symbol,
                    quantity=quantity,
                    message="Quantity is zero or negative - cannot persist trade"
                )
                return
            
            if fill_price <= 0:
                logger.error(
                    "agent_event_subscriber_invalid_fill_price",
                    order_id=order_id,
                    trade_id=trade_id,
                    symbol=symbol,
                    fill_price=fill_price,
                    message="Fill price is zero or negative - cannot persist trade"
                )
                return
            
            # Convert timestamp to datetime if it's a string
            if isinstance(timestamp, str):
                try:
                    timestamp = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
                except Exception:
                    timestamp = datetime.now(timezone.utc)
            elif not isinstance(timestamp, datetime):
                timestamp = datetime.now(timezone.utc)

            # Initialize position_id variable for use after try block
            position_id = None
            
            # Persist trade and position to database
            try:
                logger.info(
                    "agent_event_subscriber_persisting_trade",
                    service="backend",
                    trade_id=trade_id,
                    symbol=symbol,
                    side=side,
                    quantity=quantity,
                    fill_price=fill_price,
                    message="Calling trade_persistence_service.create_trade_and_position"
                )
                # Use stop loss and take profit from event payload (actual values used during execution)
                stop_loss = payload.get("stop_loss")
                take_profit = payload.get("take_profit")
                
                # Fallback to config-based calculation if not provided (shouldn't happen in normal flow)
                if stop_loss is None or take_profit is None:
                    from backend.core.config import settings
                    stop_loss_pct = settings.stop_loss_percentage
                    take_profit_pct = settings.take_profit_percentage
                    
                    if side.upper() == "BUY":
                        stop_loss = fill_price * (1 - stop_loss_pct) if stop_loss_pct else None
                        take_profit = fill_price * (1 + take_profit_pct) if take_profit_pct else None
                    else:  # SELL
                        stop_loss = fill_price * (1 + stop_loss_pct) if stop_loss_pct else None
                        take_profit = fill_price * (1 - take_profit_pct) if take_profit_pct else None
                
                persistence_result = await trade_persistence_service.create_trade_and_position(
                    trade_id=trade_id,
                    symbol=symbol,
                    side=side,
                    quantity=quantity,
                    fill_price=fill_price,
                    order_type="MARKET",
                    reasoning_chain_id=None,  # Could be enhanced to include this
                    model_predictions=None,  # Could be enhanced to include this
                    stop_loss=stop_loss,
                    take_profit=take_profit,
                    executed_at=timestamp
                )
                
                position_id = persistence_result.get("position_id")
                persistence_skipped = bool(persistence_result.get("skipped"))

                if persistence_skipped:
                    logger.info(
                        "trade_persistence_skipped_testnet",
                        service="backend",
                        trade_id=trade_id,
                        symbol=symbol,
                        side=side,
                        quantity=quantity,
                        fill_price=fill_price,
                        reason=persistence_result.get("reason", "testnet_exchange_ledger"),
                        message="Testnet mode: trade recorded on exchange; local DB ledger skipped",
                    )
                elif not position_id:
                    # Duplicate trade_id: create_trade_and_position skips creation and returns position_id None
                    logger.warning(
                        "agent_event_subscriber_position_not_created",
                        service="backend",
                        trade_id=trade_id,
                        symbol=symbol,
                        persistence_result=persistence_result,
                        message="Position ID missing (trade may already exist from duplicate event or prior run)"
                    )
                else:
                    logger.info(
                        "trade_persisted_to_database",
                        service="backend",
                        trade_id=trade_id,
                        position_id=position_id,
                        symbol=symbol,
                        side=side,
                        quantity=quantity,
                        fill_price=fill_price,
                        message="Trade and position successfully persisted to database"
                    )

                # Refresh portfolio snapshot (testnet uses exchange cache key)
                from backend.core.redis import delete_cache
                from backend.services.portfolio_service import portfolio_service

                await delete_cache("portfolio:testnet:summary")
                if not persistence_skipped and position_id:
                    await portfolio_service.invalidate_portfolio_cache()
                logger.debug(
                    "portfolio_cache_invalidated_after_order_fill",
                    trade_id=trade_id,
                    position_id=position_id,
                    persistence_skipped=persistence_skipped,
                )
            except Exception as persistence_error:
                # Log error but don't fail the entire handler
                log_error_with_context(
                    "trade_persistence_failed",
                    error=persistence_error,
                    component="agent_event_subscriber",
                    trade_id=trade_id,
                    symbol=symbol,
                    order_id=order_id,
                    quantity=quantity,
                    fill_price=fill_price,
                    message="Failed to persist trade and position to database"
                )

            if position_id:
                logger.debug(
                    "trade_executed_with_position_id",
                    service="backend",
                    trade_id=trade_id,
                    position_id=position_id,
                    message="Order fill persisted; recent-trades row deferred until position_closed",
                )
            else:
                logger.warning(
                    "trade_executed_without_position_id",
                    service="backend",
                    trade_id=trade_id,
                    symbol=symbol,
                    message="Position ID not available - position may not have been created",
                )

            # Entry fills are not pushed to Agent trades table (round-trip on position_closed).
            # Broadcast portfolio update after trade execution
            await self._broadcast_portfolio_update()

        except Exception as e:
            log_error_with_context(
                "agent_event_subscriber_order_fill_error",
                error=e,
                component="agent_event_subscriber"
            )

    async def _handle_position_closed(self, payload: Dict[str, Any]):
        """Handle PositionClosedEvent.
        
        Args:
            payload: PositionClosedEvent payload
        """
        try:
            position_id = payload.get("position_id", "")
            symbol = payload.get("symbol", "")
            side = payload.get("side", "")
            entry_price = payload.get("entry_price", 0.0)
            exit_price = payload.get("exit_price", 0.0)
            quantity = payload.get("quantity", 0.0)
            pnl = payload.get("pnl", 0.0)
            exit_reason = payload.get("exit_reason", "unknown")
            timestamp = payload.get("timestamp")
            
            # Convert timestamp to datetime if needed
            if isinstance(timestamp, str):
                try:
                    timestamp = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
                except Exception:
                    timestamp = datetime.now(timezone.utc)
            elif not isinstance(timestamp, datetime):
                timestamp = datetime.now(timezone.utc)
            
            # Update position in database
            try:
                close_result = await trade_persistence_service.close_position(
                    position_id=position_id,
                    exit_price=exit_price,
                    exit_reason=exit_reason,
                    pnl=pnl,
                    closed_at=timestamp,
                    symbol=symbol or None,
                    side=side or None,
                    entry_price=float(entry_price) if entry_price else None,
                    quantity=float(quantity) if quantity else None,
                )
                
                if close_result.get("success"):
                    logger.info(
                        "position_closed_in_database",
                        service="backend",
                        position_id=position_id,
                        symbol=symbol,
                        entry_price=entry_price,
                        exit_price=exit_price,
                        pnl=pnl,
                        exit_reason=exit_reason,
                        is_profit=close_result.get("is_profit"),
                        is_loss=close_result.get("is_loss")
                    )
                    
                    # Invalidate portfolio cache immediately to ensure fresh data
                    from backend.services.portfolio_service import portfolio_service
                    await portfolio_service.invalidate_portfolio_cache()
                    logger.debug(
                        "portfolio_cache_invalidated_after_position_closed",
                        position_id=position_id
                    )
                else:
                    logger.warning(
                        "position_close_failed_in_database",
                        service="backend",
                        position_id=position_id,
                        error=close_result.get("error")
                    )
            except Exception as persistence_error:
                # Log error but don't fail the entire handler
                log_error_with_context(
                    "position_close_persistence_failed",
                    error=persistence_error,
                    component="agent_event_subscriber",
                    position_id=position_id,
                    symbol=symbol
                )
            
            await self._broadcast_position_reflection(payload)
            # Only broadcast full portfolio update - avoid partial update that would
            # briefly replace portfolio with {position_closed: {...}} on frontend
            await self._broadcast_portfolio_update()

            # Agent-only Recent Trades: record round-trip and push to UI (testnet + DB modes).
            try:
                from backend.services.agent_trade_ledger_service import record_closed_trade

                closed_trade_data = await record_closed_trade(payload)
                trade_message = create_trade_update(closed_trade_data)
                await unified_websocket_manager.broadcast(trade_message, channel="data_update")
            except Exception as broadcast_error:
                logger.warning(
                    "agent_event_subscriber_closed_trade_broadcast_failed",
                    error=str(broadcast_error),
                    position_id=position_id,
                )

            try:
                from backend.services.performance_broadcast import broadcast_performance_update

                await broadcast_performance_update()
            except Exception as perf_exc:
                logger.warning(
                    "agent_event_subscriber_performance_broadcast_failed",
                    error=str(perf_exc),
                    position_id=position_id,
                )
            
        except Exception as e:
            log_error_with_context(
                "agent_event_subscriber_position_closed_error",
                error=e,
                component="agent_event_subscriber"
            )
    
    async def _handle_model_prediction_complete(self, payload: Dict[str, Any]):
        """Handle ModelPredictionCompleteEvent - broadcast to frontend.
        
        Args:
            payload: ModelPredictionCompleteEvent payload
        """
        try:
            norm = _normalize_model_prediction_complete_payload(payload)
            symbol = norm.get("symbol", "")
            predictions = norm.get("predictions", [])
            consensus_signal = norm.get("consensus_signal", 0.0)
            consensus_confidence = norm.get("consensus_confidence", 0.0)
            timestamp = norm.get("timestamp", payload.get("timestamp"))
            
            # Extract individual model reasoning from predictions
            individual_reasoning = []
            model_consensus = []
            
            if isinstance(predictions, list):
                for pred in predictions:
                    if isinstance(pred, dict):
                        model_name = pred.get("model_name", "Unknown")
                        reasoning = pred.get("reasoning", "")
                        pred_confidence = pred.get("confidence", 0.0)
                        prediction_value = pred.get("prediction", 0.0)
                        signal_value = pred.get("signal", "HOLD")
                        
                        # Normalize to 0-1 range for frontend schema consistency
                        if pred_confidence > 1.0:
                            pred_confidence = pred_confidence / 100.0
                        pred_confidence = max(0.0, min(1.0, pred_confidence))
                        
                        individual_reasoning.append({
                            "model_name": model_name,
                            "reasoning": reasoning,
                            "confidence": pred_confidence,
                            "prediction": prediction_value
                        })
                        
                        # Build model consensus entry
                        model_consensus.append(
                            _model_consensus_row(
                                model_name,
                                signal_value,
                                pred_confidence,
                                prediction_value,
                                pred,
                            )
                        )
            
            # Handle timestamp formatting - ensure 'Z' suffix for UTC
            from backend.services.time_service import time_service
            formatted_timestamp = None
            if timestamp:
                if isinstance(timestamp, datetime):
                    # Ensure UTC and add 'Z' suffix
                    if timestamp.tzinfo is None:
                        timestamp = timestamp.replace(tzinfo=timezone.utc)
                    formatted_timestamp = timestamp.isoformat().replace('+00:00', 'Z')
                    if not formatted_timestamp.endswith('Z'):
                        formatted_timestamp += 'Z'
                elif isinstance(timestamp, str):
                    # Ensure 'Z' suffix if not present
                    if not (timestamp.endswith('Z') or '+' in timestamp[-6:] or '-' in timestamp[-6:]):
                        formatted_timestamp = timestamp + 'Z'
                    else:
                        formatted_timestamp = timestamp
                else:
                    formatted_timestamp = time_service.get_time_info()["server_time"]
            else:
                formatted_timestamp = time_service.get_time_info()["server_time"]
            
            # Normalize consensus confidence to 0.0-1.0 range (NOT 0-100)
            # Frontend will handle conversion to percentage for display
            if consensus_confidence > 1.0:
                consensus_confidence = consensus_confidence / 100.0
            consensus_confidence = max(0.0, min(1.0, consensus_confidence))
            
            # Map numeric consensus_signal to discrete string for frontend Signal type
            signal_str = _map_consensus_signal_to_string(consensus_signal)
            
            # Broadcast model prediction update using simplified message format
            model_data = {
                "symbol": symbol,
                "consensus_signal": signal_str,
                "signal": signal_str,
                "consensus_confidence": consensus_confidence,
                "individual_model_reasoning": individual_reasoning,
                "model_consensus": model_consensus,
                "model_predictions": predictions,
                "timestamp": formatted_timestamp
            }
            for key in ("inference_latency_ms", "inference_source", "inference_mode", "model_version"):
                if norm.get(key) is not None:
                    model_data[key] = norm[key]
            model_message = create_model_update(model_data)
            await unified_websocket_manager.broadcast(model_message, channel="data_update")

            logger.info(
                "agent_event_subscriber_model_prediction_complete_broadcast",
                service="backend",
                symbol=symbol,
                consensus_signal=consensus_signal,
                consensus_confidence=consensus_confidence,
                prediction_count=len(predictions)
            )

        except Exception as e:
            log_error_with_context(
                "agent_event_subscriber_model_prediction_complete_error",
                error=e,
                component="agent_event_subscriber"
            )

    async def _handle_reasoning_complete(self, payload: Dict[str, Any]):
        """Handle ReasoningCompleteEvent.
        
        Args:
            payload: ReasoningCompleteEvent payload
        """
        try:
            reasoning_chain = payload.get("reasoning_chain", {})
            symbol = payload.get("symbol", "BTCUSD")
            final_confidence = payload.get("final_confidence")
            if final_confidence is None and isinstance(reasoning_chain, dict):
                final_confidence = reasoning_chain.get("final_confidence", 0.0)
            if final_confidence is None:
                final_confidence = 0.0
            timestamp = payload.get("timestamp")
            
            # Extract reasoning chain steps
            reasoning_steps = reasoning_chain.get("steps", []) if isinstance(reasoning_chain, dict) else []
            conclusion = reasoning_chain.get("conclusion", "") if isinstance(reasoning_chain, dict) else ""
            chain_id = reasoning_chain.get("chain_id", "") if isinstance(reasoning_chain, dict) else ""
            market_context = reasoning_chain.get("market_context", {}) if isinstance(reasoning_chain, dict) else {}
            
            # Normalize final confidence to 0.0-1.0 range (NOT 0-100)
            # Frontend will handle conversion to percentage for display
            if final_confidence > 1.0:
                final_confidence = final_confidence / 100.0
            final_confidence = max(0.0, min(1.0, final_confidence))
            
            # Handle timestamp formatting - ensure 'Z' suffix for UTC
            from backend.services.time_service import time_service
            formatted_timestamp = None
            if timestamp:
                if isinstance(timestamp, datetime):
                    # Ensure UTC and add 'Z' suffix
                    if timestamp.tzinfo is None:
                        timestamp = timestamp.replace(tzinfo=timezone.utc)
                    formatted_timestamp = timestamp.isoformat().replace('+00:00', 'Z')
                    if not formatted_timestamp.endswith('Z'):
                        formatted_timestamp += 'Z'
                elif isinstance(timestamp, str):
                    # Ensure 'Z' suffix if not present
                    if not (timestamp.endswith('Z') or '+' in timestamp[-6:] or '-' in timestamp[-6:]):
                        formatted_timestamp = timestamp + 'Z'
                    else:
                        formatted_timestamp = timestamp
                else:
                    formatted_timestamp = time_service.get_time_info()["server_time"]
            else:
                formatted_timestamp = time_service.get_time_info()["server_time"]
            
            # Broadcast reasoning chain update using simplified format
            reasoning_data = {
                "symbol": symbol,
                "reasoning_chain": reasoning_steps,
                "conclusion": conclusion,
                "final_confidence": final_confidence,
                "chain_id": chain_id,
                "market_context": market_context,
                "timestamp": formatted_timestamp,
                "reasoning_chain_full": {
                    "chain_id": chain_id or "",
                    "timestamp": formatted_timestamp,
                    "steps": reasoning_steps,
                    "conclusion": conclusion,
                    "final_confidence": final_confidence,
                },
            }
            model_preds = (
                market_context.get("model_predictions")
                if isinstance(market_context, dict)
                else None
            )
            reasoning_data.update(
                _jacksparrow_ws_fields_from_predictions(model_preds, reasoning_chain)
            )
            reasoning_data.update(_transformer_plan_ws_fields(market_context))
            excerpt = _market_context_excerpt(market_context)
            if excerpt:
                reasoning_data["market_context_excerpt"] = excerpt
            rj = _v43_gate_reject_from_context(reasoning_chain, market_context)
            if rj:
                reasoning_data["v43_gate_reject"] = rj
            # Reasoning is part of signal data, so use signal update
            signal_message = create_signal_update(reasoning_data)
            await unified_websocket_manager.broadcast(signal_message, channel="data_update")

            logger.info(
                "agent_event_subscriber_reasoning_complete_broadcast",
                service="backend",
                symbol=symbol,
                chain_id=chain_id,
                final_confidence=final_confidence,
                step_count=len(reasoning_steps)
            )

        except Exception as e:
            log_error_with_context(
                "agent_event_subscriber_reasoning_complete_error",
                error=e,
                component="agent_event_subscriber"
            )
    
    async def _handle_market_tick(self, payload: Dict[str, Any]):
        """Handle MarketTickEvent.
        
        Args:
            payload: MarketTickEvent payload
        """
        try:
            symbol = payload.get("symbol", "BTCUSD")
            price = payload.get("price", 0.0)
            volume = payload.get("volume", 0.0)
            timestamp = payload.get("timestamp")
            fx_candidate = (
                payload.get("usd_inr")
                or payload.get("usd_inr_rate")
                or payload.get("usdinr")
                or payload.get("inr_per_usd")
            )
            if fx_candidate is not None:
                await update_usdinr_rate(fx_candidate)

            # Format ticker data for frontend with all available market data
            ticker_data = {
                "symbol": symbol,
                "price": float(price),
                "volume": float(volume),
                "timestamp": timestamp.isoformat() if isinstance(timestamp, datetime) else timestamp,
                # Include 24h statistics if available
                "change_24h_pct": payload.get("change_24h_pct"),
                "change_24h": payload.get("change_24h"),
                "high_24h": payload.get("high_24h"),
                "low_24h": payload.get("low_24h"),
                # Additional market data
                "turnover_usd": payload.get("turnover_usd"),
                "oi": payload.get("oi"),
                "spot_price": payload.get("spot_price"),
                "mark_price": payload.get("mark_price"),
                "bid_price": payload.get("bid_price"),
                "ask_price": payload.get("ask_price"),
                "bid_size": payload.get("bid_size"),
                "ask_size": payload.get("ask_size"),
            }

            # Broadcast via WebSocket using simplified message format
            market_message = create_market_update(ticker_data)
            await unified_websocket_manager.broadcast(market_message, channel="data_update")

            logger.debug(
                "agent_event_subscriber_market_tick_broadcast",
                service="backend",
                symbol=symbol,
                price=price
            )
            
            # Update position prices and broadcast portfolio update
            await self._update_position_prices(symbol, float(price))
            await self._broadcast_portfolio_update()

        except Exception as e:
            log_error_with_context(
                "agent_event_subscriber_market_tick_error",
                error=e,
                component="agent_event_subscriber"
            )
    
    async def _update_position_prices(self, symbol: str, current_price: float):
        """Update current_price and unrealized_pnl for open positions matching symbol.
        
        Uses database transaction to ensure atomicity - all positions updated or none.
        
        Args:
            symbol: Trading symbol
            current_price: Current market price
        """
        try:
            from backend.core.database import AsyncSessionLocal, Position, PositionStatus, TradeSide
            
            async with AsyncSessionLocal() as session:
                try:
                    # Get all open positions for this symbol
                    from sqlalchemy import select
                    query = select(Position).where(
                        Position.symbol == symbol,
                        Position.status == PositionStatus.OPEN
                    )
                    result = await session.execute(query)
                    positions = result.scalars().all()
                    
                    if not positions:
                        return
                    
                    cv = float(getattr(backend_settings, "contract_value_btc", 0.001))
                    # Update each position within transaction
                    for position in positions:
                        position.current_price = Decimal(str(current_price))
                        unrealized_pnl = unrealized_pnl_usd(
                            float(position.entry_price),
                            current_price,
                            float(position.quantity),
                            position.side,
                            cv,
                        )
                        position.unrealized_pnl = Decimal(str(unrealized_pnl))
                    
                    # Commit all updates atomically
                    await session.commit()
                    
                    logger.debug(
                        "agent_event_subscriber_position_prices_updated",
                        service="backend",
                        symbol=symbol,
                        current_price=current_price,
                        positions_updated=len(positions)
                    )
                    
                except Exception as e:
                    # Rollback on any error to maintain consistency
                    await session.rollback()
                    raise
                
        except Exception as e:
            log_error_with_context(
                "agent_event_subscriber_update_position_prices_error",
                error=e,
                component="agent_event_subscriber",
                symbol=symbol
            )
    
    async def _broadcast_portfolio_update(self):
        """Broadcast portfolio update via WebSocket.
        
        Uses async lock to prevent race conditions when multiple events trigger updates.
        Uses shared serialization function to ensure identical format with API responses.
        """
        # Use lock to prevent concurrent portfolio updates
        async with self._portfolio_update_lock:
            try:
                from backend.core.database import AsyncSessionLocal
                from backend.services.portfolio_service import portfolio_service
                from backend.services.portfolio_fetch import (
                    TestnetExchangeUnavailableError,
                    fetch_portfolio_summary,
                )

                async with AsyncSessionLocal() as session:
                    try:
                        portfolio_summary = await fetch_portfolio_summary(session)
                    except TestnetExchangeUnavailableError as exc:
                        logger.error(
                            "portfolio_broadcast_skipped_testnet_down",
                            service="backend",
                            error=exc.message,
                        )
                        return

                    if portfolio_summary:
                        try:
                            # Use shared serialization function to ensure identical format with API
                            portfolio_data = portfolio_service.serialize_portfolio_summary(portfolio_summary)
                            
                            # Validate portfolio data structure before broadcasting
                            if not portfolio_data or "total_value" not in portfolio_data:
                                logger.error(
                                    "portfolio_data_validation_failed",
                                    service="backend",
                                    message="Portfolio data missing required fields after serialization"
                                )
                                return
                            
                            # Broadcast via WebSocket using simplified format
                            portfolio_message = create_portfolio_update(portfolio_data)
                            await unified_websocket_manager.broadcast(portfolio_message, channel="data_update")
                            
                            logger.debug(
                                "agent_event_subscriber_portfolio_update_broadcast",
                                service="backend",
                                total_value=portfolio_data["total_value"],
                                open_positions=portfolio_data["open_positions"],
                                positions_count=len(portfolio_data.get("positions", [])),
                                timestamp=portfolio_data.get("timestamp"),
                                data_source="websocket"
                            )
                        except ValueError as e:
                            # Log validation error but don't fail - return empty data
                            logger.error(
                                "portfolio_serialization_validation_failed",
                                error=str(e),
                                message="Portfolio data validation failed, skipping broadcast"
                            )
                        except Exception as e:
                            logger.error(
                                "portfolio_serialization_error",
                                error=str(e),
                                message="Error serializing portfolio data"
                            )
                        
            except Exception as e:
                log_error_with_context(
                    "agent_event_subscriber_broadcast_portfolio_update_error",
                    error=e,
                    component="agent_event_subscriber"
                )

    # Consolidated Event Handlers - Reduced from 8 individual handlers to 3

    async def _handle_trading_event(self, event_type: str, payload: Dict[str, Any]):
        """Consolidated handler for all trading-related events.

        Handles: decision_ready, order_fill, position_closed
        """
        try:
            if event_type == "decision_ready":
                await self._handle_decision_ready_consolidated(payload)
            elif event_type == "order_fill":
                await self._handle_order_fill(payload)
            elif event_type == "position_closed":
                await self._handle_position_closed(payload)
        except Exception as e:
            log_error_with_context(
                "agent_event_subscriber_trading_event_error",
                error=e,
                component="agent_event_subscriber",
                event_type=event_type
            )

    async def _handle_system_event(self, event_type: str, payload: Dict[str, Any]):
        """Consolidated handler for system-related events.

        Handles: state_transition
        """
        try:
            if event_type == "state_transition":
                await self._handle_state_transition_consolidated(payload)
        except Exception as e:
            log_error_with_context(
                "agent_event_subscriber_system_event_error",
                error=e,
                component="agent_event_subscriber",
                event_type=event_type
            )

    async def _handle_data_event(self, event_type: str, payload: Dict[str, Any]):
        """Consolidated handler for data-related events.

        Handles: model_prediction_complete, reasoning_complete, market_tick
        """
        try:
            if event_type == "model_prediction_complete":
                await self._handle_model_prediction_consolidated(payload)
            elif event_type == "reasoning_complete":
                await self._handle_reasoning_complete_consolidated(payload)
            elif event_type == "market_tick":
                await self._handle_market_tick_consolidated(payload)
        except Exception as e:
            log_error_with_context(
                "agent_event_subscriber_data_event_error",
                error=e,
                component="agent_event_subscriber",
                event_type=event_type
            )

    # Individual handler implementations (consolidated logic)

    async def _handle_decision_ready_consolidated(self, payload: Dict[str, Any]):
        """Handle decision_ready events with simplified logic."""
        signal = payload.get("signal", "HOLD")
        confidence = payload.get("policy_confidence", payload.get("confidence", 0.0))
        symbol = payload.get("symbol", "BTCUSD")
        reasoning_chain = payload.get("reasoning_chain", {})

        # Normalize confidence to 0.0-1.0 range
        if confidence > 1.0:
            confidence = confidence / 100.0
        confidence = max(0.0, min(1.0, confidence))

        display_conf_raw = payload.get("display_confidence")
        display_conf: Optional[float] = None
        if display_conf_raw is not None:
            display_conf = float(display_conf_raw)
            if display_conf > 1.0:
                display_conf = display_conf / 100.0
            display_conf = max(0.0, min(1.0, display_conf))

        calibrated_raw = payload.get("calibrated_confidence")
        calibrated_conf: Optional[float] = None
        if calibrated_raw is not None:
            calibrated_conf = float(calibrated_raw)
            if calibrated_conf > 1.0:
                calibrated_conf = calibrated_conf / 100.0
            calibrated_conf = max(0.0, min(1.0, calibrated_conf))

        raw_conf_raw = payload.get("raw_confidence")
        raw_conf: Optional[float] = None
        if raw_conf_raw is not None:
            raw_conf = float(raw_conf_raw)
            if raw_conf > 1.0:
                raw_conf = raw_conf / 100.0
            raw_conf = max(0.0, min(1.0, raw_conf))

        # Extract reasoning data
        reasoning_steps = reasoning_chain.get("steps", []) if isinstance(reasoning_chain, dict) else []
        conclusion = reasoning_chain.get("conclusion", "") if isinstance(reasoning_chain, dict) else ""
        market_context = reasoning_chain.get("market_context", {}) if isinstance(reasoning_chain, dict) else {}

        # Optionally enrich signal with per-model consensus when available in reasoning payload
        individual_reasoning = []
        model_consensus = []

        try:
            model_predictions = None

            # Prefer explicit model_predictions from reasoning_chain payload
            if isinstance(reasoning_chain, dict):
                model_predictions = reasoning_chain.get("model_predictions")

            # Fallback: look in embedded market_context if present
            if model_predictions is None and isinstance(market_context, dict):
                model_predictions = market_context.get("model_predictions")

            if isinstance(model_predictions, list):
                for pred in model_predictions:
                    if isinstance(pred, dict):
                        model_name = pred.get("model_name", "Unknown")
                        reasoning = pred.get("reasoning", "")
                        pred_confidence = pred.get("confidence", 0.0)
                        prediction_value = pred.get("prediction", 0.0)
                        signal_value = pred.get("signal", "HOLD")

                        # Normalize to 0-1 range for frontend schema consistency
                        if pred_confidence > 1.0:
                            pred_confidence = pred_confidence / 100.0
                        pred_confidence = max(0.0, min(1.0, pred_confidence))

                        individual_reasoning.append({
                            "model_name": model_name,
                            "reasoning": reasoning,
                            "confidence": pred_confidence,
                            "prediction": prediction_value
                        })

                        model_consensus.append(
                            _model_consensus_row(
                                model_name,
                                signal_value,
                                pred_confidence,
                                prediction_value,
                                pred,
                            )
                        )
        except Exception:
            # Per-model enrichment is best-effort only; never break decision broadcasts.
            individual_reasoning = []
            model_consensus = []

        # If payload confidence is 0 but we have model consensus with non-zero confidences,
        # use average of model confidences so UI never shows 0% when we have real data
        if confidence < 0.01 and model_consensus:
            model_confs = [c.get("confidence", 0) for c in model_consensus]
            model_confs_01 = [c / 100.0 if c > 1.0 else c for c in model_confs]
            avg_model = sum(model_confs_01) / len(model_confs_01) if model_confs_01 else 0.0
            if avg_model > 0:
                confidence = max(0.0, min(1.0, avg_model))

        chain_id = reasoning_chain.get("chain_id", "") if isinstance(reasoning_chain, dict) else ""
        final_from_chain = (
            reasoning_chain.get("final_confidence") if isinstance(reasoning_chain, dict) else None
        )
        chain_final = confidence
        if final_from_chain is not None:
            chain_final = float(final_from_chain)
            if chain_final > 1.0:
                chain_final = chain_final / 100.0
            chain_final = max(0.0, min(1.0, chain_final))

        ts_raw = payload.get("timestamp", datetime.now(timezone.utc))
        if hasattr(ts_raw, "isoformat"):
            ts_str = ts_raw.isoformat()
        else:
            ts_str = str(ts_raw)

        # WebSocket signal schema:
        # - confidence: policy/ML confidence from decision_ready (entry gating source)
        # - final_confidence: calibrated reasoning confidence from reasoning_chain
        # - confidence_source: hints which field the UI should prioritize for display
        is_actionable = payload.get("is_actionable_entry")
        if is_actionable is None:
            sig_u = str(signal or "").upper()
            is_actionable = sig_u in ("BUY", "SELL", "STRONG_BUY", "STRONG_SELL")

        signal_data = {
            "signal": signal,
            "confidence": confidence,
            "policy_confidence": confidence,
            "symbol": symbol,
            "reasoning_chain": reasoning_steps,
            "conclusion": conclusion,
            "agent_decision_reasoning": conclusion or "",
            "individual_model_reasoning": individual_reasoning,
            "model_consensus": model_consensus,
            "chain_id": chain_id,
            "final_confidence": chain_final,
            "confidence_source": "reasoning" if final_from_chain is not None else "policy",
            "is_actionable_entry": bool(is_actionable),
            "timestamp": ts_str,
            "server_timestamp_ms": payload.get("server_timestamp_ms"),
            "reasoning_chain_full": {
                "chain_id": chain_id or "",
                "timestamp": ts_str,
                "steps": reasoning_steps,
                "conclusion": conclusion,
                "final_confidence": chain_final,
            },
        }
        signal_data.update(
            _jacksparrow_ws_fields_from_predictions(model_predictions, reasoning_chain)
        )
        signal_data.update(_transformer_plan_ws_fields(market_context))
        signal_data.update(algorithmic_signal_fields(payload, market_context))
        td_ws = signal_data.get("trading_decision")
        if isinstance(td_ws, dict):
            td_explanation = td_ws.get("decision_explanation")
            if isinstance(td_explanation, dict):
                signal_data["decision_explanation"] = td_explanation
                human = td_explanation.get("human_summary")
                if isinstance(human, str) and human.strip():
                    signal_data["agent_decision_reasoning"] = human.strip()
                    signal_data["conclusion"] = human.strip()
                    rcf = signal_data.get("reasoning_chain_full")
                    if isinstance(rcf, dict):
                        rcf["conclusion"] = human.strip()
        for k in ("inference_latency_ms", "inference_source", "inference_mode", "model_version"):
            v = payload.get(k)
            if v is not None:
                signal_data[k] = v

        if display_conf is not None:
            signal_data["display_confidence"] = display_conf
        if calibrated_conf is not None:
            signal_data["calibrated_confidence"] = calibrated_conf
        if raw_conf is not None:
            signal_data["raw_confidence"] = raw_conf
        ss = payload.get("signal_strength")
        if ss is None and isinstance(reasoning_chain, dict):
            ss = reasoning_chain.get("signal_strength")
        if ss is not None:
            try:
                signal_data["signal_strength"] = max(0.0, min(1.0, float(ss)))
            except (TypeError, ValueError):
                pass
        trade_score_val = payload.get("trade_score")
        if trade_score_val is not None:
            signal_data["trade_score"] = trade_score_val

        for k in (
            "policy_verdict",
            "policy_reason_codes",
            "strategy_origin",
            "thesis_signal",
            "ml_evidence_snapshot",
            "agent_introspection",
            "memory_context_id",
            "decision_event_id",
        ):
            v = payload.get(k)
            if v is not None:
                signal_data[k] = v
        excerpt = _market_context_excerpt(market_context)
        if excerpt:
            signal_data["market_context_excerpt"] = excerpt

        rj = _v43_gate_reject_from_context(reasoning_chain, market_context)
        if rj:
            signal_data["v43_gate_reject"] = rj

        await _append_signal_edge_history_redis(symbol, signal_data)
        await _cache_last_signal_redis(symbol, signal_data)

        # Broadcast signal update
        signal_message = create_signal_update(signal_data)
        await unified_websocket_manager.broadcast(signal_message, channel="data_update")

    async def _handle_order_fill_consolidated(self, payload: Dict[str, Any]):
        """Handle order_fill events with simplified logic (fallback; prefer _handle_order_fill for persistence)."""
        # Entry fills: portfolio only; closed round-trips use position_closed trade broadcast.
        await self._broadcast_portfolio_update()

    async def _broadcast_position_reflection(self, payload: Dict[str, Any]) -> None:
        """Broadcast advisory reflection snapshot to frontend agent_update channel."""
        reflection = payload.get("reflection_snapshot")
        if not isinstance(reflection, dict):
            return
        try:
            reflection_message = create_agent_state_update(
                {
                    "state": "POSITION_REFLECTION",
                    "reason": "advisory_reflection",
                    "reflection_snapshot": reflection,
                    "symbol": payload.get("symbol"),
                    "position_id": payload.get("position_id"),
                    "timestamp": payload.get("timestamp"),
                }
            )
            await unified_websocket_manager.broadcast(
                reflection_message,
                channel="agent_update",
            )
        except Exception as e:
            logger.warning(
                "position_reflection_broadcast_failed",
                error=str(e),
                exc_info=True,
            )

    async def _handle_position_closed_consolidated(self, payload: Dict[str, Any]):
        """Handle position_closed events with simplified logic."""
        await self._broadcast_position_reflection(payload)
        await self._broadcast_portfolio_update()

    async def _handle_state_transition_consolidated(self, payload: Dict[str, Any]):
        """Handle state_transition events with simplified logic."""
        # StateTransitionEvent payload uses 'to_state' for the new state.
        # Fall back to 'state' for compatibility with any legacy publishers.
        state = payload.get("to_state") or payload.get("state", "UNKNOWN")
        reason = payload.get("reason", "")

        # Create agent state data
        state_data = {
            "state": state,
            "reason": reason,
            "timestamp": payload.get("timestamp", datetime.now(timezone.utc).isoformat())
        }

        # Broadcast agent state update
        state_message = create_agent_state_update(state_data)
        await unified_websocket_manager.broadcast(state_message, channel="agent_update")

    async def _handle_model_prediction_consolidated(self, payload: Dict[str, Any]):
        """Handle model_prediction_complete events with simplified logic."""
        norm = _normalize_model_prediction_complete_payload(payload)
        symbol = norm.get("symbol", "BTCUSD")
        predictions = norm.get("predictions", [])
        consensus_signal = norm.get("consensus_signal", 0.0)
        consensus_confidence = norm.get("consensus_confidence", 0.0)

        # Normalize confidence
        if consensus_confidence > 1.0:
            consensus_confidence = consensus_confidence / 100.0
        consensus_confidence = max(0.0, min(1.0, consensus_confidence))

        # Map numeric consensus_signal to discrete string for frontend Signal type
        signal_str = _map_consensus_signal_to_string(consensus_signal)

        # Build per-model consensus and reasoning structures for frontend display
        individual_reasoning = []
        model_consensus = []

        if isinstance(predictions, list):
            for pred in predictions:
                if isinstance(pred, dict):
                    model_name = pred.get("model_name", "Unknown")
                    reasoning = pred.get("reasoning", "")
                    pred_confidence = pred.get("confidence", 0.0)
                    prediction_value = pred.get("prediction", 0.0)
                    signal_value = pred.get("signal", "HOLD")

                    # Normalize to 0-1 range for frontend schema consistency
                    if pred_confidence > 1.0:
                        pred_confidence = pred_confidence / 100.0
                    pred_confidence = max(0.0, min(1.0, pred_confidence))

                    individual_reasoning.append({
                        "model_name": model_name,
                        "reasoning": reasoning,
                        "confidence": pred_confidence,
                        "prediction": prediction_value
                    })

                    model_consensus.append(
                        _model_consensus_row(
                            model_name,
                            signal_value,
                            pred_confidence,
                            prediction_value,
                            pred,
                        )
                    )

        # Create model data
        ts = norm.get("timestamp", payload.get("timestamp", datetime.now(timezone.utc)))
        if hasattr(ts, "isoformat"):
            ts_str = ts.isoformat()
        else:
            ts_str = str(ts)

        model_data = {
            "symbol": symbol,
            "consensus_signal": signal_str,
            "signal": signal_str,
            "consensus_confidence": consensus_confidence,
            # Expose consensus confidence under the generic 'confidence' key
            # so frontend signal components can consume it consistently.
            "confidence": consensus_confidence,
            "model_predictions": predictions,
            "individual_model_reasoning": individual_reasoning,
            "model_consensus": model_consensus,
            "timestamp": ts_str,
        }
        for key in ("inference_latency_ms", "inference_source", "inference_mode", "model_version"):
            if norm.get(key) is not None:
                model_data[key] = norm[key]

        # Broadcast model update
        model_message = create_model_update(model_data)
        await unified_websocket_manager.broadcast(model_message, channel="data_update")

    async def _handle_reasoning_complete_consolidated(self, payload: Dict[str, Any]):
        """Handle reasoning_complete events with simplified logic."""
        symbol = payload.get("symbol", "BTCUSD")
        reasoning_chain = payload.get("reasoning_chain", {})
        final_confidence = payload.get("final_confidence")
        if final_confidence is None and isinstance(reasoning_chain, dict):
            final_confidence = reasoning_chain.get("final_confidence", 0.0)
        if final_confidence is None:
            final_confidence = 0.0

        # Normalize confidence
        if final_confidence > 1.0:
            final_confidence = final_confidence / 100.0
        final_confidence = max(0.0, min(1.0, final_confidence))

        # Extract reasoning data
        steps = reasoning_chain.get("steps", []) if isinstance(reasoning_chain, dict) else []
        conclusion = reasoning_chain.get("conclusion", "") if isinstance(reasoning_chain, dict) else ""
        chain_id = reasoning_chain.get("chain_id", "") if isinstance(reasoning_chain, dict) else ""
        market_context_rc = (
            reasoning_chain.get("market_context", {}) if isinstance(reasoning_chain, dict) else {}
        )

        ts_raw = payload.get("timestamp", datetime.now(timezone.utc))
        if hasattr(ts_raw, "isoformat"):
            ts_str = ts_raw.isoformat()
        else:
            ts_str = str(ts_raw)

        # reasoning_complete: confidence mirrors final_confidence (calibrated reasoning).
        reasoning_data = {
            "symbol": symbol,
            "reasoning_chain": steps,
            "conclusion": conclusion,
            "final_confidence": final_confidence,
            "chain_id": chain_id,
            # Expose final confidence under generic 'confidence' key so the
            # primary signal display always has a value to show.
            "confidence": final_confidence,
            "confidence_source": "reasoning",
            "timestamp": ts_str,
            "reasoning_chain_full": {
                "chain_id": chain_id or "",
                "timestamp": ts_str,
                "steps": steps,
                "conclusion": conclusion,
                "final_confidence": final_confidence,
            },
        }
        model_preds_rc = (
            market_context_rc.get("model_predictions")
            if isinstance(market_context_rc, dict)
            else None
        )
        reasoning_data.update(
            _jacksparrow_ws_fields_from_predictions(model_preds_rc, reasoning_chain)
        )
        reasoning_data.update(_transformer_plan_ws_fields(market_context_rc))
        excerpt = _market_context_excerpt(market_context_rc)
        if excerpt:
            reasoning_data["market_context_excerpt"] = excerpt
        rj = _v43_gate_reject_from_context(reasoning_chain, market_context_rc)
        if rj:
            reasoning_data["v43_gate_reject"] = rj

        # Broadcast reasoning update (part of signal data)
        signal_message = create_signal_update(reasoning_data)
        await unified_websocket_manager.broadcast(signal_message, channel="data_update")

    async def _handle_market_tick_consolidated(self, payload: Dict[str, Any]):
        """Handle market_tick events with simplified logic."""
        symbol = payload.get("symbol", "")
        price = payload.get("price", 0)
        volume = payload.get("volume")
        change_24h_pct = payload.get("change_24h_pct")
        fx_candidate = (
            payload.get("usd_inr")
            or payload.get("usd_inr_rate")
            or payload.get("usdinr")
            or payload.get("inr_per_usd")
        )
        if fx_candidate is not None:
            await update_usdinr_rate(fx_candidate)

        # Create market data
        market_data = {
            "symbol": symbol,
            "price": price,
            "volume": volume,
            "change_24h_pct": change_24h_pct,
            "timestamp": payload.get("timestamp", datetime.now(timezone.utc).isoformat())
        }

        # Broadcast market update
        market_message = create_market_update(market_data)
        await unified_websocket_manager.broadcast(market_message, channel="data_update")

        # Update portfolio prices
        await self._update_position_prices(symbol, float(price))


# Global subscriber instance
agent_event_subscriber = AgentEventSubscriber()
