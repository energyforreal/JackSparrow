"""Persist active TCP setups across restarts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import structlog

from agent.core.config import settings
from agent.strategy.tcp.contract import TcpSetup

logger = structlog.get_logger()

_REDIS_PREFIX = "tcp:setup:"


def _file_path(symbol: str) -> Path:
    root = Path(getattr(settings, "data_dir", "data") or "data")
    root.mkdir(parents=True, exist_ok=True)
    safe = str(symbol or "BTCUSD").upper().replace("/", "_")
    return root / f"tcp_setup_{safe}.json"


async def load_setup(symbol: str) -> TcpSetup | None:
    """Load setup from Redis or file fallback."""
    if not bool(getattr(settings, "tcp_persistence_enabled", True)):
        return None
    key = f"{_REDIS_PREFIX}{symbol.upper()}"
    try:
        from agent.core.redis_config import get_cache

        cached = await get_cache(key)
        if isinstance(cached, dict):
            return TcpSetup.from_dict(cached)
    except Exception as exc:
        logger.debug("tcp_redis_load_skipped", symbol=symbol, error=str(exc))
    path = _file_path(symbol)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return TcpSetup.from_dict(data)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("tcp_file_load_failed", symbol=symbol, error=str(exc))
    return None


async def save_setup(setup: TcpSetup) -> None:
    """Persist setup to Redis and file."""
    if not bool(getattr(settings, "tcp_persistence_enabled", True)):
        return
    payload: dict[str, Any] = setup.to_dict()
    key = f"{_REDIS_PREFIX}{setup.symbol.upper()}"
    ttl_hours = float(getattr(settings, "tcp_setup_ttl_hours", 48.0) or 48.0)
    ttl_seconds = max(3600, int(ttl_hours * 3600 * 2))
    try:
        from agent.core.redis_config import set_cache

        await set_cache(key, payload, ttl=ttl_seconds)
    except Exception as exc:
        logger.debug("tcp_redis_save_skipped", symbol=setup.symbol, error=str(exc))
    try:
        _file_path(setup.symbol).write_text(
            json.dumps(payload, indent=2),
            encoding="utf-8",
        )
    except OSError as exc:
        logger.warning("tcp_file_save_failed", symbol=setup.symbol, error=str(exc))


async def clear_setup(symbol: str) -> None:
    """Remove persisted setup when terminal."""
    if not bool(getattr(settings, "tcp_persistence_enabled", True)):
        return
    key = f"{_REDIS_PREFIX}{symbol.upper()}"
    try:
        from agent.core.redis_config import get_redis

        client = await get_redis()
        if client is not None:
            await client.delete(key)
    except Exception:
        pass
    path = _file_path(symbol)
    if path.is_file():
        try:
            path.unlink()
        except OSError:
            pass