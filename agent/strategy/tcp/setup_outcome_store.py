"""Persist TCP setup outcomes for funnel analysis and learning."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent.core.config import settings
from agent.strategy.tcp.contract import TcpSetup


def _outcomes_path() -> Path:
    root = Path(getattr(settings, "data_dir", "data") or "data")
    folder = root / "tcp_outcomes"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "setup_outcomes.jsonl"


def record_setup_outcome(setup: TcpSetup | None) -> None:
    """Append one terminal or milestone row (best-effort, non-blocking)."""
    if setup is None or not setup.setup_id:
        return
    row: dict[str, Any] = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "setup_id": setup.setup_id,
        "symbol": setup.symbol,
        "setup_kind": setup.setup_kind,
        "state": setup.state,
        "direction": setup.direction,
        "rejection_reason": setup.invalidation_reason,
        "zone_id": setup.zone_id,
        "consolidation_tier": setup.consolidation_tier,
        "impulse_detected": setup.impulse_detected,
        "pullback_detected": setup.pullback_detected,
        "decision_events": list(setup.decision_events or []),
    }
    try:
        path = _outcomes_path()
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")
    except OSError:
        return