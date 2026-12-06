"""Resolve the live trading decision path (algorithmic-only deployment)."""

from __future__ import annotations

import os

from agent.strategy.contract import ALGO_DECISION_PATH

_DEPRECATED_ENV = "TRANSFORMER_DECISION_PATH"
_ACTIVE_ENV = "DECISION_PATH"


def resolve_decision_path() -> str:
    """Return the configured decision path; only ``algorithmic`` is supported."""
    explicit = (os.getenv(_ACTIVE_ENV) or "").strip()
    if not explicit:
        explicit = (os.getenv(_DEPRECATED_ENV) or "").strip()
    if explicit and explicit != ALGO_DECISION_PATH:
        pass  # ignored in algo-only mode
    return ALGO_DECISION_PATH


def algorithmic_decision_active() -> bool:
    """Live decisions always use the algorithmic scorer."""
    return True