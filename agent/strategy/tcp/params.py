"""Resolve TcpParams and TcpSessionConfig from application settings."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, fields
from typing import Any, Mapping

from agent.core.config import settings
from agent.strategy.tcp.contract import TcpParams

_TCP_FIELDS = {field.name for field in fields(TcpParams)}

# Env-backed Settings attribute -> TcpParams field. Unlisted fields use dataclass defaults
# (tuned via explicit TcpParams / frozen research configs, not environment).
_SETTINGS_TO_TCP: dict[str, str] = {
    "tcp_adx_floor": "adx_floor",
    "tcp_take_profit_r": "take_profit_r_multiple",
    "tcp_setup_ttl_hours": "setup_ttl_hours",
    "tcp_require_candle_confirm": "require_candle_confirm",
    "tcp_require_primary_pattern": "require_primary_pattern",
    "tcp_consolidation_volume_required": "consolidation_volume_required",
    "tcp_consolidation_range_mult": "consolidation_range_mult",
    "tcp_candle_confirm_min_score": "candle_confirm_min_score",
    "tcp_breakout_min_volume_ratio": "breakout_min_volume_ratio",
}

# Documented in tests: optimizable / research fields without a live env knob.
TCP_RESEARCH_ONLY_FIELDS = frozenset(_TCP_FIELDS - set(_SETTINGS_TO_TCP.values()))


def tcp_params_defaults() -> TcpParams:
    """Canonical dataclass defaults (single definition in ``TcpParams``)."""
    return TcpParams()


def tcp_params_from_settings() -> TcpParams:
    """Build TcpParams from env-backed Settings overlaid on canonical defaults."""
    data = asdict(tcp_params_defaults())
    for setting_key, field_name in _SETTINGS_TO_TCP.items():
        value = getattr(settings, setting_key, None)
        if value is None:
            continue
        data[field_name] = value
    data["entry_mode"] = "breakout"
    return TcpParams(**data)


def tcp_params_merge(
    base: TcpParams,
    overrides: Mapping[str, Any],
) -> TcpParams:
    """Copy ``base`` and apply overrides for known ``TcpParams`` fields."""
    data = asdict(base)
    for key, value in overrides.items():
        if key in _TCP_FIELDS:
            data[key] = value
    return TcpParams(**data)


def tcp_params_from_mapping(
    raw: Mapping[str, Any],
    *,
    base: TcpParams | None = None,
    reject_unknown: bool = False,
) -> TcpParams:
    """Build TcpParams from a mapping (e.g. frozen_config ``params`` block)."""
    if reject_unknown:
        unknown = set(raw.keys()) - _TCP_FIELDS
        if unknown:
            raise ValueError(f"unknown TcpParams fields: {sorted(unknown)}")
    root = base if base is not None else tcp_params_from_settings()
    return tcp_params_merge(root, raw)


def tcp_params_hash(params: TcpParams) -> str:
    """Stable hash of the full effective parameter configuration."""
    payload = json.dumps(asdict(params), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class TcpSessionConfig:
    """Immutable TCP strategy configuration for one live or replay session."""

    params: TcpParams
    retest_entry_enabled: bool = False
    persistence_enabled: bool = True


def tcp_session_from_settings() -> TcpSessionConfig:
    """Live session config from Settings (params + behavioral flags)."""
    return TcpSessionConfig(
        params=tcp_params_from_settings(),
        retest_entry_enabled=bool(getattr(settings, "tcp_retest_entry_enabled", False)),
        persistence_enabled=bool(getattr(settings, "tcp_persistence_enabled", True)),
    )


def tcp_session_for_replay(
    params: TcpParams | None = None,
    *,
    retest_entry_enabled: bool | None = None,
) -> TcpSessionConfig:
    """Replay session: explicit params, no persistence, optional retest flag."""
    resolved = params or tcp_params_from_settings()
    retest = (
        bool(getattr(settings, "tcp_retest_entry_enabled", False))
        if retest_entry_enabled is None
        else retest_entry_enabled
    )
    return TcpSessionConfig(
        params=resolved,
        retest_entry_enabled=retest,
        persistence_enabled=False,
    )