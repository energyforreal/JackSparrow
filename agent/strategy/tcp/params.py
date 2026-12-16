"""Resolve TcpParams from application settings."""

from __future__ import annotations

from dataclasses import asdict, fields
from typing import Any, Mapping

from agent.core.config import settings
from agent.strategy.tcp.contract import TcpParams

_TCP_FIELDS = {field.name for field in fields(TcpParams)}


def tcp_params_from_settings() -> TcpParams:
    """Build TcpParams from env-backed Settings."""
    require_candle = bool(getattr(settings, "tcp_require_candle_confirm", True))
    return TcpParams(
        adx_floor=float(getattr(settings, "tcp_adx_floor", 20.0) or 20.0),
        take_profit_r_multiple=float(
            getattr(settings, "tcp_take_profit_r", 2.0) or 2.0
        ),
        setup_ttl_hours=float(getattr(settings, "tcp_setup_ttl_hours", 48.0) or 48.0),
        entry_mode="breakout",
        require_candle_confirm=require_candle,
        require_primary_pattern=bool(
            getattr(settings, "tcp_require_primary_pattern", True)
        ),
        consolidation_volume_required=bool(
            getattr(settings, "tcp_consolidation_volume_required", False)
        ),
        consolidation_range_mult=float(
            getattr(settings, "tcp_consolidation_range_mult", 1.0) or 1.0
        ),
        candle_confirm_min_score=float(
            getattr(settings, "tcp_candle_confirm_min_score", 0.55) or 0.55
        ),
        breakout_min_volume_ratio=float(
            getattr(settings, "tcp_breakout_min_volume_ratio", 0.0) or 0.0
        ),
    )


def tcp_params_merge(
    base: TcpParams,
    overrides: Mapping[str, Any],
) -> TcpParams:
    """Copy ``base`` and apply research overrides for known ``TcpParams`` fields."""
    data = asdict(base)
    for key, value in overrides.items():
        if key in _TCP_FIELDS:
            data[key] = value
    return TcpParams(**data)