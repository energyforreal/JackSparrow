"""Replay uses the same TCP decision helpers as live paths."""

import pandas as pd

from agent.strategy.tcp.contract import TcpParams
from agent.strategy.tcp.params import (
    tcp_params_hash,
    tcp_params_merge,
    tcp_params_defaults,
    tcp_session_for_replay,
    tcp_session_from_settings,
)
from agent.strategy.tcp.tcp_entry import evaluate_breakout


def test_research_param_hash_is_deterministic() -> None:
    params = tcp_params_merge(
        tcp_params_defaults(),
        {"breakout_buffer_atr": 0.12, "setup_ttl_hours": 36.0},
    )
    again = tcp_params_merge(
        tcp_params_defaults(),
        {"breakout_buffer_atr": 0.12, "setup_ttl_hours": 36.0},
    )
    assert tcp_params_hash(params) == tcp_params_hash(again)


def test_breakout_qualification_matches_injected_tcp_params() -> None:
    bar = pd.Series(
        {
            "time": pd.Timestamp("2024-01-01", tz="UTC"),
            "open": 105.0,
            "high": 106.0,
            "low": 104.5,
            "close": 105.08,
            "volume": 10.0,
        }
    )
    session = tcp_session_for_replay(
        tcp_params_merge(tcp_params_defaults(), {"breakout_min_strength_atr": 0.02})
    )
    live = tcp_session_from_settings()
    result = evaluate_breakout(
        bar,
        direction="LONG",
        consolidation_high=105.0,
        consolidation_low=100.0,
        atr_5m=1.0,
        params=session.params,
        volume_baseline=10.0,
    )
    assert result.qualified
    assert live.persistence_enabled is not session.persistence_enabled