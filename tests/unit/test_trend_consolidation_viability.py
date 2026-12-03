"""Viability profiles and live profile resolution."""

from __future__ import annotations

import json

from research.swinging.trend_consolidation_params import resolve_params
from research.swinging.trend_consolidation_viability import (
    profile_params,
    viability_profiles,
)


def test_viability_profiles_are_unique() -> None:
    names = [name for name, _ in viability_profiles()]
    assert len(names) == len(set(names))
    assert len(names) >= 10


def test_profile_params_returns_relaxed_gates_for_aggressive() -> None:
    params = profile_params("funnel_breakout_only_aggressive")
    assert params.require_retest is False
    assert params.min_total_score == 55.0


def test_resolve_params_uses_active_profile_file(tmp_path, monkeypatch) -> None:
    path = tmp_path / "active_profile.json"
    path.write_text(
        json.dumps({"profile": "funnel_breakout_retest_rr15"}),
        encoding="utf-8",
    )
    import research.swinging.trend_consolidation_params as params_mod

    monkeypatch.setattr(params_mod, "_ACTIVE_PROFILE_PATH", path)
    monkeypatch.delenv("TCBR_VIABILITY_PROFILE", raising=False)
    resolved = resolve_params()
    expected = profile_params("funnel_breakout_retest_rr15")
    assert resolved.min_total_score == expected.min_total_score
    assert resolved.require_retest == expected.require_retest