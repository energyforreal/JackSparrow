"""Algorithmic signal diagnostics (proxied from Redis / agent)."""

import json
from typing import Any, Dict, List

from fastapi import APIRouter, Query
import structlog

from backend.core.redis import get_redis

logger = structlog.get_logger()

router = APIRouter()


@router.get("/signal/latest")
async def latest_signal(
    symbol: str = Query(default="BTCUSD"),
) -> Dict[str, Any]:
    """Latest decision_ready signal snapshot (Redis cache from WS broadcast)."""
    try:
        r = await get_redis(required=False)
        if r:
            key = f"jacksparrow:last_signal:{symbol}"
            raw = await r.get(key)
            if raw:
                try:
                    data = json.loads(raw)
                    if isinstance(data, dict):
                        return {"symbol": symbol, "available": True, "signal": data}
                except (TypeError, json.JSONDecodeError):
                    pass
    except Exception as e:
        logger.warning("latest_signal_redis_error", error=str(e), symbol=symbol)
    return {"symbol": symbol, "available": False, "signal": None}


@router.get("/signal/edge-history")
async def edge_history(
    symbol: str = Query(default="BTCUSD"),
    limit: int = Query(default=50, ge=1, le=200),
) -> Dict[str, Any]:
    """Recent edge samples recorded by the backend subscriber (Redis list)."""
    out: List[Dict[str, Any]] = []
    try:
        r = await get_redis(required=False)
        if r:
            key = f"jacksparrow:v15:edge_history:{symbol}"
            raw_items = await r.lrange(key, 0, limit - 1)
            for raw in raw_items or []:
                try:
                    out.append(json.loads(raw))
                except (TypeError, json.JSONDecodeError):
                    continue
    except Exception as e:
        logger.warning("edge_history_redis_error", error=str(e), symbol=symbol)
    return {"symbol": symbol, "edges": out, "count": len(out)}