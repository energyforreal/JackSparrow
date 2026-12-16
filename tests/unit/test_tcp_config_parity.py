"""Live vs backtest TCP configuration parity and isolation."""

from __future__ import annotations

from dataclasses import asdict, fields
from pathlib import Path

import pytest

from agent.core.config import settings
from agent.strategy.tcp.contract import TcpParams
from agent.strategy.tcp.params import (
    TCP_RESEARCH_ONLY_FIELDS,
    _SETTINGS_TO_TCP,
    tcp_params_defaults,
    tcp_params_from_mapping,
    tcp_params_from_settings,
    tcp_params_hash,
    tcp_params_merge,
    tcp_session_for_replay,
    tcp_session_from_settings,
)

_TCP_PKG = Path(__file__).resolve().parents[2] / "agent" / "strategy" / "tcp"
_SETTINGS_ALLOWLIST = {
    "params.py",
    "persistence.py",
    "setup_outcome_store.py",
}


def test_tcp_params_defaults_match_dataclass() -> None:
    defaults = tcp_params_defaults()
    assert defaults == TcpParams()


def test_live_and_default_resolver_parity() -> None:
    """With default Settings, live resolver matches canonical defaults."""
    live = asdict(tcp_params_from_settings())
    canonical = asdict(tcp_params_defaults())
    assert live == canonical


def test_every_tcp_field_accounted_for() -> None:
    field_names = {f.name for f in fields(TcpParams)}
    mapped = set(_SETTINGS_TO_TCP.values())
    assert field_names == mapped | TCP_RESEARCH_ONLY_FIELDS
    assert "entry_mode" in TCP_RESEARCH_ONLY_FIELDS


def test_settings_overlay_changes_single_field() -> None:
    before = tcp_params_from_settings()
    original = settings.tcp_adx_floor
    try:
        settings.tcp_adx_floor = 33.5
        after = tcp_params_from_settings()
    finally:
        settings.tcp_adx_floor = original
    assert before.adx_floor != after.adx_floor
    assert after.adx_floor == 33.5
    diff = {
        k
        for k, v in asdict(before).items()
        if asdict(after)[k] != v
    }
    assert diff == {"adx_floor"}


def test_backtest_session_matches_live_defaults_without_overrides() -> None:
    live = tcp_session_from_settings()
    replay = tcp_session_for_replay()
    assert asdict(live.params) == asdict(replay.params)
    assert replay.persistence_enabled is False


def test_replay_does_not_mutate_persistence_setting() -> None:
    original = settings.tcp_persistence_enabled
    try:
        session = tcp_session_for_replay(tcp_params_defaults())
        assert session.persistence_enabled is False
        assert settings.tcp_persistence_enabled == original
    finally:
        settings.tcp_persistence_enabled = original


def test_explicit_overrides_merge_from_live_base() -> None:
    base = tcp_params_from_settings()
    tuned = tcp_params_merge(base, {"breakout_min_strength_atr": 0.25})
    replay = tcp_session_for_replay(tuned)
    assert replay.params.breakout_min_strength_atr == 0.25
    assert replay.params.adx_floor == base.adx_floor


def test_parameter_hash_stable() -> None:
    params = tcp_params_defaults()
    assert tcp_params_hash(params) == tcp_params_hash(params)
    other = tcp_params_merge(params, {"zone_proximity_atr": 1.1})
    assert tcp_params_hash(params) != tcp_params_hash(other)


def test_from_mapping_rejects_unknown_when_requested() -> None:
    with pytest.raises(ValueError, match="unknown"):
        tcp_params_from_mapping({"not_a_field": 1}, reject_unknown=True)


def test_strategy_modules_do_not_import_settings_outside_allowlist() -> None:
    offenders: list[str] = []
    for path in _TCP_PKG.glob("*.py"):
        if path.name in _SETTINGS_ALLOWLIST:
            continue
        text = path.read_text(encoding="utf-8")
        if "from agent.core.config import settings" in text or "getattr(settings" in text:
            offenders.append(path.name)
    assert offenders == []