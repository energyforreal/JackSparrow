"""Compare TCP backtest funnel runs (v2.1 baseline vs v2.2 experiments)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping


def diff_funnels(baseline: Mapping[str, int], candidate: Mapping[str, int]) -> dict[str, Any]:
    """Return per-key deltas for A/B experiment reports."""
    keys = sorted(set(baseline.keys()) | set(candidate.keys()))
    return {
        key: {
            "baseline": int(baseline.get(key, 0)),
            "candidate": int(candidate.get(key, 0)),
            "delta": int(candidate.get(key, 0)) - int(baseline.get(key, 0)),
        }
        for key in keys
    }


def load_funnel_json(path: Path) -> dict[str, int]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and "funnel" in data:
        return {k: int(v) for k, v in data["funnel"].items()}
    return {k: int(v) for k, v in data.items()}